"""D27: доступ к человеку и связь учётной записи со спортсменом — только по Telegram ID или решению сотрудника.

Введённые пользователем ФИО, дата рождения и пол — только подсказка в заявке менеджеру. Данные синтетические."""

import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from asgiref.sync import async_to_sync
from django.urls import reverse

from access import services
from access.services import AccessError
from organizations.models import Membership, Organization
from school.models import Athlete, Club, CompetitionApplicationLink, Family, FamilyAthleteProfile, FamilyMember, Person
from tests.factories import CompetitionFactory
from users.models import User, UserAthleteLink, UserPersonLink, UserPersonLinkStatus
from users.utils import get_available_athlete_queryset_for_user

pytestmark = pytest.mark.django_db

BORN = datetime.date(2014, 3, 5)


def _family():
    parent = Person.objects.create(surname="Синтетова", name="Мария", gender="female", telegram_id=700000101)
    child = Person.objects.create(surname="Синтетов", name="Пётр", gender="male", date_of_birth=BORN)
    athlete = Athlete.objects.create(person=child)
    family = Family.objects.create(family_name="Синтетовы", contact_person=parent)
    FamilyMember.objects.create(family=family, person=parent, relation="mother")
    FamilyMember.objects.create(family=family, person=child, relation="son")
    FamilyAthleteProfile.objects.create(family=family, athlete=athlete)
    return SimpleNamespace(parent=parent, child=child, athlete=athlete, family=family)


def _bot_user(tg_id=700000999):
    return User.objects.create(email=f"{tg_id}@autogen.local", tg_id=tg_id, tg_first_name="Гость")


def _update(tg_id):
    message = SimpleNamespace(text="", reply_text=AsyncMock())
    return SimpleNamespace(effective_user=SimpleNamespace(id=tg_id), effective_message=message, callback_query=None)


def _finalize(kind, user, data):
    from tg_bot.handlers import onboarding

    handler = {
        "parent": onboarding._finalize_parent_onboarding,
        "athlete": onboarding._finalize_athlete_onboarding,
    }[kind]
    update = _update(user.tg_id)
    async_to_sync(handler)(update, SimpleNamespace(user_data={}, args=[]), {"data": data})
    return update


def _parent_payload(**overrides):
    data = {
        "user_surname": "Другая",
        "user_name": "Анна",
        "user_gender": "female",
        "parent_athlete_surname": "Синтетов",
        "parent_athlete_name": "Пётр",
        "parent_athlete_middlename": "",
        "parent_athlete_gender": "male",
        "parent_athlete_birth_date": BORN,
    }
    data.update(overrides)
    return data


def _assert_no_access(user):
    user.refresh_from_db()
    assert user.person_id is None
    link = UserPersonLink.objects.filter(user=user).first()
    assert link is None or link.status != UserPersonLinkStatus.APPROVED
    assert not UserAthleteLink.objects.filter(user=user).exists()


# --- онбординг в чатах: анкета → заявка менеджеру ----------------------------------------------------------------


def test_parent_onboarding_by_child_data_creates_request_not_access():
    f = _family()
    user = _bot_user()
    people_before = Person.objects.count()

    update = _finalize("parent", user, _parent_payload())

    _assert_no_access(user)
    link = UserPersonLink.objects.get(user=user)
    assert link.status == UserPersonLinkStatus.PENDING
    assert link.suggested_person_id is None  # введённое ФИО представителя не совпало — кандидата нет
    assert "group_onboarding" in link.matched_reasons
    assert "Синтетов" in link.user_comment
    assert Person.objects.count() == people_before
    f.parent.refresh_from_db()
    assert f.parent.telegram_id == 700000101
    update.effective_message.reply_text.assert_awaited()


def test_parent_onboarding_with_matching_name_only_suggests_candidate():
    f = _family()
    user = _bot_user()

    _finalize("parent", user, _parent_payload(user_surname="Синтетова", user_name="Мария"))

    _assert_no_access(user)
    link = UserPersonLink.objects.get(user=user)
    assert link.status == UserPersonLinkStatus.PENDING
    assert link.suggested_person_id == f.parent.pk


def test_parent_onboarding_unknown_child_creates_nobody():
    _family()
    user = _bot_user()
    people_before, families_before = Person.objects.count(), Family.objects.count()

    _finalize("parent", user, _parent_payload(parent_athlete_name="Неизвестный"))

    _assert_no_access(user)
    assert (Person.objects.count(), Family.objects.count()) == (people_before, families_before)
    assert UserPersonLink.objects.get(user=user).status == UserPersonLinkStatus.PENDING


