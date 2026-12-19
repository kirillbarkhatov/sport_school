"""Разделы кабинета менеджера (BL-58, C4): «Файлы без спортсмена», «Бывшие спортсмены», «Перенос состава».

- Файлы без спортсмена — загруженные файлы без привязки к спортсмену или соревнованию (BL-46), кроме загрузок
  из Кабинета, которые ждут проверки. Подсказка — спортсмен, чья фамилия есть в имени файла. Удаление включает
  владелец (флаг организации); пока он выключен, сервер отвечает 403.
- Бывшие — спортсмены организации не из текущего состава, у которых остались следы членства: клуб в карточке
  человека, тренировочные группы или период в клубе, закрытый в этом или прошлом сезоне.
- Перенос состава (1 сентября – 31 октября): «не продолжает» закрывает период уходящим сезоном.
"""

from __future__ import annotations

import datetime as dt
import re

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from access.services import audit
from school import clubs, seasons
from school.club_import import normalize_name
from school.models import Athlete, Document, DocumentType

from .actions import ActionError, attach_document

TRANSFER_MONTHS = (9, 10)
_WORD = re.compile(r"[a-zа-яё]+", re.IGNORECASE)


# --- Файлы без спортсмена ----------------------------------------------------------------------------------


def unbound_queryset():
    return (
        Document.objects.filter(athlete_links__isnull=True, competition_links__isnull=True, submissions__isnull=True)
        .filter(file__regex=r"^(club-import|documents)/")
        .order_by("-created_at", "-pk")
    )


def _surname_index(organization) -> dict[str, list[Athlete]]:
    index: dict[str, list[Athlete]] = {}
    for athlete in Athlete.objects.filter(organization=organization).select_related("person"):
        key = normalize_name(athlete.person.surname)
        if len(key) >= 3:
            index.setdefault(key, []).append(athlete)
    return index


def _guess_type(name: str) -> str:
    text = normalize_name(name)
    for needle, doc_type in (
        ("справк", DocumentType.MED_CERT),
        ("мед", DocumentType.MED_CERT),
        ("страх", DocumentType.INSURANCE),
        ("свидет", DocumentType.BIRTH_CERTIFICATE),
        ("омс", DocumentType.OMS),
        ("полис", DocumentType.OMS),
    ):
        if needle in text:
            return doc_type
    return ""


def hint(document: Document, index: dict[str, list[Athlete]], members: set[int]) -> dict | None:
    """Подсказка по имени файла: спортсмен (если фамилия однозначна) и тип документа."""
    name = f"{document.original_name} {document.file.name.rsplit('/', 1)[-1]}"
    words = {normalize_name(w) for w in _WORD.findall(name)}
    found = [a for w in words for a in index.get(w, [])]
    unique = {a.pk: a for a in found}
    if len(unique) > 1:
        current = [a for a in unique.values() if a.pk in members]
        unique = {a.pk: a for a in current} if len(current) == 1 else unique
    if len(unique) != 1:
        return None
    athlete = next(iter(unique.values()))
    return {
        "athlete_id": athlete.pk,
        "athlete": f"{athlete.person.surname} {athlete.person.name}".strip(),
        "doc_type": _guess_type(name),
    }


def unbound(organization, *, limit: int = 200) -> dict:
    queryset = unbound_queryset()
    total = queryset.count()
    documents = list(queryset[:limit])
    index = _surname_index(organization)
    members = clubs.active_member_ids([a.pk for group in index.values() for a in group], organization)
    return {
        "total": total,
        "items": [
            {
                "id": d.pk,
                "name": d.original_name or d.file.name.rsplit("/", 1)[-1],
                "size": d.size,
                "mime_type": d.mime_type or "",
                "created_at": d.created_at,
                "hint": hint(d, index, members),
            }
            for d in documents
        ],
    }


def unbound_document(document_id: int) -> Document | None:
    return unbound_queryset().filter(pk=document_id).first()


@transaction.atomic
def bind(document: Document, athlete: Athlete, data: dict, *, organization, actor):
    return attach_document(athlete, document, data, organization=organization, actor=actor, action="manage_file_bind")


# --- Бывшие спортсмены -------------------------------------------------------------------------------------


def former(organization) -> list[dict]:
    own = clubs.organization_clubs(organization)
    if not own:
        return []
    club = own[0]
    recent = {seasons.current_season(), seasons.shift(seasons.current_season(), -1)}
    current_ids = set(
        Athlete.objects.filter(
            organization=organization,
            club_memberships__club=club,
            club_memberships__season_to="",
            club_memberships__date_to__isnull=True,
        ).values_list("pk", flat=True)
    )
    candidates = (
        Athlete.objects.filter(organization=organization)
        .filter(
            Q(person__club=club)
            | Q(groups_athletes__isnull=False)
            | Q(club_memberships__club=club, club_memberships__season_to__in=recent)
        )
        .exclude(pk__in=current_ids)
        .select_related("person")
        .prefetch_related("groups_athletes", "club_memberships")
        .distinct()
        .order_by("person__surname", "person__name")
    )
    out = []
    for athlete in candidates:
        person = athlete.person
        closed = [m for m in athlete.club_memberships.all() if m.club_id == club.pk and not m.is_open]
        last = max(closed, key=lambda m: (m.season_to, m.date_to or dt.date.min), default=None)
        groups = [g.name for g in athlete.groups_athletes.all()]
        out.append(
            {
                "id": athlete.pk,
                "name": " ".join(x for x in (person.surname, person.name, person.middlename) if x),
                "date_of_birth": person.date_of_birth,
                "left": seasons.label(last.season_to) if last else "",
                "groups": groups,
                "club_mark": person.club_id == club.pk,
                "needs_close": bool(groups) or person.club_id == club.pk,
            }
        )
    return out


@transaction.atomic
def close_former(organization, athlete_ids: list[int], *, actor) -> int:
    """Убрать следы членства у бывших: клуб в карточке человека и группы. Периоды не трогаются."""
    own = clubs.organization_clubs(organization)
    allowed = {row["id"] for row in former(organization)}
    closed = 0
    for athlete in Athlete.objects.filter(pk__in=set(athlete_ids) & allowed).select_related("person"):
        person = athlete.person
        if own and person.club_id == own[0].pk:
            person.club = None
            person.save(update_fields=["club"])
        athlete.groups_athletes.clear()
        audit(organization, actor, "manage_former_close", "athlete", athlete.pk)
        closed += 1
    return closed


# --- Перенос состава ---------------------------------------------------------------------------------------


def transfer_open(today: dt.date | None = None) -> bool:
    return (today or timezone.localdate()).month in TRANSFER_MONTHS


def ending_season(today: dt.date | None = None) -> str:
    """Сезон, который заканчивается к переносу: в сентябре — текущий, в октябре — только что закончившийся."""
    today = today or timezone.localdate()
    return seasons.season_of(dt.date(today.year, 9, 30))


@transaction.atomic
def transfer(organization, athlete_ids: list[int], *, actor, today: dt.date | None = None) -> int:
    if not transfer_open(today):
        raise ActionError("Перенос состава открыт с 1 сентября по 31 октября.")
    season = ending_season(today)
    done = 0
    for athlete in Athlete.objects.filter(pk__in=athlete_ids, organization=organization).select_related("person"):
        membership = clubs.open_membership(athlete)
        if membership is None:
            continue
        clubs.close_period(membership, season_to=season, actor=actor)
        athlete.groups_athletes.clear()
        audit(organization, actor, "manage_transfer_leave", "athlete", athlete.pk, season=season)
        done += 1
    return done
