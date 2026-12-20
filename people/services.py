"""Единый вход поиска и создания человека клуба (BL-70, ADR-0004).

Порядок ключей:

1. `telegram_id` — точное совпадение внутри организации; один человек → тот же человек.
2. Нормализованные ФИО (ё = е, регистр, пробелы) + дата рождения; одно совпадение → тот же человек.
3. Телефон, ФИО без даты, год рождения — только подсказка: `PendingDecision` с кандидатами, решает сотрудник.
4. Ничего не найдено → создать; источник и автор — в `AuditLog` (`person_created`).

Люди, скрытые после слияния (`PersonMergeRedirect`), не участвуют. «Внешние» (`is_external`) — только кандидаты.
`Person.objects.create` / `Person(...)` вне этого модуля запрещены тестом `people/tests/test_no_direct_create.py`.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

from django.db import transaction

from people.normalize import name_key, normalize_name, normalize_phone

EXACT = "exact"
CANDIDATES = "candidates"
NONE = "none"

ATHLETE = "athlete"
COACH = "coach"
POTENTIAL_CLIENT = "potential_client"

# Поля, которые сервис дописывает найденному человеку, если у него пусто (заполненные не перезаписываются).
FILLABLE = ("middlename", "date_of_birth", "gender", "phone", "email", "telegram_id", "telegram")

SCORES = {
    "telegram_id": 100,
    "name_birth": 90,
    "phone": 50,
    "name_year": 45,
    "name": 30,
}


@dataclass
class Candidate:
    person: object
    reasons: list[str]
    score: int

    def as_dict(self) -> dict:
        p = self.person
        return {
            "person_id": p.pk,
            "surname": p.surname,
            "name": p.name,
            "middlename": p.middlename or "",
            "date_of_birth": p.date_of_birth.isoformat() if p.date_of_birth else None,
            "is_athlete": hasattr(p, "athlete"),
            "reasons": self.reasons,
            "score": self.score,
        }


@dataclass
class Match:
    kind: str  # exact | candidates | none
    person: object | None = None
    reason: str = ""
    candidates: list[Candidate] = field(default_factory=list)


@dataclass
class PendingDecision:
    """Нашлись похожие люди — решает сотрудник (или явный `force_new` с причиной)."""

    candidates: list[Candidate]


class PeopleError(ValueError):
    pass


def _people(organization):
    from members.models import PersonMergeRedirect
    from school.models import Person

    qs = Person.all_objects.filter(organization=organization) if organization is not None else Person.objects.all()
    redirected = PersonMergeRedirect.all_objects.filter(is_active=True).values_list("source_person_id", flat=True)
    return qs.exclude(id__in=redirected)


def _as_date(value) -> dt.date | None:
    if value in (None, ""):
        return None
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    return dt.date.fromisoformat(str(value))


def _add(found: dict, person, reason: str) -> None:
    item = found.setdefault(person.pk, Candidate(person, [], 0))
    if reason not in item.reasons:
        item.reasons.append(reason)
        item.score = max(item.score, SCORES[reason]) + (5 if item.score else 0)


def find_person(
    organization=None,
    *,
    telegram_id: int | None = None,
    phone: str | None = None,
    surname: str = "",
    name: str = "",
    middlename: str | None = None,
    born=None,
) -> Match:
    """Поиск человека по порядку ключей. Ничего не пишет."""
    people = _people(organization)
    born = _as_date(born)

    if telegram_id:
        same = list(people.filter(telegram_id=int(telegram_id))[:3])
        if len(same) == 1 and not same[0].is_external:
            return Match(EXACT, same[0], "telegram_id")
        if same:
            return Match(CANDIDATES, candidates=[Candidate(p, ["telegram_id"], SCORES["telegram_id"]) for p in same])

    key = name_key(surname, name)
    found: dict[int, Candidate] = {}
    if key and born:
        exact = [p for p in people.filter(date_of_birth=born) if name_key(p.surname, p.name) == key]
        if middlename:
            middle = normalize_name(middlename)
            exact = [p for p in exact if not p.middlename or normalize_name(p.middlename) == middle]
        if len(exact) == 1 and not exact[0].is_external:
            return Match(EXACT, exact[0], "name_birth")
        for person in exact:
            _add(found, person, "name_birth")

    if key:
        surname_norm = normalize_name(surname)
        rough = people.filter(surname__iregex=_yo_pattern(surname_norm)) if surname_norm else people.none()
        for person in rough:
            if name_key(person.surname, person.name) != key or person.pk in found:
                continue
            if born and person.date_of_birth and person.date_of_birth.year == born.year:
                _add(found, person, "name_year")
            elif not (born and person.date_of_birth):
                _add(found, person, "name")

    digits = normalize_phone(phone or "")
    if len(digits) == 11:
        for person in people.exclude(phone__isnull=True).exclude(phone="").filter(phone__contains=digits[-10:]):
            if normalize_phone(person.phone) == digits:
                _add(found, person, "phone")

    if found:
        ranked = sorted(found.values(), key=lambda c: (-c.score, c.person.pk))
        return Match(CANDIDATES, candidates=ranked)
    return Match(NONE)


def _yo_pattern(value: str) -> str:
    import re

    return "^" + "".join("[её]" if ch in "её" else re.escape(ch) for ch in value) + "$"


def _fill_empty(person, values: dict) -> list[str]:
    changed = []
    for attr in FILLABLE:
        value = values.get(attr)
        if value in (None, "") or getattr(person, attr) not in (None, ""):
            continue
        setattr(person, attr, value)
        changed.append(attr)
    if changed:
        person.save(update_fields=changed)
    return changed


def _audit(organization, actor, action: str, person, **payload) -> None:
    from access.services import audit

    audit(organization, actor, action, "person", person.pk, **payload)


@transaction.atomic
def create_person(organization=None, *, source: str, actor=None, reason: str = "", **values):
    """Единственное место, где создаётся `Person`. Источник и автор — в журнал (без персональных данных)."""
    from school.models import Person

    if values.get("is_external"):
        # BL-78: Person — предмет работы клуба; спортсмены других клубов — в слое федераций (ExternalAthlete)
        raise PeopleError("Внешних персон не создаём: спортсмен федерации хранится в ExternalAthlete")
    values.setdefault("gender", "")
    if "date_of_birth" in values:
        values["date_of_birth"] = _as_date(values["date_of_birth"])
    person = Person(**values)
    if organization is not None:
        person.organization = organization
    person.save()
    _audit(
        person.organization, actor, "person_created", person, source=source, **({"reason": reason} if reason else {})
    )
    return person


def save_new_person(person, *, source: str, actor=None):
    """Сохранить человека, собранного формой (`ModelForm.save(commit=False)`), через сервис: дубль по Telegram ID
    или ФИО + дате — ошибка `PeopleError` с найденным человеком."""
    match = find_person(
        person.organization if person.organization_id else None,
        telegram_id=person.telegram_id,
        surname=person.surname,
        name=person.name,
        middlename=person.middlename,
        born=person.date_of_birth,
    )
    if match.kind == EXACT:
        raise PeopleError(f"Такой человек уже есть: {match.person} (#{match.person.pk}).")
    with transaction.atomic():
        person.save()
        _audit(person.organization, actor, "person_created", person, source=source)
    return person


def find_or_create_person(
    organization=None,
    *,
    surname: str,
    name: str,
    middlename: str | None = None,
    born=None,
    gender: str = "",
    telegram_id: int | None = None,
    phone: str | None = None,
    email: str | None = None,
    telegram: str | None = None,
    role: str | None = None,
    source: str,
    actor=None,
    force_new: bool = False,
    force_reason: str = "",
    **extra,
):
    """Точное совпадение → тот же человек (пустые поля дописываются); похожие → `PendingDecision`;
    ничего или явный `force_new` → новый человек. Роль (`role`) — идемпотентно."""
    surname, name = (surname or "").strip(), (name or "").strip()
    middlename = (middlename or "").strip() or None
    if not surname or not name:
        raise PeopleError("Укажите фамилию и имя.")
    born = _as_date(born)
    values = {
        "middlename": middlename,
        "date_of_birth": born,
        "gender": gender or "",
        "telegram_id": telegram_id or None,
        "phone": phone or None,
        "email": email or None,
        "telegram": telegram or None,
    }
    match = find_person(
        organization,
        telegram_id=telegram_id,
        phone=phone,
        surname=surname,
        name=name,
        middlename=middlename,
        born=born,
    )
    if match.kind == EXACT:
        with transaction.atomic():
            _fill_empty(match.person, values)
            if role:
                ensure_role(match.person, role)
        return match.person
    if match.kind == CANDIDATES and not force_new:
        return PendingDecision(match.candidates)
    with transaction.atomic():
        person = create_person(
            organization,
            source=source,
            actor=actor,
            reason=(force_reason or "force_new") if match.kind == CANDIDATES else "",
            surname=surname,
            name=name,
            **values,
            **extra,
        )
        if role:
            ensure_role(person, role)
    return person


def ensure_role(person, role: str, *, club_member: bool = False, period_source: str = "", actor=None, **defaults):
    """`Athlete` / `Coach` / `PotentialClient` для человека — идемпотентно.

    BL-75: `club_member=True` — спортсмен клуба: если открытого периода нет, открывается период в клубе
    организации с сегодняшнего дня (источник — `period_source`, по умолчанию «менеджер»)."""
    from school.models import Athlete, Coach, PotentialClient

    model = {ATHLETE: Athlete, COACH: Coach, POTENTIAL_CLIENT: PotentialClient}.get(role)
    if model is None:
        raise PeopleError(f"Неизвестная роль: {role}")
    if role == ATHLETE:
        defaults.setdefault("first_season", "unknown")
    obj, _created = model.objects.get_or_create(person=person, defaults=defaults)
    if role == ATHLETE and club_member:
        open_club_period(obj, source=period_source, actor=actor)
    return obj


def open_club_period(athlete, *, source: str = "", actor=None):
    """Период в клубе организации спортсмена, если открытого нет (BL-75). Клуба у организации нет — «без клуба»."""
    from django.utils import timezone

    from school import clubs
    from school.models import ClubMembership

    current = clubs.open_membership(athlete)
    if current is not None:
        return current
    organization = athlete.organization
    org_clubs = clubs.organization_clubs(organization) if organization is not None else []
    return clubs.open_period(
        athlete,
        org_clubs[0] if org_clubs else None,
        date_from=timezone.localdate(),
        source=source or ClubMembership.Source.MANAGER,
        actor=actor,
    )
