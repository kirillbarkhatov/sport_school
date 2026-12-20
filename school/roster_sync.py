"""Актуализация состава клуба по таблице клуба на сезон (BL-56).

Таблица (XLSX) — источник правды: колонка B — ФИО, C — дата рождения (дальше — сроки документов, их сверяет
BL-51). Именная заявка (DOCX) — разряды и пол по разделам «Мужчины … / Женщины …».

Сопоставление — фамилия и имя (NFC, «ё» = «е») и дата рождения:
- карточки с тем же ФИО и той же датой рождения (или без даты) — тот же человек; несколько — дубли, объединяются;
- единственная карточка с тем же ФИО, уже в клубе организации, но с другой датой (заглушка «01.01.год», опечатка)
  — тот же человек, дата исправляется по таблице;
- иначе карточки с тем же ФИО, но все с другой датой — «неоднозначно», в отчёт, без действий.

Действия: найден — открытый период в клубе организации; не найден — новая карточка и открытый период; в базе
клуб организации, но в составе нет — закрытый период прошлым сезоном, `Person.club` пусто, из групп убран.
Остальные спортсмены (другие клубы, без клуба, внешние) не трогаются. Повторный запуск ничего не меняет.
Отчёт — только числа; список с именами — только в локальный файл (`--report`), вне репозитория.
"""

from __future__ import annotations

import datetime as dt
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from django.db import transaction
from django.db.models import Q

from organizations.models import AuditLog
from people import services as people_services
from people.merge import contact_conflicts

from . import clubs, merge, seasons
from .club_import import normalize_name
from .models import Athlete, ClubMembership, Group

FEMALE_PATRONYMIC = ("вна", "чна", "кызы")
MALE_PATRONYMIC = ("вич", "ьич", "оглы")
FEMALE_SURNAME = ("ова", "ева", "ёва", "ина", "ына", "ая", "яя", "ская", "цкая")
MALE_SURNAME = ("ов", "ев", "ёв", "ин", "ын", "ий", "ый", "ой", "ский", "цкий")


@dataclass
class RosterRow:
    row: int
    surname: str
    name: str
    middlename: str
    date_of_birth: dt.date | None
    cells: dict = field(default_factory=dict)

    @property
    def key(self) -> tuple[str, str]:
        return normalize_name(self.surname), normalize_name(self.name)


def _date(value) -> dt.date | None:
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    if isinstance(value, str):
        match = re.search(r"(\d{1,2})\.(\d{1,2})\.(\d{4})", value)
        if match:
            day, month, year = map(int, match.groups())
            try:
                return dt.date(year, month, day)
            except ValueError:
                return None
    return None


def split_fio(text: str) -> tuple[str, str, str]:
    parts = (text or "").split()
    if len(parts) < 2:
        return (parts[0] if parts else ""), "", ""
    return parts[0], parts[1], " ".join(parts[2:])


def read_roster(path: Path, first_row: int, last_row: int) -> list[RosterRow]:
    import openpyxl

    sheet = openpyxl.load_workbook(path, data_only=True, read_only=True).worksheets[0]
    out = []
    for index, values in enumerate(
        sheet.iter_rows(min_row=first_row, max_row=last_row, values_only=True), start=first_row
    ):
        values = list(values) + [None] * 7
        fio = (values[1] or "").strip() if isinstance(values[1], str) else ""
        if not fio:
            continue
        surname, name, middlename = split_fio(fio)
        out.append(
            RosterRow(
                row=index,
                surname=surname,
                name=name,
                middlename=middlename,
                date_of_birth=_date(values[2]),
                cells={
                    "med": values[3],
                    "insurance": values[4],
                    "birth_certificate": values[5],
                    "oms": values[6],
                },
            )
        )
    return out


@dataclass
class ApplicationEntry:
    rank: str
    gender: str


def read_application(path: Path | None) -> dict[tuple[str, str, dt.date | None], ApplicationEntry]:
    """Именная заявка: (фамилия, имя, дата рождения) → разряд и пол по разделу таблицы."""
    if not path:
        return {}
    import docx

    out = {}
    gender = ""
    for table in docx.Document(str(path)).tables:
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells]
            if len(cells) < 4:
                continue
            head = cells[0].lower()
            if head.startswith("мужч") or head.startswith("юнош") or head.startswith("мальч"):
                gender = "male"
                continue
            if head.startswith("женщ") or head.startswith("девуш") or head.startswith("девоч"):
                gender = "female"
                continue
            surname, name, _ = split_fio(cells[1])
            if not name:
                continue
            key = (normalize_name(surname), normalize_name(name), _date(cells[2]))
            out[key] = ApplicationEntry(rank=cells[3].strip(), gender=gender)
    return out


