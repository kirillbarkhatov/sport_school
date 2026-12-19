"""«Добавить спортсмена», шаг 2 — «Найдено в базе» (BL-64).

По ФИО (без учёта регистра и «ё») и дате или году рождения:
- карточки клуба: в составе, бывший, внешний, без клуба — «Открыть», «Вернуть в состав», «Объединить»;
- спортсмены федераций (`ExternalAthlete`, платформенные данные): источник, команда, регион, профиль, число стартов и
  последний старт по `RaceResult`;
- трансляции школы (`ResultEntry`): соревнование, группа, клуб.
Ничего не меняет; создание карточки со связью с федерацией — `actions.create_athlete(external_athlete_id=…)`.
"""

from __future__ import annotations

import re

from django.db.models import Count, Max, Prefetch

from school import clubs
from school.club_import import normalize_name
from school.merge import similar_athletes

LIMIT = 10


def _pattern(value: str) -> str:
    """Регулярное выражение для `iregex`: «е» и «ё» — одно и то же."""
    return "".join("[её]" if ch in "её" else re.escape(ch) for ch in normalize_name(value))


def _tokens_match(full_name: str, surname: str, name: str) -> bool:
    words = [normalize_name(w) for w in (full_name or "").replace(",", " ").split()]
    return bool(words) and words[0] == normalize_name(surname) and (not name or normalize_name(name) in words[1:])


def card_status(athlete, member_ids: set[int]) -> str:
    if athlete.pk in member_ids:
        return "member"
    if getattr(athlete.person, "is_external", False):
        return "external"
    state = clubs.current_club(athlete).state
    if state == clubs.NO_CLUB:
        return "no_club"
    if athlete.club_memberships.exists():
        return "former"
    return "no_club"


def cards(organization, surname: str, name: str, born) -> list[dict]:
    # Явный фильтр по организации: при выключенном ORGS_ENFORCE_SCOPING менеджер не видит чужие карточки.
    found = [a for a in similar_athletes(surname, name, born, limit=50) if a.organization_id == organization.pk][
        :LIMIT
    ]
    member_ids = clubs.active_member_ids([a.pk for a in found], organization)
    return [
        {
            "id": a.pk,
            "name": " ".join(x for x in (a.person.surname, a.person.name, a.person.middlename) if x),
            "date_of_birth": a.person.date_of_birth,
            "club": clubs.current_club(a).label,
            "status": card_status(a, member_ids),
            "same_birth": bool(born and a.person.date_of_birth == born),
        }
        for a in found
    ]


def federation(organization, surname: str, name: str, year: int | None) -> list[dict]:
    from federations.models import ExternalAthlete, RaceResult
    from school.models import AthleteExternalLink

    queryset = (
        ExternalAthlete.objects.select_related("source")
        .prefetch_related(
            Prefetch("club_links", queryset=AthleteExternalLink.all_objects.filter(organization=organization))
        )
        .filter(full_name__iregex=r"^\s*" + _pattern(surname))
    )
    if year:
        queryset = queryset.filter(birth_year=year)
    candidates = [a for a in queryset.order_by("-last_seen_at")[:100] if _tokens_match(a.full_name, surname, name)]
    candidates = candidates[:LIMIT]
    stats = {
        row["athlete_id"]: row
        for row in RaceResult.objects.filter(athlete_id__in=[a.pk for a in candidates])
        .values("athlete_id")
        .annotate(starts=Count("id"), last=Max("protocol__competition__date_start"))
    }
    out = []
    for a in candidates:
        row = stats.get(a.pk, {})
        out.append(
            {
                "id": a.pk,
                "source": a.source.name,
                "full_name": a.full_name,
                "birth_year": a.birth_year,
                "gender": {"M": "male", "F": "female"}.get(a.gender, ""),
                "team": a.team,
                "region": a.region,
                "profile_url": a.profile_url,
                "starts": row.get("starts", 0),
                "last_start": row.get("last"),
                "linked_athlete_ids": [link.athlete_id for link in a.club_links.all()],
            }
        )
    return out


def live(organization, surname: str, name: str, year: int | None) -> list[dict]:
    from results.models import ResultEntry

    queryset = ResultEntry.objects.select_related("event", "group").filter(
        event__organization=organization, full_name__iregex=r"^\s*" + _pattern(surname), removed=False
    )
    if year:
        queryset = queryset.filter(birth_year=year)
    out = []
    for entry in queryset.order_by("-event_id")[:100]:
        if not _tokens_match(entry.full_name, surname, name):
            continue
        out.append(
            {
                "event_id": entry.event_id,
                "event": entry.event.title,
                "date": entry.event.protocol_date or "",
                "group": entry.group.name,
                "full_name": entry.full_name,
                "birth_year": entry.birth_year,
                "club": entry.club,
            }
        )
        if len(out) >= LIMIT:
            break
    return out


def search(organization, *, surname: str, name: str = "", born=None) -> dict:
    year = born.year if born else None
    return {
        "cards": cards(organization, surname, name, born),
        "federation": federation(organization, surname, name, year),
        "live": live(organization, surname, name, year),
    }
