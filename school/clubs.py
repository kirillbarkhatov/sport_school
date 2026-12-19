"""Клуб спортсмена и история клубов (BL-57).

Текущий клуб — открытый период `ClubMembership`: клуб или «без клуба». Нет записей — «клуб не указан», и тогда
`Person.club` остаётся как есть (переходный период, expand → contract). При изменении открытого периода
`Person.club` обновляется копией текущего клуба: на нём держатся фильтры, правило «внешнего», заявки и трансляция.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

from django.db import transaction
from django.utils import timezone

from organizations.models import AuditLog

from . import seasons
from .models import Athlete, Club, ClubMembership

IN_CLUB, NO_CLUB, UNKNOWN = "club", "no_club", "unknown"


@dataclass
class CurrentClub:
    state: str  # club / no_club / unknown
    club: Club | None = None
    membership: ClubMembership | None = None

    @property
    def label(self) -> str:
        if self.state == IN_CLUB:
            return self.club.name
        if self.state == NO_CLUB:
            return "Без клуба"
        return "Клуб не указан"


def open_membership(athlete: Athlete) -> ClubMembership | None:
    return athlete.club_memberships.filter(season_to="", date_to__isnull=True).select_related("club").first()


def current_club(athlete: Athlete) -> CurrentClub:
    membership = open_membership(athlete)
    if membership is not None:
        if membership.club_id:
            return CurrentClub(IN_CLUB, membership.club, membership)
        return CurrentClub(NO_CLUB, None, membership)
    return CurrentClub(UNKNOWN)


def organization_clubs(organization) -> list[Club]:
    """Карточки клубов, связанные с организацией платформы (у клуба — одна)."""
    if organization is None:
        return []
    return list(Club.objects.filter(organization=organization))


def is_active_member(athlete_id: int, organization) -> bool:
    return active_member_ids([athlete_id], organization) == {athlete_id}


def active_member_ids(athlete_ids, organization) -> set[int]:
    """Кто из спортсменов сейчас в клубе организации (открытый период)."""
    clubs = organization_clubs(organization)
    if not clubs:
        return set()
    return set(
        ClubMembership.objects.filter(
            athlete_id__in=list(athlete_ids), club__in=clubs, season_to="", date_to__isnull=True
        ).values_list("athlete_id", flat=True)
    )


def _sync_person_club(athlete: Athlete) -> None:
    current = current_club(athlete)
    if current.state == UNKNOWN:
        return  # нет открытого периода — Person.club не трогаем, кроме явного закрытия (см. close_period)
    person = athlete.person
    club_id = current.club.pk if current.club else None
    if person.club_id != club_id:
        person.club_id = club_id
        person.save(update_fields=["club"])


def _audit(action: str, membership: ClubMembership, actor=None, **payload) -> None:
    AuditLog.objects.create(
        organization_id=membership.organization_id,
        actor=actor if getattr(actor, "pk", None) else None,
        action=action,
        target_type="club_membership",
        target_id=str(membership.pk),
        payload={"athlete": membership.athlete_id, "club": membership.club_id, **payload},
    )


@transaction.atomic
def open_period(
    athlete: Athlete,
    club: Club | None,
    *,
    season_from: str = "",
    date_from: dt.date | None = None,
    source: str = ClubMembership.Source.MANAGER,
    confirmed: bool = True,
    note: str = "",
    actor=None,
) -> ClubMembership:
    """Открыть период (текущий клуб). Прежний открытый период закрывается днём раньше / прошлым сезоном."""
    previous = open_membership(athlete)
    if previous is not None:
        if previous.club_id == (club.pk if club else None):
            return previous
        close_period(previous, date_to=(date_from - dt.timedelta(days=1)) if date_from else None, actor=actor)
    membership = ClubMembership(
        athlete=athlete,
        club=club,
        season_from=season_from or (seasons.season_of(date_from) if date_from else ""),
        date_from=date_from,
        source=source,
        confirmed=confirmed,
        note=note,
        created_by=actor if getattr(actor, "pk", None) else None,
    )
    membership.full_clean(exclude=["athlete", "organization", "created_by", "club"])
    membership.save()
    _sync_person_club(athlete)
    _audit("club_membership_open", membership, actor, source=source)
    return membership


@transaction.atomic
def close_period(
    membership: ClubMembership,
    *,
    date_to: dt.date | None = None,
    season_to: str = "",
    actor=None,
    clear_person_club: bool = True,
) -> ClubMembership:
    """Закрыть период датой или сезоном (без даты и сезона — текущей датой)."""
    if not membership.is_open:
        return membership
    if date_to is None and not season_to:
        date_to = timezone.localdate()
    membership.date_to = date_to
    if date_to and membership.date_from and date_to < membership.date_from:
        membership.date_to = membership.date_from
    membership.season_to = season_to or (seasons.season_of(membership.date_to) if membership.date_to else "")
    if membership.season_from and membership.season_to < membership.season_from:
        membership.season_to = membership.season_from
    membership.save(update_fields=["date_to", "season_to"])
    athlete = membership.athlete
    if clear_person_club and open_membership(athlete) is None:
        person = athlete.person
        if membership.club_id and person.club_id == membership.club_id:
            person.club = None
            person.save(update_fields=["club"])
    _audit("club_membership_close", membership, actor, season_to=membership.season_to)
    return membership


@transaction.atomic
def add_period(
    athlete: Athlete,
    club: Club | None,
    *,
    season_from: str = "",
    season_to: str = "",
    date_from: dt.date | None = None,
    date_to: dt.date | None = None,
    source: str = ClubMembership.Source.MANAGER,
    confirmed: bool = True,
    note: str = "",
    actor=None,
) -> ClubMembership:
    """Добавить период в историю. Без окончания — это открытый период (см. `open_period`)."""
    if not season_to and date_to is None:
        return open_period(
            athlete,
            club,
            season_from=season_from,
            date_from=date_from,
            source=source,
            confirmed=confirmed,
            note=note,
            actor=actor,
        )
    membership = ClubMembership(
        athlete=athlete,
        club=club,
        season_from=season_from or (seasons.season_of(date_from) if date_from else ""),
        season_to=season_to or seasons.season_of(date_to),
        date_from=date_from,
        date_to=date_to,
        source=source,
        confirmed=confirmed,
        note=note,
        created_by=actor if getattr(actor, "pk", None) else None,
    )
    membership.full_clean(exclude=["athlete", "organization", "created_by", "club"])
    membership.save()
    _audit("club_membership_add", membership, actor, source=source)
    return membership


@transaction.atomic
def update_period(membership: ClubMembership, *, actor=None, **fields) -> ClubMembership:
    allowed = {"club", "season_from", "season_to", "date_from", "date_to", "note", "confirmed"}
    for name, value in fields.items():
        if name in allowed:
            setattr(membership, name, value if value is not None or name in ("club", "date_from", "date_to") else "")
    if membership.date_to and not membership.season_to:
        membership.season_to = seasons.season_of(membership.date_to)
    if membership.date_from and not membership.season_from:
        membership.season_from = seasons.season_of(membership.date_from)
    membership.full_clean(exclude=["athlete", "organization", "created_by", "club"])
    membership.save()
    _sync_person_club(membership.athlete)
    _audit("club_membership_update", membership, actor, fields=sorted(fields))
    return membership


@transaction.atomic
def delete_period(membership: ClubMembership, *, actor=None) -> None:
    athlete = membership.athlete
    was_open, club_id = membership.is_open, membership.club_id
    _audit("club_membership_delete", membership, actor)
    membership.delete()
    if was_open and club_id and athlete.person.club_id == club_id:
        athlete.person.club = None
        athlete.person.save(update_fields=["club"])


def history(athlete: Athlete) -> list[dict]:
    """Периоды для показа: клуб, сезоны и даты, от нового к старому."""
    out = []
    for m in athlete.club_memberships.select_related("club").order_by("-season_from", "-date_from", "-pk"):
        out.append(
            {
                "id": m.pk,
                "club": m.club.name if m.club_id else "Без клуба",
                "club_id": m.club_id,
                "season_from": m.season_from,
                "season_to": m.season_to,
                "date_from": m.date_from,
                "date_to": m.date_to,
                "is_open": m.is_open,
                "source": m.source,
                "confirmed": m.confirmed,
                "note": m.note,
            }
        )
    return out


def former_clubs(athlete: Athlete) -> list[str]:
    """«Бывшие клубы» — названия и сезоны закрытых периодов."""
    out = []
    for m in athlete.club_memberships.select_related("club").exclude(season_to="", date_to__isnull=True):
        name = m.club.name if m.club_id else "Без клуба"
        span = "–".join(seasons.label(s) for s in (m.season_from, m.season_to) if s)
        out.append(f"{name} ({span})" if span else name)
    return out
