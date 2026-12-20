"""BL-73: одна модель видимости семьи для сайта, бота и Кабинета; GET-страницы не пишут связи; профиль в семье —
вместе с членом семьи. Данные синтетические."""

import datetime
import importlib

import pytest
from django.apps import apps as django_apps
from django.db import connection
from django.urls import reverse

from bot.models import TelegramChat, TelegramParticipant
from cabinet.access import athletes_for
from people.services import create_person, ensure_role
from school.models import Athlete, Family, FamilyAthleteProfile, FamilyMember
from school.visibility import visible_athletes, visible_family_ids
from users.models import User, UserAthleteLink
from users.utils import get_available_athlete_queryset_for_user

pytestmark = pytest.mark.django_db


@pytest.fixture
def fam(django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        mother = create_person(source="t", surname="Видова", name="Анна", gender="female")
        father = create_person(source="t", surname="Видов", name="Олег", gender="male")
        child = create_person(
            source="t", surname="Видов", name="Лёва", gender="male", date_of_birth=datetime.date(2014, 1, 1)
        )
        athlete = ensure_role(child, "athlete")
        family = Family.objects.create(family_name="Видовы")
        FamilyMember.objects.create(family=family, person=mother, relation="mother")
        FamilyMember.objects.create(family=family, person=father, relation="father")
        FamilyMember.objects.create(family=family, person=child, relation="son")
    return mother, father, child, athlete, family


def _user(person, email):
    return User.objects.create(email=email, is_approved=True, person=person)


def test_profile_created_with_child_member(fam):
    *_, athlete, family = fam
    assert FamilyAthleteProfile.objects.filter(family=family, athlete=athlete).count() == 1


def test_both_representatives_see_child_the_same_everywhere(fam):
    mother, father, _child, athlete, family = fam
    for person, email in ((mother, "m@example.test"), (father, "f@example.test")):
        user = _user(person, email)
        assert list(visible_athletes(person)) == [athlete]
        assert list(athletes_for(person)) == [athlete]
        assert list(get_available_athlete_queryset_for_user(user)) == [athlete]
        assert user.get_accessible_family_ids() == [family.pk]


def test_minor_child_does_not_see_family(fam):
    _m, _f, child, _athlete, _family = fam
    user = _user(child, "c@example.test")
    assert not visible_athletes(child).exists()
    assert user.get_accessible_family_ids() == []
    assert not get_available_athlete_queryset_for_user(user).exists()


def test_adult_athlete_sees_self_not_adult_relatives(fam, django_capture_on_commit_callbacks):
    mother, _father, _child, athlete, family = fam
    with django_capture_on_commit_callbacks(execute=True):
        mother.date_of_birth = datetime.date(1985, 1, 1)
        mother.save()
        mother_athlete = ensure_role(mother, "athlete")
    father = family.members.get(relation="father").person
    assert set(visible_athletes(mother)) == {athlete, mother_athlete}
    assert set(visible_athletes(father)) == {athlete}  # второй взрослый — не «ребёнок семьи»
    assert family.pk in visible_family_ids(mother)


def _snapshot():
    tables = ("users_userathletelink", "bot_telegramparticipant", "school_familyathleteprofile", "school_person")
    with connection.cursor() as cursor:
        result = {}
        for table in tables:
            cursor.execute(f"SELECT md5(coalesce(string_agg(t::text, ',' ORDER BY t::text), '')) FROM {table} t")  # noqa: S608
            result[table] = cursor.fetchone()[0]
    return result


def test_get_pages_do_not_write(fam, client):
    mother, _father, child, athlete, family = fam
    FamilyAthleteProfile.objects.filter(family=family).delete()  # старые данные без профиля
    chat = TelegramChat.objects.create(chat_id=-100700, title="Синтетический чат")
    TelegramParticipant.objects.create(chat=chat, user_id=700000701, username="vid_nick")
    mother.telegram_id = 700000701
    mother.save(update_fields=["telegram_id"])
    admin = User.objects.create(email="bl73-admin@example.test", is_superuser=True, is_staff=True, is_approved=True)
    parent = _user(mother, "bl73-parent@example.test")
    before = _snapshot()
    client.force_login(admin)
    for url in (
        reverse("members:family_detail", kwargs={"pk": family.pk}),
        reverse("members:telegram_interlocutors"),
    ):
        assert client.get(url).status_code == 200
    client.force_login(parent)
    client.get(reverse("members:family_detail", kwargs={"pk": family.pk}))
    get_available_athlete_queryset_for_user(parent)
    assert _snapshot() == before
    assert not UserAthleteLink.objects.exists()
    assert TelegramParticipant.objects.get(user_id=700000701).linked_person_id is None


def test_backfill_migration_adds_missing_profiles_and_members(fam):
    _m, _f, child, athlete, family = fam
    FamilyAthleteProfile.objects.filter(family=family).delete()
    orphan_family = Family.objects.create(family_name="Безчленов")
    lone = ensure_role(create_person(source="t", surname="Одинок", name="Ия", gender="female"), "athlete")
    FamilyAthleteProfile.objects.create(family=orphan_family, athlete=lone)
    migration = importlib.import_module("school.migrations.0061_family_profiles_backfill")
    migration.forwards(django_apps, None)
    migration.forwards(django_apps, None)  # повтор ничего не дублирует
    assert FamilyAthleteProfile.objects.filter(family=family, athlete=athlete).count() == 1
    assert FamilyMember.objects.get(family=orphan_family, person=lone.person).relation == "daughter"
    assert Athlete.objects.filter(pk=lone.pk).exists()
