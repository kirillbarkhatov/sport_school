"""Выдача и отзыв доступа представителей (BL-35, BL-36).

Каждое действие пишется в `organizations.AuditLog` (действия `access_*`). Доступ представителя — это:
связь пользователя с человеком (`link_user_person`, `UserPersonLink` → «подтверждено», `Membership.person`) и
активное членство в организации (`set_user_approval`). Выдаёт доступ только `grant` (BL-66): приглашение,
«Связать», карточка в /manage/, Кабинет, автоодобрение по Telegram ID в /start и онбординг в чатах.
`UserAthleteLink` больше не пишется (Кабинет читает семьи); отзыв удаляет и старые связи. Права проверяются по
базе на каждом запросе, кэша доступа нет.

Представитель создаётся только через `create_representative` — с проверкой дублей (тот же Telegram ID в
организации, то же ФИО в семье).

Совпадение заявки с человеком по ФИО и году — только подсказка: доступ выдаёт действие сотрудника или
приглашение, адресованное конкретному человеку.
"""

from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from organizations.accounts import set_user_approval
from organizations.auth import link_user_person, unlink_user_person
from organizations.context import organization_context
from organizations.models import AuditLog, Membership
from school.models import Athlete, FamilyMember, Person
from users.models import UserAthleteLink, UserPersonLink, UserPersonLinkStatus

from .models import RepresentativeInvitation

INVITATION_DAYS = 7
START_PREFIX = "inv_"
# Взрослые члены семьи, которым выдаётся доступ к детям семьи
REPRESENTATIVE_RELATIONS = ("mother", "father", "guardian", "representative", "grandmother", "grandfather")
POSTPONE_DAYS = 3


class AccessError(Exception):
    """Действие невозможно; текст — для сотрудника или пользователя бота."""


def token_hash(token: str) -> str:
    return hashlib.sha256((token or "").encode()).hexdigest()


def audit(organization, actor, action: str, target_type: str = "", target_id="", **payload) -> AuditLog:
    return AuditLog.objects.create(
        organization=organization,
        actor=actor if getattr(actor, "pk", None) else None,
        action=action,
        target_type=target_type,
        target_id=str(target_id or ""),
        payload=payload,
    )


# --- Приглашения ----------------------------------------------------------------------------------------------


def create_invitation(
    person: Person, *, family=None, actor=None, days: int = INVITATION_DAYS, needs_approval: bool = False
):
    """Новая ссылка на человека. Прежние действующие ссылки на него отменяются: действует одна.

    `needs_approval` — приглашение от представителя из Кабинета (BL-68): подтверждение создаёт заявку менеджеру."""
    token = secrets.token_urlsafe(32)  # 43 символа: «inv_» + токен укладывается в 64 символа start-параметра
    now = timezone.now()
    with transaction.atomic():
        for old in RepresentativeInvitation.objects.select_for_update().filter(
            person=person, accepted_at__isnull=True, revoked_at__isnull=True, expires_at__gt=now
        ):
            _revoke(old, actor, "replaced")
        invitation = RepresentativeInvitation.objects.create(
            organization_id=person.organization_id,
            person=person,
            family=family,
            token_hash=token_hash(token),
            created_by=actor,
            expires_at=now + timedelta(days=days),
            needs_approval=needs_approval,
        )
        audit(
            invitation.organization,
            actor,
            "access_invitation_created",
            "representative_invitation",
            invitation.pk,
            person=person.pk,
            family=getattr(family, "pk", None),
            expires_at=invitation.expires_at.isoformat(),
            **({"needs_approval": True} if needs_approval else {}),
        )
    return invitation, token


def _revoke(invitation: RepresentativeInvitation, actor, reason: str) -> None:
    invitation.revoked_at = timezone.now()
    invitation.revoked_by = actor if getattr(actor, "pk", None) else None
    invitation.revoke_reason = reason
    invitation.save(update_fields=["revoked_at", "revoked_by", "revoke_reason"])
    audit(
        invitation.organization,
        actor,
        "access_invitation_revoked",
        "representative_invitation",
        invitation.pk,
        reason=reason,
    )


def revoke_invitation(invitation: RepresentativeInvitation, actor) -> None:
    with transaction.atomic():
        invitation = RepresentativeInvitation.objects.select_for_update().get(pk=invitation.pk)
        if not invitation.is_open:
            raise AccessError("Приглашение уже не действует")
        _revoke(invitation, actor, "cancelled")


def invitation_by_token(token: str) -> RepresentativeInvitation | None:
    """Приглашение по токену из ссылки — в любой организации (бот работает вне контекста адреса сайта)."""
    if not token:
        return None
    return (
        RepresentativeInvitation.all_objects.select_related("organization", "person", "family")
        .filter(token_hash=token_hash(token))
        .first()
    )


@dataclass(frozen=True)
class InvitationPreview:
    invitation: RepresentativeInvitation
    representative: str
    relation: str
    children: list[str]


