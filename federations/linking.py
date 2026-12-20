"""Мост в клуб: спортсмен клуба ↔ спортсмен федерации (BL-77, концепция person-identity, раздел 8).

Автоматически связываются только при **точном совпадении** — все условия сразу:

1. нормализованные фамилия и имя равны; если отчество есть с обеих сторон — равно;
2. год рождения спортсмена клуба (дата есть) = год у спортсмена федерации;
3. пол совпадает или у спортсмена федерации не указан;
4. команда спортсмена федерации — название клуба или «Название в протоколах» (`Club.protocol_names`), либо команды нет;
5. кандидат по условиям 1–3 в источнике ровно один, он не связан с другим спортсменом организации, у спортсмена клуба
   нет связи с этим источником; в организации нет второго спортсмена с теми же ФИО и годом.

Не выполнено хоть одно — кандидат с оценкой и причинами для экрана «Кандидаты федерации». «Не он» и снятая менеджером
связь (`AthleteExternalLinkRejection`) автосвязью не восстанавливаются. В `Person` ничего не пишется.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field

from django.db import IntegrityError, transaction

from people.normalize import name_key, normalize_name, split_full_name

GENDERS = {"male": "M", "female": "F"}
YEAR_SPREAD = 1  # кандидаты — ровесники ±1 год и без года


@dataclass
class Candidate:
    external_athlete_id: int
    source: str
    full_name: str
    birth_year: int | None
    team: str
    region: str
    profile_url: str
    score: int
    reasons: list[str] = field(default_factory=list)
    exact: bool = False

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass
class AutolinkResult:
    checked: int = 0
    linked: list[tuple[int, int]] = field(default_factory=list)  # (athlete_id, external_athlete_id)
    dry_run: bool = False

    def as_dict(self) -> dict:
        return {"checked": self.checked, "linked": len(self.linked), "dry_run": self.dry_run}


# --- Команда клуба -----------------------------------------------------------------------------------------------


def team_aliases(organization) -> set[str]:
    """Названия команды клуба в протоколах: карточки клубов организации и их «Название в протоколах»."""
    from school.clubs import organization_clubs

    names: set[str] = set()
    for club in organization_clubs(organization):
        names.add(normalize_name(club.name))
        names.update(normalize_name(alias) for alias in club.protocol_names or [] if isinstance(alias, str))
    names.discard("")
    return names


def clean_protocol_names(values) -> list[str]:
    """Список псевдонимов из формы: строки без пустых и повторов (по нормализованному виду), порядок сохраняется."""
    seen: set[str] = set()
    result: list[str] = []
    for value in values or []:
        text = " ".join(str(value).split())[:300]
        key = normalize_name(text)
        if key and key not in seen:
            seen.add(key)
            result.append(text)
    return result


# --- Сравнение ---------------------------------------------------------------------------------------------------


def _surname_regex(surname: str) -> str:
    """Регулярное выражение для начала ФИО в источнике: е = ё, дефис = пробел, регистр не важен (iregex)."""
    words = normalize_name(surname).split()
    parts = ["".join("[её]" if ch == "е" else re.escape(ch) for ch in word) for word in words]
    return r"^\s*" + r"[-\s]+".join(parts) + r"(\s|$)"


def _person_year(person) -> int | None:
    return person.date_of_birth.year if person.date_of_birth else None


def _same_name(person, external) -> tuple[bool, bool | None]:
    """(фамилия и имя равны, отчество: True — равно, False — разное, None — нет с одной из сторон)."""
    surname, name, middlename = split_full_name(external.full_name)
    if name_key(person.surname, person.name) != name_key(surname, name):
        return False, None
    if person.middlename and middlename:
        return True, normalize_name(person.middlename) == normalize_name(middlename)
    return True, None


def _gender_ok(person, external) -> bool:
    return not external.gender or GENDERS.get(person.gender) in (None, external.gender)


def _core_match(person, external) -> bool:
    """Условия 1–3 правила точного совпадения."""
    same, middle = _same_name(person, external)
    year = _person_year(person)
    return (
        same
        and middle is not False
        and year is not None
        and external.birth_year == year
        and _gender_ok(person, external)
    )


def _team_ok(external, aliases: set[str]) -> bool:
    return not external.team or normalize_name(external.team) in aliases


def _name_pool(person):
    """Спортсмены федераций с той же фамилией, ровесники ±1 год или без года."""
    from federations.models import ExternalAthlete

    if not person.surname or not person.name:
        return ExternalAthlete.objects.none()
    qs = ExternalAthlete.objects.select_related("source").filter(full_name__iregex=_surname_regex(person.surname))
    year = _person_year(person)
    if year is not None:
        from django.db.models import Q

        qs = qs.filter(Q(birth_year__isnull=True) | Q(birth_year__range=(year - YEAR_SPREAD, year + YEAR_SPREAD)))
    return qs


def _linked_elsewhere(organization, athlete) -> set[int]:
    """Спортсмены федераций, уже связанные с другими спортсменами организации."""
    from school.models import AthleteExternalLink

    return set(
        AthleteExternalLink.all_objects.filter(organization=organization)
        .exclude(athlete=athlete)
        .values_list("external_athlete_id", flat=True)
    )


def _rejected(athlete) -> set[int]:
    from school.models import AthleteExternalLinkRejection

    return set(
        AthleteExternalLinkRejection.all_objects.filter(athlete=athlete).values_list("external_athlete_id", flat=True)
    )


def _linked_sources(athlete) -> tuple[set[int], set[int]]:
    """(связанные спортсмены федераций, их источники) у этого спортсмена клуба."""
    from school.models import AthleteExternalLink

    rows = AthleteExternalLink.all_objects.filter(athlete=athlete).values_list(
        "external_athlete_id", "external_athlete__source_id"
    )
    return {pk for pk, _ in rows}, {source for _, source in rows}


def _club_twins(organization, athlete) -> bool:
    """Есть ли в организации другой спортсмен с теми же фамилией, именем и годом рождения."""
    from people.services import _people
    from school.models import Athlete

    person = athlete.person
    year = _person_year(person)
    if year is None:
        return False
    key = name_key(person.surname, person.name)
    others = Athlete.all_objects.filter(
        organization=organization,
        person__in=_people(organization).filter(date_of_birth__year=year, is_external=False),
    ).exclude(pk=athlete.pk)
    return any(name_key(a.person.surname, a.person.name) == key for a in others.select_related("person"))


# --- Кандидаты и точное совпадение -------------------------------------------------------------------------------


def candidates(athlete, organization, *, aliases: set[str] | None = None) -> list[Candidate]:
    """Кандидаты для экрана: та же фамилия и имя, ровесники ±1 год. Связанные с этим спортсменом, связанные с
    другим спортсменом организации и отклонённые («Не он») не предлагаются. Первым — точное совпадение."""
    person = athlete.person
    aliases = team_aliases(organization) if aliases is None else aliases
    linked_ids, linked_sources = _linked_sources(athlete)
    skip = linked_ids | _linked_elsewhere(organization, athlete) | _rejected(athlete)
    year = _person_year(person)
    pool = [ext for ext in _name_pool(person) if ext.pk not in skip]
    pool = [ext for ext in pool if _same_name(person, ext)[0]]
    core_by_source: dict[int, int] = {}
    for ext in pool:
        if _core_match(person, ext):
            core_by_source[ext.source_id] = core_by_source.get(ext.source_id, 0) + 1
    twins = None
    result: list[Candidate] = []
    for ext in pool:
        if not _gender_ok(person, ext):
            continue
        score, reasons = 50, ["фамилия и имя"]
        middle = _same_name(person, ext)[1]
        if middle is True:
            score, reasons = score + 10, [*reasons, "отчество"]
        elif middle is False:
            score, reasons = score - 30, [*reasons, "другое отчество"]
        if year is None:
            reasons.append("у спортсмена клуба нет даты рождения")
        elif ext.birth_year == year:
            score, reasons = score + 30, [*reasons, "год рождения"]
        elif ext.birth_year is None:
            reasons.append("год в федерации не указан")
        else:
            score, reasons = score - 10, [*reasons, f"год {ext.birth_year}"]
        if ext.gender:
            score, reasons = score + 5, [*reasons, "пол"]
        if not ext.team:
            reasons.append("без команды")
        elif normalize_name(ext.team) in aliases:
            score, reasons = score + 15, [*reasons, "команда клуба"]
        else:
            reasons.append(f"другая команда: {ext.team}")
        exact = False
        if _core_match(person, ext) and _team_ok(ext, aliases):
            if core_by_source.get(ext.source_id, 0) > 1:
                reasons.append("в федерации несколько таких")
            elif ext.source_id in linked_sources:
                reasons.append("уже связан с этим источником")
            else:
                twins = _club_twins(organization, athlete) if twins is None else twins
                if twins:
                    reasons.append("в клубе есть тёзка-ровесник")
                else:
                    exact = True
        result.append(
            Candidate(
                external_athlete_id=ext.pk,
                source=ext.source.name,
                full_name=ext.full_name,
                birth_year=ext.birth_year,
                team=ext.team,
                region=ext.region,
                profile_url=ext.profile_url,
                score=max(score, 0),
                reasons=reasons,
                exact=exact,
            )
        )
    result.sort(key=lambda c: (not c.exact, -c.score, c.full_name, c.external_athlete_id))
    return result


def exact_candidates(athlete, organization, *, aliases: set[str] | None = None) -> list[int]:
    """Спортсмены федераций (по одному на источник), с которыми спортсмен клуба совпадает точно."""
    if athlete.person.date_of_birth is None or athlete.person.is_external:
        return []
    return [c.external_athlete_id for c in candidates(athlete, organization, aliases=aliases) if c.exact]


def exact_candidate(athlete, organization):
    """Единственное точное совпадение или None (несколько источников — первое по порядку)."""
    from federations.models import ExternalAthlete

    found = exact_candidates(athlete, organization)
    return ExternalAthlete.objects.filter(pk=found[0]).first() if found else None


# --- Запись ------------------------------------------------------------------------------------------------------


def _club_athletes(organization):
    from people.services import _people
    from school.models import Athlete

    people = _people(organization).filter(is_external=False, date_of_birth__isnull=False)
    return Athlete.all_objects.filter(organization=organization, person__in=people).select_related("person")


def autolink(organization, *, dry_run: bool = False, athlete_ids=None) -> AutolinkResult:
    """Связать спортсменов клуба с точными совпадениями. Повторный запуск ничего не меняет."""
    from access.services import audit
    from school.models import AthleteExternalLink

    result = AutolinkResult(dry_run=dry_run)
    aliases = team_aliases(organization)
    athletes = _club_athletes(organization)
    if athlete_ids is not None:
        athletes = athletes.filter(pk__in=list(athlete_ids))
    for athlete in athletes.order_by("pk"):
        result.checked += 1
        for external_id in exact_candidates(athlete, organization, aliases=aliases):
            if dry_run:
                result.linked.append((athlete.pk, external_id))
                continue
            try:
                with transaction.atomic():
                    AthleteExternalLink.all_objects.create(
                        organization=organization, athlete=athlete, external_athlete_id=external_id, created_by=None
                    )
            except IntegrityError:
                continue
            audit(organization, None, "external_link_auto", "athlete", athlete.pk, external=external_id, rule="exact")
            result.linked.append((athlete.pk, external_id))
    return result


def autolink_all(*, dry_run: bool = False) -> dict[int, AutolinkResult]:
    """Автосвязь по всем организациям, у которых есть карточка клуба (после сбора с сайтов федераций)."""
    from organizations.models import Organization
    from school.models import Club

    org_ids = Club.objects.filter(organization__isnull=False).values_list("organization_id", flat=True)
    return {org.pk: autolink(org, dry_run=dry_run) for org in Organization.objects.filter(pk__in=set(org_ids))}


@transaction.atomic
def link(athlete, external, *, organization, actor):
    """Связать вручную (менеджер): снимает прежний отказ «Не он» по этой паре."""
    from access.services import audit
    from school.models import AthleteExternalLink, AthleteExternalLinkRejection

    AthleteExternalLinkRejection.all_objects.filter(athlete=athlete, external_athlete=external).delete()
    obj, created = AthleteExternalLink.all_objects.get_or_create(
        organization=organization,
        athlete=athlete,
        external_athlete=external,
        defaults={"created_by": actor if getattr(actor, "pk", None) else None},
    )
    if created:
        audit(organization, actor, "manage_external_link", "athlete", athlete.pk, external=external.pk)
    return obj


@transaction.atomic
def reject(athlete, external, *, organization, actor) -> bool:
    """«Не он» или снять связь: связь удаляется, пара запоминается — автосвязь её не восстановит."""
    from access.services import audit
    from school.models import AthleteExternalLink, AthleteExternalLinkRejection

    unlinked, _ = AthleteExternalLink.all_objects.filter(athlete=athlete, external_athlete=external).delete()
    AthleteExternalLinkRejection.all_objects.get_or_create(
        organization=organization,
        athlete=athlete,
        external_athlete=external,
        defaults={"created_by": actor if getattr(actor, "pk", None) else None},
    )
    action = "manage_external_unlink" if unlinked else "manage_external_reject"
    audit(organization, actor, action, "athlete", athlete.pk, external=external.pk)
    return bool(unlinked)
