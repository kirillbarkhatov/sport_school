"""Согласия: действующий текст, действующее согласие, что оно разрешает, отзыв, отчёт BL-50.

Правила (BL-48):
- нет опубликованного текста — Кабинет родителям не открывается (BL-49: текст утверждает клуб);
- нет действующего согласия на текущую версию текста — Кабинет не отдаёт данных детей, только экран согласия;
- без галочки «здоровье» видны только сроки медицинских документов, файлы — нет;
- отзыв закрывает данные сразу: проверка идёт по базе на каждом запросе.

BL-50: галочка «распространение» только хранится и считается в отчёте. Поведение трансляции не меняется,
пока владелец не решит (сейчас действует BL-13: имена полностью).
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

from django.db import transaction
from django.utils import timezone

from access.services import REPRESENTATIVE_RELATIONS
from organizations.auth import person_for
from organizations.models import AuditLog
from school.models import Athlete, FamilyAthleteProfile, FamilyMember
from users.models import User

from .models import Consent, ConsentText

PLACEHOLDER = "Текст согласия утверждает клуб. Пока он не загружен, Кабинет для родителей не открывается."


class ConsentError(Exception):
    pass


def current_text(organization=None) -> ConsentText | None:
    queryset = ConsentText.objects.filter(is_published=True)
    if organization is not None:
        queryset = ConsentText.all_objects.filter(organization=organization, is_published=True)
    return queryset.first()


def active_consent(user, organization) -> Consent | None:
    """Действующее согласие пользователя на текущую версию текста организации."""
    text = current_text(organization)
    if text is None or not getattr(user, "pk", None):
        return None
    return (
        Consent.all_objects.filter(
            organization=organization, user=user, text=text, text_sha256=text.sha256, revoked_at__isnull=True
        )
        .order_by("-given_at")
        .first()
    )


@dataclass(frozen=True)
class ConsentScope:
    """Что разрешено показывать в Кабинете по согласию."""

    state: str  # no_text | required | given
    children_data: bool = False
    health_files: bool = False
    distribution: bool = False
    photo: bool = False


def scope_for(user, organization) -> ConsentScope:
    if current_text(organization) is None:
        return ConsentScope("no_text")
    consent = active_consent(user, organization)
    if consent is None:
        return ConsentScope("required")
    return ConsentScope(
        "given",
        children_data=consent.personal_data,
        health_files=consent.health,
        distribution=consent.distribution,
        photo=consent.photo,
    )


def give_consent(
    user,
    organization,
    *,
    text_id: int,
    text_sha256: str,
    personal_data: bool,
    health: bool = False,
    distribution: bool = False,
    photo: bool = False,
    tg_id: int | None = None,
    tg_auth_date: int | None = None,
    init_data_hash: str = "",
    via: str = Consent.Via.TELEGRAM,
) -> Consent:
    """«Согласен». Клиент присылает id и хеш текста, который видел: устаревший экран не даёт согласия на новый текст."""
    if not personal_data:
        raise ConsentError("Без согласия на обработку данных Кабинет не работает")
    text = current_text(organization)
    if text is None:
        raise ConsentError("Текст согласия ещё не утверждён")
    if text.pk != text_id or text.sha256 != text_sha256:
        raise ConsentError("Текст согласия изменился — откройте его заново")
    with transaction.atomic():
        # прежние действующие согласия на этот текст заменяются новым (например, добавили галочку «фото»)
        previous = list(
            Consent.all_objects.select_for_update().filter(organization=organization, user=user, revoked_at=None)
        )
        now = timezone.now()
        for old in previous:
            old.revoked_at = now
            old.save(update_fields=["revoked_at"])
        consent = Consent.all_objects.create(
            organization=organization,
            user=user,
            text=text,
            text_version=text.version,
            text_sha256=text.sha256,
            personal_data=True,
            health=health,
            distribution=distribution,
            photo=photo,
            via=via,
            tg_id=tg_id,
            tg_auth_date=dt.datetime.fromtimestamp(tg_auth_date, tz=dt.UTC) if tg_auth_date else None,
            init_data_hash=init_data_hash[:64],
        )
        AuditLog.objects.create(
            organization=organization,
            actor=user,
            action="consent_given",
            target_type="consent",
            target_id=str(consent.pk),
            payload={
                "version": text.version,
                "sha256": text.sha256,
                "health": health,
                "distribution": distribution,
                "photo": photo,
                "replaced": [c.pk for c in previous],
            },
        )
    return consent


def revoke_consent(user, organization) -> int:
    """«Отозвать согласие»: все действующие согласия пользователя в организации. Данные закрываются сразу."""
    with transaction.atomic():
        now = timezone.now()
        consents = list(
            Consent.all_objects.select_for_update().filter(organization=organization, user=user, revoked_at=None)
        )
        for consent in consents:
            consent.revoked_at = now
            consent.save(update_fields=["revoked_at"])
        if consents:
            AuditLog.objects.create(
                organization=organization,
                actor=user,
                action="consent_revoked",
                target_type="user",
                target_id=str(user.pk),
                payload={"consents": [c.pk for c in consents]},
            )
    return len(consents)


def publish_draft(draft: ConsentText, *, actor=None) -> ConsentText:
    """Черновик из админки → действующий текст (прежний снимается)."""
    with transaction.atomic():
        ConsentText.all_objects.filter(organization=draft.organization, is_published=True).exclude(pk=draft.pk).update(
            is_published=False
        )
        draft.is_published = True
        draft.published_at = timezone.now()
        draft.save(update_fields=["is_published", "published_at"])
        AuditLog.objects.create(
            organization=draft.organization,
            actor=actor,
            action="consent_text_published",
            target_type="consent_text",
            target_id=str(draft.pk),
            payload={"version": draft.version, "sha256": draft.sha256},
        )
    return draft


def publish_text(organization, *, version: str, body: str, title: str = "", policy_url: str = "", actor=None):
    """Новая версия текста становится действующей; прежние согласия перестают действовать (нужно новое)."""
    with transaction.atomic():
        ConsentText.all_objects.filter(organization=organization, is_published=True).update(is_published=False)
        text = ConsentText(
            organization=organization,
            version=version,
            body=body,
            policy_url=policy_url,
            is_published=True,
            published_at=timezone.now(),
            created_by=actor,
        )
        if title:
            text.title = title
        text.save()
        AuditLog.objects.create(
            organization=organization,
            actor=actor,
            action="consent_text_published",
            target_type="consent_text",
            target_id=str(text.pk),
            payload={"version": version, "sha256": text.sha256},
        )
    return text


@dataclass(frozen=True)
class DistributionReport:
    athletes: int
    with_distribution: int
    without_consent: int
    without_distribution: int


def distribution_report(organization) -> DistributionReport:
    """BL-50: сколько спортсменов школы без согласия на распространение (только числа, без ФИО).

    Спортсмен покрыт, если хотя бы у одного представителя его семьи есть действующее согласие на текущий текст
    с галочкой «распространение».
    """

    text = current_text(organization)
    athletes = list(
        Athlete.all_objects.filter(organization=organization, person__is_external=False).values_list("pk", flat=True)
    )
    consents = (
        Consent.all_objects.filter(organization=organization, text=text, revoked_at=None)
        if text
        else Consent.objects.none()
    )
    by_user = {c.user_id: c for c in consents}
    covered_any: set[int] = set()
    covered_distribution: set[int] = set()
    if by_user:
        persons = {}
        for user in User.objects.filter(pk__in=by_user.keys()).only("pk", "person_id"):
            person = person_for(user, organization)
            if person is not None:
                persons.setdefault(person.pk, []).append(by_user[user.pk])
        members = FamilyMember.all_objects.filter(
            organization=organization, person_id__in=persons.keys(), relation__in=REPRESENTATIVE_RELATIONS
        ).values_list("person_id", "family_id")
        family_consents: dict[int, list[Consent]] = {}
        for person_id, family_id in members:
            family_consents.setdefault(family_id, []).extend(persons[person_id])
        for athlete_id, family_id in FamilyAthleteProfile.all_objects.filter(
            organization=organization, family_id__in=family_consents.keys()
        ).values_list("athlete_id", "family_id"):
            covered_any.add(athlete_id)
            if any(c.distribution for c in family_consents[family_id]):
                covered_distribution.add(athlete_id)
    total = len(athletes)
    ids = set(athletes)
    return DistributionReport(
        athletes=total,
        with_distribution=len(covered_distribution & ids),
        without_consent=total - len(covered_any & ids),
        without_distribution=total - len(covered_distribution & ids),
    )