def preview(invitation: RepresentativeInvitation) -> InvitationPreview:
    """Что показать в боте до подтверждения: «Вы — Анна Иванова, мама Ивана?» — только имена, без дат и контактов."""
    with organization_context(invitation.organization):
        person = invitation.person
        member = None
        if invitation.family_id:
            member = FamilyMember.objects.filter(family_id=invitation.family_id, person=person).first()
        children = [
            a.person.name or ""
            for a in _family_athletes(person, invitation.family_id).select_related("person").order_by("person__name")
        ]
    relation = member.get_relation_display().lower() if member else ""
    return InvitationPreview(
        invitation, f"{person.name} {person.surname}".strip(), relation, [c for c in children if c]
    )


def _family_athletes(person: Person, family_id=None):
    families = FamilyMember.objects.filter(person=person, relation__in=REPRESENTATIVE_RELATIONS).values("family_id")
    if family_id:
        families = families.filter(family_id=family_id)
    return Athlete.objects.filter(family_profiles__family_id__in=families).distinct()


def check_open(invitation: RepresentativeInvitation | None) -> RepresentativeInvitation:
    if invitation is None:
        raise AccessError("Ссылка не найдена. Попросите администратора прислать новую.")
    state = invitation.state
    if state == RepresentativeInvitation.State.ACCEPTED:
        raise AccessError("Эта ссылка уже использована. Если это были не вы — напишите администратору.")
    if state == RepresentativeInvitation.State.EXPIRED:
        raise AccessError("Срок ссылки истёк. Попросите администратора прислать новую.")
    if state == RepresentativeInvitation.State.REVOKED:
        raise AccessError("Ссылка отменена. Попросите администратора прислать новую.")
    if invitation.organization.status != "active":
        raise AccessError("Организация сейчас не принимает приглашения.")
    return invitation


def accept_invitation(token: str, user) -> RepresentativeInvitation:
    """Пользователь подтвердил «Да, это я»: связь с человеком, доступ к детям семьи, журнал. Повтор — ошибка."""
    found = invitation_by_token(token)
    check_open(found)
    organization = found.organization
    with organization_context(organization), transaction.atomic():
        invitation = check_open(
            RepresentativeInvitation.all_objects.select_for_update(of=("self",))
            .select_related("organization", "person")
            .get(pk=found.pk)
        )
        person = invitation.person
        current = _person_in_org(user, organization)
        if current is not None and current.pk != person.pk:
            raise AccessError(
                "Ваша учётная запись уже связана с другим человеком. Напишите администратору, он поправит связь."
            )
        if invitation.needs_approval:
            _request_from_invitation(user, invitation)
        else:
            grant(user, person, actor=invitation.created_by, reason="invitation")
        invitation.accepted_by, invitation.accepted_at = user, timezone.now()
        invitation.save(update_fields=["accepted_by", "accepted_at"])
        audit(
            organization,
            user,
            "access_invitation_accepted",
            "representative_invitation",
            invitation.pk,
            person=person.pk,
            user=user.pk,
        )
    return invitation


def inviter_label(invitation: RepresentativeInvitation) -> str:
    """«Пригласил(а): Анна Иванова, мама» — для заявки в «Доступ» (без контактов)."""
    inviter = invitation.created_by
    if inviter is None:
        return ""
    person = _person_in_org(inviter, invitation.organization)
    name = f"{person.name} {person.surname}".strip() if person else (inviter.get_full_name() or "представитель")
    member = None
    if person is not None and invitation.family_id:
        member = FamilyMember.objects.filter(family_id=invitation.family_id, person=person).first()
    return f"{name}, {member.get_relation_display().lower()}" if member else name


def _request_from_invitation(user, invitation: RepresentativeInvitation) -> None:
    """BL-68: приглашённый представителем подтвердил «Да, это я» — заявка в «Доступ» с подсказкой на человека;
    менеджер одобряет одним нажатием «Связать» (`grant`)."""
    from organizations.auth import request_join

    organization = invitation.organization
    request_join(user, organization)
    link, _ = UserPersonLink.objects.select_for_update().get_or_create(user=user)
    if link.status == UserPersonLinkStatus.APPROVED and link.suggested_person_id == invitation.person_id:
        return
    link.suggested_person = invitation.person
    link.matched_reasons = sorted({*(link.matched_reasons or []), "invited_by_representative"})
    link.status = UserPersonLinkStatus.PENDING
    link.user_comment = f"Пригласил(а) в Кабинете: {inviter_label(invitation)}"
    link.user_comment_updated_at = timezone.now()
    link.save()
    audit(
        organization,
        user,
        "access_invitation_requested",
        "representative_invitation",
        invitation.pk,
        person=invitation.person_id,
        user=user.pk,
    )


def decline_invitation(token: str, user) -> None:
    """«Нет, это не я»: ссылка отменяется — она попала не к тому человеку."""
    found = check_open(invitation_by_token(token))
    with organization_context(found.organization), transaction.atomic():
        invitation = RepresentativeInvitation.all_objects.select_for_update().get(pk=found.pk)
        if invitation.is_open:
            _revoke(invitation, user, "declined_by_recipient")