def guess_gender(surname: str, middlename: str, hint: str = "") -> str:
    patronymic = normalize_name(middlename)
    if patronymic.endswith(FEMALE_PATRONYMIC):
        return "female"
    if patronymic.endswith(MALE_PATRONYMIC):
        return "male"
    if hint:
        return hint
    last = normalize_name(surname)
    if last.endswith(FEMALE_SURNAME):
        return "female"
    if last.endswith(MALE_SURNAME):
        return "male"
    return ""


@dataclass
class SyncResult:
    counts: Counter = field(default_factory=Counter)
    rows: list[dict] = field(default_factory=list)  # для локального отчёта (с именами) — не в журнал
    dry_run: bool = False


class _DryRun(Exception):
    pass


def _rank(value: str) -> str:
    valid = {code for code, _ in Athlete.RANK_CHOICES}
    value = (value or "").strip()
    return value if value in valid else ""


def sync(
    organization,
    roster: list[RosterRow],
    application: dict | None = None,
    *,
    previous_season: str | None = None,
    dry_run: bool = False,
    actor=None,
) -> SyncResult:
    result = SyncResult(dry_run=dry_run)
    try:
        with transaction.atomic():
            _sync(organization, roster, application or {}, previous_season, result, actor)
            if dry_run:
                raise _DryRun
    except _DryRun:
        pass
    return result


def _sync(organization, roster, application, previous_season, result: SyncResult, actor) -> None:
    club_list = clubs.organization_clubs(organization)
    if len(club_list) != 1:
        raise ValueError("у организации должна быть ровно одна карточка клуба")
    club = club_list[0]
    previous_season = previous_season or seasons.shift(seasons.current_season(), -1)
    counts = result.counts
    counts["roster"] = len(roster)

    by_name: dict[tuple[str, str], list[Athlete]] = defaultdict(list)
    for athlete in Athlete.objects.select_related("person"):
        p = athlete.person
        by_name[(normalize_name(p.surname), normalize_name(p.name))].append(athlete)

    members: set[int] = set()
    for row in roster:
        named = by_name.get(row.key, [])
        # внешние карточки (из протоколов) — только если своей карточки нет; тогда она перестаёт быть внешней
        same_name = [a for a in named if not a.person.is_external] or named
        same_person = [
            a
            for a in same_name
            if a.person.date_of_birth is None
            or row.date_of_birth is None
            or a.person.date_of_birth == row.date_of_birth
        ]
        entry = application.get((*row.key, row.date_of_birth))
        line = {"row": row.row, "fio": f"{row.surname} {row.name} {row.middlename}".strip()}
        if same_name and not same_person and len(same_name) == 1 and _in_club(same_name[0], club):
            # Единственная карточка с этим ФИО уже в клубе, дата другая — в базе заглушка «01.01.год» или опечатка;
            # таблица клуба — источник правды, дата исправляется
            same_person = same_name
            person = same_name[0].person
            person.date_of_birth = row.date_of_birth
            person.save(update_fields=["date_of_birth"])
            counts["dob_corrected"] += 1
        if same_name and not same_person:
            counts["ambiguous"] += 1
            result.rows.append(
                {**line, "action": "неоднозначно: ФИО есть, дата рождения другая", "cards": [a.pk for a in same_name]}
            )
            continue
        if not same_person:
            athlete = _create(row, entry, club, result, actor)
            members.add(athlete.pk)
            continue
        counts["found_rows"] += 1
        counts["found_cards"] += len(same_person)
        keep = merge.suggest_keep(same_person)
        for drop in [a for a in same_person if a.pk != keep.pk]:
            conflicts = contact_conflicts(keep.person, drop.person)
            if conflicts:  # BL-74: автоматически — только безопасные пары, остальное — в отчёт менеджеру
                counts["merge_needs_review"] += 1
                result.rows.append(
                    {**line, "action": "дубль: разные контакты, объединить вручную", "cards": [keep.pk, drop.pk]}
                )
                continue
            report = merge.merge_athletes(keep, drop, actor=actor)
            counts["merged_pairs"] += 1
            result.rows.append({**line, "action": "объединены карточки", "keep": keep.pk, "drop": report.drop_id})
            for lst in by_name.values():
                if drop in lst:
                    lst.remove(drop)
        keep.refresh_from_db()
        if keep.person.is_external:
            keep.person.is_external = False
            keep.person.save(update_fields=["is_external"])
            counts["external_adopted"] += 1
        _fill_known(keep, row, entry, counts)
        current = clubs.open_membership(keep)
        if current is not None and current.club_id == club.pk:
            counts["already_member"] += 1
        else:
            clubs.open_period(keep, club, source=ClubMembership.Source.IMPORT, confirmed=True, actor=actor)
            counts["opened"] += 1
            result.rows.append({**line, "action": "открыт период в клубе", "athlete": keep.pk})
        members.add(keep.pk)

    # Бывшие: клуб организации в карточке или открытый период в клубе, а в составе нет
    former = (
        Athlete.objects.select_related("person")
        .filter(
            Q(person__club=club)
            | Q(club_memberships__club=club, club_memberships__season_to="", club_memberships__date_to__isnull=True)
        )
        .exclude(pk__in=members)
        .distinct()
    )
    for athlete in list(former):
        _close_former(athlete, club, previous_season, result, actor)

    AuditLog.objects.create(
        organization=organization,
        actor=actor if getattr(actor, "pk", None) else None,
        action="club_roster_sync",
        target_type="club",
        target_id=str(club.pk),
        payload={"counts": dict(counts), "dry_run": result.dry_run},
    )


