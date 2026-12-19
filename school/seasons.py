"""Сезоны клуба (BL-57): граница, текущий сезон, списки сезонов, состав сезона.

Сезон — строка `2026-2027`, подпись — `2026/27`. Граница — месяц начала сезона из настройки
`SEASON_START_MONTH` (для клуба — 1 октября, решение владельца 19.12). Позже — поле организации.
"""

from __future__ import annotations

import datetime as dt
import re

from django.conf import settings
from django.db.models import Q, QuerySet
from django.utils import timezone

SEASON_RE = re.compile(r"^(\d{4})-(\d{4})$")
FIRST_SEASON_FROM = 2010  # списки «первый сезон» начинаются с 2010/11


def start_month() -> int:
    return int(getattr(settings, "SEASON_START_MONTH", 10))


def season_of(date: dt.date) -> str:
    """Сезон, в который попадает дата."""
    start_year = date.year if date.month >= start_month() else date.year - 1
    return f"{start_year}-{start_year + 1}"


def current_season(today: dt.date | None = None) -> str:
    return season_of(today or timezone.localdate())


def parse(season: str) -> int | None:
    """Год начала сезона или None, если строка не похожа на сезон."""
    match = SEASON_RE.match(season or "")
    if not match:
        return None
    first, second = int(match.group(1)), int(match.group(2))
    return first if second == first + 1 else None


def season_range(season: str) -> tuple[dt.date, dt.date]:
    """Первый и последний день сезона."""
    start_year = parse(season)
    if start_year is None:
        raise ValueError(f"not a season: {season!r}")
    start = dt.date(start_year, start_month(), 1)
    end = dt.date(start_year + 1, start_month(), 1) - dt.timedelta(days=1)
    return start, end


def label(season: str) -> str:
    """`2026-2027` → `2026/27`."""
    start_year = parse(season)
    if start_year is None:
        return season or ""
    return f"{start_year}/{str(start_year + 1)[-2:]}"


def shift(season: str, years: int) -> str:
    start_year = parse(season)
    if start_year is None:
        raise ValueError(f"not a season: {season!r}")
    return f"{start_year + years}-{start_year + years + 1}"


def seasons_back(n: int, today: dt.date | None = None) -> list[str]:
    """Текущий сезон и n-1 предыдущих, от нового к старому."""
    current = current_season(today)
    return [shift(current, -i) for i in range(max(n, 0))]


def first_season_choices() -> list[tuple[str, str]]:
    """Варианты поля «Первый сезон»: «Не указан» и сезоны от текущего назад до 2010/11.

    Вызывается Django при каждой проверке, поэтому новый сезон появляется сам, без миграции.
    """
    current_start = parse(current_season())
    seasons = [f"{year}-{year + 1}" for year in range(current_start, FIRST_SEASON_FROM - 1, -1)]
    return [("unknown", "Не указан"), *[(s, label(s)) for s in seasons]]


def overlaps_season_q(season: str, prefix: str = "") -> Q:
    """Условие «период пересекает сезон» для `ClubMembership`.

    Начало периода — дата начала или сезон начала (пусто — давно); конец — дата окончания или сезон
    окончания (пусто — продолжается). Сезоны сравниваются как строки: формат `YYYY-YYYY` упорядочен.
    """
    start, end = season_range(season)
    p = prefix
    starts_before_end = (
        Q(**{f"{p}date_from__lte": end})
        | Q(**{f"{p}date_from__isnull": True, f"{p}season_from__lte": season})
        | Q(**{f"{p}date_from__isnull": True, f"{p}season_from": ""})
    )
    ends_after_start = (
        Q(**{f"{p}date_to__gte": start})
        | Q(**{f"{p}date_to__isnull": True, f"{p}season_to__gte": season})
        | Q(**{f"{p}date_to__isnull": True, f"{p}season_to": ""})
    )
    return starts_before_end & ends_after_start


def roster(season: str, club, queryset: QuerySet | None = None) -> QuerySet:
    """Спортсмены, у которых есть период в клубе, пересекающий сезон (открытый период продолжается)."""
    from .models import Athlete

    queryset = queryset if queryset is not None else Athlete.objects.all()
    q = overlaps_season_q(season, prefix="club_memberships__") & Q(club_memberships__club=club)
    return queryset.filter(q).distinct()