def test_athlete_onboarding_by_name_creates_request_not_access():
    f = _family()
    user = _bot_user()
    people_before = Person.objects.count()
    data = {"user_surname": "Синтетов", "user_name": "Пётр", "user_gender": "male", "athlete_birth_date": BORN}

    _finalize("athlete", user, data)

    _assert_no_access(user)
    link = UserPersonLink.objects.get(user=user)
    assert link.status == UserPersonLinkStatus.PENDING
    assert link.suggested_person_id == f.child.pk
    assert Person.objects.count() == people_before
    f.child.refresh_from_db()
    assert f.child.telegram_id is None


def test_athlete_onboarding_unknown_person_creates_nobody():
    user = _bot_user()
    people_before = Person.objects.count()
    data = {"user_surname": "Новиков", "user_name": "Новик", "user_gender": "male"}

    _finalize("athlete", user, data)

    _assert_no_access(user)
    assert Person.objects.count() == people_before


def test_onboarding_keeps_existing_decision():
    f = _family()
    user = _bot_user(700000101)
    services.grant(user, f.parent, actor=None, reason="telegram_id_exact")

    _finalize("parent", user, _parent_payload())

    assert UserPersonLink.objects.get(user=user).status == UserPersonLinkStatus.APPROVED


# --- заявка на соревнование: новый спортсмен — только сотрудник ---------------------------------------------------


def _apply(client, user, competition):
    link = CompetitionApplicationLink.objects.create(competition=competition, token=f"d27-{user.pk}")
    client.force_login(user)
    club = Club.objects.create(name="Синтетический клуб")
    url = reverse("school:competition_apply", kwargs={"pk": competition.pk, "token": link.token})
    payload = {
        "surname": "Синтетов",
        "name": "Пётр",
        "date_of_birth": BORN.isoformat(),
        "gender": "male",
        "club": club.pk,
        "rank": Athlete.RANK_CHOICES[0][0],
    }
    return client.post(url, payload)


def test_competition_apply_does_not_link_user_to_existing_athlete(client):
    f = _family()
    user = User.objects.create(email="d27-user@example.test", is_approved=True)
    athletes_before = Athlete.objects.count()

    response = _apply(client, user, CompetitionFactory())

    assert response.status_code in (200, 302)
    assert not UserAthleteLink.objects.filter(user=user).exists()
    assert Athlete.objects.count() == athletes_before
    assert f.athlete not in get_available_athlete_queryset_for_user(user)


# --- видимость на сайте: связи не пишутся при просмотре ----------------------------------------------------------


def test_available_athletes_do_not_write_links():
    f = _family()
    user = User.objects.create(email="d27-parent@example.test", is_approved=True, person=f.parent)

    visible = list(get_available_athlete_queryset_for_user(user))

    assert f.athlete in visible
    assert not UserAthleteLink.objects.filter(user=user).exists()


def test_unapproved_user_sees_no_athletes_even_with_old_link():
    f = _family()
    user = User.objects.create(email="d27-guest@example.test", is_approved=False)
    UserAthleteLink.objects.create(user=user, athlete=f.athlete, source="self_created")

    assert not get_available_athlete_queryset_for_user(user).exists()


# --- старые команды бота ------------------------------------------------------------------------------------------


def test_legacy_register_and_confirm_commands_are_gone():
    from tg_bot.handlers import auth

    source = (Path(__file__).resolve().parents[2] / "tg_bot" / "bot.py").read_text(encoding="utf-8")
    assert 'CommandHandler("register"' not in source
    assert 'CommandHandler("confirm"' not in source
    assert not hasattr(auth, "register") and not hasattr(auth, "confirm")


# --- grant: человек уже связан с другой учётной записью -------------------------------------------


def test_grant_refuses_person_linked_to_another_user():
    f = _family()
    owner = _bot_user(700000101)
    services.grant(owner, f.parent, actor=None, reason="telegram_id_exact")
    other = _bot_user(700000555)

    with pytest.raises(AccessError):
        services.grant(other, f.parent, actor=None, reason="manual")

    _assert_no_access(other)


def test_grant_to_representative_still_works():
    f = _family()
    user = _bot_user(700000101)

    assert services.grant(user, f.parent, actor=None, reason="telegram_id_exact") is True
    user.refresh_from_db()
    assert user.person_id == f.parent.pk
    org = Organization.objects.get(slug="ksclub")
    assert not Membership.objects.filter(user=user, organization=org).exclude(person=f.parent).exists()
