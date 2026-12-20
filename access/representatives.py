"""Представители спортсменов (BL-66): одна точка создания и «Дать доступ» из карточки.

- `create_representative` — единственное место, где создаётся взрослый член семьи: проверка дублей (тот же
  Telegram ID в организации → тот же человек; то же ФИО в семье → тот же член семьи).
- `resolve_telegram` — что ввёл менеджер: ссылка `t.me/…`, `@ник` или ID. Автоматически (без подтверждения)
  годится только ID (решение владельца 4); ник — поиск среди известных пользователей и участников чатов,
  найденный ID показывается менеджеру на подтверждение.
- `give_access` — по подтверждённому ID: пользователь бота найден → `grant`; не найден (боту не писал, бот не
  может написать первым) → ID сохраняется у человека и создаётся приглашение; при «Старт» с этим ID доступ
  выдаётся автоматически (`users.services.linking.ensure_user_for_start` → `grant`).
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass, field

from django.db import transaction

from members.models import PersonMergeRedirect
from organizations.auth import user_by_telegram
from school.models import Family, FamilyAthleteProfile, FamilyMember, Person
from users.telegram_identity import normalize_username, parse_telegram_reference

from .services import REPRESENTATIVE_RELATIONS, AccessError, audit, create_invitation, grant

RELATION_GENDER = {"mother": "female", "grandmother": "female", "father": "male", "grandfather": "male"}


def _norm(value: str | None) -> str:
    return unicodedata.normalize("NFC", (value or "").strip()).casefold().replace("ё", "е")


def _active_people():
    redirected = PersonMergeRedirect.objects.filter(is_active=True).values_list("source_person_id", flat=True)
    return Person.objects.exclude(id__in=redirected)


@dataclass
class Created:
    person: Person
    member: FamilyMember
    person_created: bool
    member_created: bool


@transaction.atomic
def create_representative(
    family: Family,
    *,
    surname: str,
    name: str,
    relation: str,
    tg_id: int | None = None,
    middlename: str = "",
    gender: str = "",
    actor=None,
) -> Created:
    """Взрослый член семьи с проверкой дублей. Telegram ID другого человека — ошибка, а не второй человек."""
    surname, name, middlename = (surname or "").strip(), (name or "").strip(), (middlename or "").strip()
    if relation not in REPRESENTATIVE_RELATIONS:
        raise AccessError("Выберите, кем представитель приходится спортсмену.")
    person = None
    if tg_id:
        same_id = list(_active_people().filter(telegram_id=tg_id)[:2])
        if len(same_id) > 1:
            raise AccessError("Этот Telegram ID записан у нескольких людей — сначала объедините карточки.")
        person = same_id[0] if same_id else None
    if person is None:
        if not surname or not name:
            raise AccessError("Укажите фамилию и имя представителя.")
        key = (_norm(surname), _norm(name))
        for member in FamilyMember.objects.filter(family=family).exclude(person=None).select_related("person"):
            if (_norm(member.person.surname), _norm(member.person.name)) == key:
                person = member.person
                break
    person_created = person is None
    if person_created:
        from people.services import create_person

        person = create_person(
            family.organization,
            source="representative",
            actor=actor,
            surname=surname,
            name=name,
            middlename=middlename,
            gender=gender or RELATION_GENDER.get(relation, ""),
            telegram_id=tg_id or None,
        )
    elif tg_id and not person.telegram_id:
        person.telegram_id = tg_id
        person.save(update_fields=["telegram_id"])
    elif tg_id and person.telegram_id != tg_id:
        raise AccessError("У этого человека записан другой Telegram ID.")
    member = FamilyMember.objects.filter(family=family, person=person).first()
    member_created = member is None
    if member_created:
        member = FamilyMember.objects.create(family=family, person=person, relation=relation)
    if person_created or member_created:
        audit(
            family.organization,
            actor,
            "access_representative_created",
            "person",
            person.pk,
            family=family.pk,
            relation=member.relation,
            person_created=person_created,
        )
    return Created(person, member, person_created, member_created)


# --- Что ввёл менеджер ------------------------------------------------------------------------------------------


@dataclass
class TelegramCandidate:
    tg_id: int
    name: str
    username: str
    source: str  # user — писал боту; chat — участник чата клуба
    has_account: bool


@dataclass
class Resolved:
    kind: str  # id | username | invalid
    tg_id: int | None = None
    candidates: list[TelegramCandidate] = field(default_factory=list)


def _user_candidate(user) -> TelegramCandidate:
    name = user.get_full_name() or " ".join(x for x in (user.tg_first_name, user.tg_last_name) if x)
    return TelegramCandidate(int(user.tg_id), name.strip(), user.tg_username or "", "user", True)


def resolve_telegram(value: str) -> Resolved:
    """Разбор ввода. ID — сразу; ник — до 5 кандидатов среди пользователей бота и участников чатов."""
    from django.contrib.auth import get_user_model

    from bot.models import TelegramParticipant

    username, _phone, tg_id = parse_telegram_reference(value)
    raw = (value or "").strip()
    if tg_id and (raw.isdigit() or "tg://" in raw or "user?id=" in raw):
        user = user_by_telegram(tg_id)
        candidates = [_user_candidate(user)] if user is not None and user.tg_id else []
        return Resolved("id", tg_id, candidates)
    username = normalize_username(username)
    if not username:
        return Resolved("invalid")
    found: dict[int, TelegramCandidate] = {}
    for user in get_user_model().objects.filter(tg_username__iexact=username).exclude(tg_id=None)[:5]:
        found[int(user.tg_id)] = _user_candidate(user)
    for participant in TelegramParticipant.objects.filter(username__iexact=username, is_bot=False)[:5]:
        if participant.user_id not in found:
            name = " ".join(x for x in (participant.first_name, participant.last_name) if x)
            found[participant.user_id] = TelegramCandidate(
                participant.user_id,
                name,
                participant.username,
                "chat",
                user_by_telegram(participant.user_id) is not None,
            )
    return Resolved("username", None, list(found.values())[:5])


# --- «Дать доступ» из карточки ------------------------------------------------------------------------------


def athlete_family(athlete, *, create: bool = False, actor=None) -> Family | None:
    profile = FamilyAthleteProfile.objects.filter(athlete=athlete).select_related("family").order_by("pk").first()
    if profile is not None:
        return profile.family
    if not create:
        return None
    family = Family.objects.create(family_name=athlete.person.surname or "")
    FamilyAthleteProfile.objects.create(family=family, athlete=athlete)
    audit(family.organization, actor, "access_family_created", "athlete", athlete.pk, family=family.pk)
    return family


@dataclass
class GiveResult:
    status: str  # granted | already | invited
    person: Person
    invitation_token: str = ""


@transaction.atomic
def give_access(
    athlete,
    *,
    tg_id: int,
    actor,
    person_id: int | None = None,
    new: dict | None = None,
) -> GiveResult:
    """Доступ представителю спортсмена по подтверждённому менеджером Telegram ID."""
    if not tg_id or int(tg_id) <= 0:
        raise AccessError("Нужен Telegram ID.")
    tg_id = int(tg_id)
    family = athlete_family(athlete, create=person_id is None, actor=actor)
    if person_id is not None:
        member = (
            FamilyMember.objects.filter(
                family__athlete_profiles__athlete=athlete, person_id=person_id, relation__in=REPRESENTATIVE_RELATIONS
            )
            .select_related("person")
            .first()
        )
        if member is None:
            raise AccessError("Это не представитель спортсмена.")
        person = member.person
        other = _active_people().filter(telegram_id=tg_id).exclude(pk=person.pk).first()
        if other is not None:
            raise AccessError("Этот Telegram ID уже записан у другого человека — проверьте, не дубль ли это.")
        if person.telegram_id and person.telegram_id != tg_id:
            raise AccessError("У этого человека записан другой Telegram ID.")
        if not person.telegram_id:
            person.telegram_id = tg_id
            person.save(update_fields=["telegram_id"])
            audit(athlete.organization, actor, "access_telegram_id_set", "person", person.pk, athlete=athlete.pk)
    else:
        new = new or {}
        person = create_representative(
            family,
            surname=new.get("surname", ""),
            name=new.get("name", ""),
            middlename=new.get("middlename", ""),
            relation=new.get("relation", ""),
            tg_id=tg_id,
            actor=actor,
        ).person
    user = user_by_telegram(tg_id)
    if user is not None:
        from organizations.auth import person_for

        current = person_for(user, athlete.organization)
        if current is not None and current.pk != person.pk:
            raise AccessError("Этот пользователь уже связан с другим человеком клуба — проверьте, не дубль ли это.")
        changed = grant(user, person, actor=actor, reason="card")
        return GiveResult("granted" if changed else "already", person)
    _invitation, token = create_invitation(person, family=family, actor=actor)
    return GiveResult("invited", person, token)