def _person_in_org(user, organization):
    from organizations.auth import person_for

    return person_for(user, organization)


# --- Выдача и отзыв доступа -------------------------------------------------------------------------------------


def _ensure_not_held_by_other(user, person: Person) -> None:
    """D27: человек, уже связанный с другой учётной записью, не выдаётся второй — это дубль или чужой человек,
    решает сотрудник (снять доступ у первой или объединить)."""
    from users.models import User

    held = (
        Membership.objects.filter(organization=person.organization, person=person, status=Membership.Status.ACTIVE)
        .exclude(user=user)
        .exists()
        or User.objects.filter(person=person).exclude(pk=user.pk).exists()
    )
    if held:
        raise AccessError("Этот человек уже связан с другой учётной записью — проверьте, не дубль ли это.")


def grant(user, person: Person, *, actor, reason: str) -> bool:
    """Единственный путь выдачи доступа (BL-66): связь с человеком, `Membership.person`, одобрение в организации,
    журнал `access_granted`. Повтор для того же человека ничего не меняет и не пишет журнал. Возвращает,
    изменилось ли что-нибудь."""
    organization = person.organization
    with organization_context(organization), transaction.atomic():
        link, _ = UserPersonLink.objects.select_for_update().get_or_create(user=user)
        membership = Membership.objects.filter(user=user, organization=organization).first()
        current = _person_in_org(user, organization)
        already = (
            link.status == UserPersonLinkStatus.APPROVED
            and link.suggested_person_id == person.pk
            and current is not None
            and current.pk == person.pk
            and membership is not None
            and membership.status == Membership.Status.ACTIVE
        )
        if already:
            return False
        _ensure_not_held_by_other(user, person)
        link.suggested_person = person
        link.matched_reasons = sorted({*(link.matched_reasons or []), reason})
        link.apply_decision(UserPersonLinkStatus.APPROVED, decided_by=actor if getattr(actor, "pk", None) else None)
        link.save()
        fields = link_user_person(user, person)
        fields += set_user_approval(user, True, organization=organization)
        if fields:
            user.save(update_fields=fields)
        Membership.objects.filter(user=user, organization=organization).update(person=person)
        audit(organization, actor, "access_granted", "user", user.pk, person=person.pk, reason=reason)
    return True


def link_request(user, person: Person, actor) -> None:
    """«Связать»: заявка пользователя → человек из семьи, доступ к его детям."""
    with transaction.atomic():
        grant(user, person, actor=actor, reason="manual")
        audit(person.organization, actor, "access_request_linked", "user", user.pk, person=person.pk)


def reject_request(user, actor, organization) -> None:
    with transaction.atomic():
        link, _ = UserPersonLink.objects.get_or_create(user=user)
        link.apply_decision(UserPersonLinkStatus.REJECTED, decided_by=actor)
        link.save()
        fields = unlink_user_person(user, organization) + set_user_approval(user, False, organization=organization)
        if fields:
            user.save(update_fields=fields)
        audit(organization, actor, "access_request_rejected", "user", user.pk)


def postpone_request(user, actor, organization, days: int = POSTPONE_DAYS) -> None:
    """«Отложить»: заявка уходит в конец очереди с отметкой до даты. Статус заявки не меняется."""
    until = timezone.now() + timedelta(days=days)
    audit(organization, actor, "access_request_postponed", "user", user.pk, until=until.isoformat())


def postponed_until(user_ids, organization) -> dict[int, str]:
    """Последняя отметка «отложено» по пользователям, если она ещё действует (ISO-дата)."""
    now = timezone.now().isoformat()
    result: dict[int, str] = {}
    entries = AuditLog.objects.filter(
        organization=organization,
        action="access_request_postponed",
        target_type="user",
        target_id__in=[str(i) for i in user_ids],
    ).order_by("created_at")
    for entry in entries:
        until = (entry.payload or {}).get("until", "")
        result[int(entry.target_id)] = until
    return {uid: until for uid, until in result.items() if until > now}


def revoke_access(user, actor, organization) -> None:
    """Закрыть доступ представителю сразу: связь с человеком, членство, связи со спортсменами."""
    from organizations.permissions import is_privileged

    if user.is_superuser or user.is_staff or is_privileged(user, organization):
        raise AccessError("У сотрудников доступ меняется в консоли организации, не здесь")
    with transaction.atomic():
        person = _person_in_org(user, organization)
        link = UserPersonLink.objects.filter(user=user).first()
        if link is not None:
            link.apply_decision(UserPersonLinkStatus.REJECTED, decided_by=actor, note="доступ отозван")
            link.save()
        fields = unlink_user_person(user, organization) + set_user_approval(user, False, organization=organization)
        if fields:
            user.save(update_fields=fields)
        UserAthleteLink.objects.filter(user=user).delete()
        audit(organization, actor, "access_revoked", "user", user.pk, person=getattr(person, "pk", None))