def _in_club(athlete: Athlete, club) -> bool:
    if athlete.person.club_id == club.pk:
        return True
    return athlete.club_memberships.filter(club=club, season_to="", date_to__isnull=True).exists()


def _create(row: RosterRow, entry, club, result: SyncResult, actor) -> Athlete:
    counts = result.counts
    gender = guess_gender(row.surname, row.middlename, entry.gender if entry else "")
    if not gender:
        counts["gender_unknown"] += 1
    # BL-70: поиск — через сервис people (ФИО с «ё» = «е» + дата рождения); без даты — новый человек
    match = (
        people_services.find_person(surname=row.surname, name=row.name, born=row.date_of_birth)
        if row.date_of_birth
        else None
    )
    if match is not None and match.kind == people_services.EXACT:
        person = match.person
        counts["person_reused"] += 1
    else:
        person = people_services.create_person(
            source="roster_import",
            actor=actor,
            surname=row.surname,
            name=row.name,
            middlename=row.middlename or None,
            date_of_birth=row.date_of_birth,
            gender=gender,
        )
    athlete = people_services.ensure_role(person, people_services.ATHLETE, rank=_rank(entry.rank) if entry else "")
    if entry and athlete.rank:
        counts["rank_set"] += 1
    clubs.open_period(athlete, club, source=ClubMembership.Source.IMPORT, confirmed=True, actor=actor)
    counts["created"] += 1
    result.rows.append(
        {
            "row": row.row,
            "fio": f"{row.surname} {row.name} {row.middlename}".strip(),
            "action": "заведена карточка",
            "athlete": athlete.pk,
            "gender": gender or "не указан",
        }
    )
    return athlete


def _fill_known(athlete: Athlete, row: RosterRow, entry, counts: Counter) -> None:
    person = athlete.person
    fields = []
    if person.date_of_birth is None and row.date_of_birth:
        person.date_of_birth = row.date_of_birth
        fields.append("date_of_birth")
        counts["dob_filled"] += 1
    if not person.middlename and row.middlename:
        person.middlename = row.middlename
        fields.append("middlename")
    if fields:
        person.save(update_fields=fields)
    if entry and not athlete.rank and _rank(entry.rank):
        athlete.rank = _rank(entry.rank)
        athlete.save(update_fields=["rank"])
        counts["rank_set"] += 1


def _close_former(athlete: Athlete, club, previous_season: str, result: SyncResult, actor) -> None:
    counts = result.counts
    current = clubs.open_membership(athlete)
    if current is not None and current.club_id == club.pk:
        clubs.close_period(current, season_to=previous_season, actor=actor)
    elif not athlete.club_memberships.filter(club=club).exists():
        clubs.add_period(
            athlete,
            club,
            season_to=previous_season,
            source=ClubMembership.Source.IMPORT,
            confirmed=True,
            note="Не в составе сезона по таблице клуба",
            actor=actor,
        )
    person = athlete.person
    person.refresh_from_db()
    if person.club_id == club.pk:
        person.club = None
        person.save(update_fields=["club"])
    groups = list(Group.objects.filter(athletes=athlete))
    for group in groups:
        group.athletes.remove(athlete)
    counts["former_closed"] += 1
    counts["former_removed_from_groups"] += len(groups)
    result.rows.append(
        {"athlete": athlete.pk, "fio": str(person), "action": "бывший: период закрыт", "groups": len(groups)}
    )
