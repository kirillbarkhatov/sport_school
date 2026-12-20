"""BL-70: пути создания человека идут через сервис people — дубль по Telegram ID или ФИО + дате не создаётся,
создание пишет `person_created`. Данные синтетические."""

import datetime
import json

import pytest
from django.urls import reverse

from access.representatives import create_representative
from organizations.context import organization_context
from organizations.models import AuditLog
from school.models import Athlete, Club, CompetitionApplicationLink, Family, Person
from tests.factories import CompetitionFactory

pytestmark = pytest.mark.django_db
BORN = datetime.date(2011, 1, 2)


def _count(org, **kw):
    with organization_context(org):
        return Person.objects.filter(**kw).count()


# --- /manage/: создать спортсмена ---------------------------------------------------------------------------------


@pytest.fixture
def manager(world):
    from manage_api.tests.helpers import _client, _user

    return _client(_user("people-m@example.test", world.orgs["KS"], "manager"))


def _create(manager, **data):
    payload = {"surname": "Дублев", "name": "Савва", "gender": "male", "date_of_birth": BORN.isoformat(), **data}
    return manager.post(reverse("manage_api:athlete-create"), json.dumps(payload), content_type="application/json")


def test_manage_create_writes_person_created(world, manager):
    response = _create(manager)
    assert response.status_code == 201
    with organization_context(world.orgs["KS"]):
        person_id = Athlete.objects.get(pk=response.json()["id"]).person_id
        assert AuditLog.objects.get(action="person_created", target_id=str(person_id)).payload == {
            "source": "manage_create_athlete"
        }


def test_manage_create_exact_duplicate_is_refused(world, manager):
    assert _create(manager).status_code == 201
    response = _create(manager, surname="ДУБЛЁВ")
    assert response.status_code == 400 and "уже есть" in response.json()["detail"]
    assert _count(world.orgs["KS"], surname__iexact="дублев") == 1


def test_manage_create_similar_needs_force_new(world, manager):
    assert _create(manager).status_code == 201
    response = _create(manager, date_of_birth="2011-06-01")  # тот же год, другая дата — только подсказка
    assert response.status_code == 409
    assert response.json()["candidates"][0]["reasons"] == ["name_year"]
    assert _count(world.orgs["KS"], surname="Дублев") == 1
    forced = _create(manager, date_of_birth="2011-06-01", force_new=True)
    assert forced.status_code == 201 and _count(world.orgs["KS"], surname="Дублев") == 2
    with organization_context(world.orgs["KS"]):
        assert AuditLog.objects.filter(action="person_created", payload__reason="manager_confirmed_new").exists()


def test_manage_create_requires_birth_date(world, manager):
    response = _create(manager, date_of_birth=None)
    assert response.status_code == 400 and "дату рождения" in response.json()["detail"]


def test_manage_create_does_not_see_other_org(world, manager):
    with organization_context(world.orgs["OT"]):
        from people.services import create_person

        create_person(source="t", surname="Дублев", name="Савва", gender="male", date_of_birth=BORN)
    assert _create(manager).status_code == 201


# --- представитель: тот же Telegram ID — тот же человек -----------------------------------------------------------


def test_representative_with_known_telegram_id_is_same_person():
    from people.services import create_person

    known = create_person(source="t", surname="Знакомая", name="Ирина", gender="female", telegram_id=700000401)
    family = Family.objects.create(family_name="Новые")
    created = create_representative(family, surname="Другая", name="Фамилия", relation="mother", tg_id=700000401)
    assert created.person == known and not created.person_created


def test_representative_new_person_writes_audit():
    family = Family.objects.create(family_name="Новые")
    created = create_representative(family, surname="Свежая", name="Ольга", relation="mother")
    assert AuditLog.objects.get(action="person_created", target_id=str(created.person.pk)).payload["source"] == (
        "representative"
    )


# --- CRM: форма человека ------------------------------------------------------------------------------------------


def test_crm_person_form_refuses_exact_duplicate(client):
    from django.contrib.auth import get_user_model

    from people.services import create_person

    create_person(source="t", surname="Формов", name="Лев", gender="male", date_of_birth=BORN)
    admin = get_user_model().objects.create(
        email="crm@example.test", is_superuser=True, is_staff=True, is_approved=True
    )
    client.force_login(admin)
    data = {"surname": "Формов", "name": "Лев", "gender": "male", "date_of_birth": BORN.isoformat()}
    client.post(reverse("members:members_create"), data)
    assert Person.objects.filter(surname="Формов").count() == 1
    data["surname"] = "Формова"
    data["gender"] = "female"
    client.post(reverse("members:members_create"), data)
    assert Person.objects.filter(surname="Формова").count() == 1
    assert AuditLog.objects.filter(action="person_created", payload__source="crm_person_form").count() == 1


# --- заявка на соревнование (сотрудник) ---------------------------------------------------------------------------


def test_competition_form_reuses_exact_person(client):
    from django.contrib.auth import get_user_model

    from people.services import create_person

    existing = create_person(source="t", surname="Стартов", name="Ян", gender="male", date_of_birth=BORN)
    admin = get_user_model().objects.create(
        email="cmp@example.test", is_superuser=True, is_staff=True, is_approved=True
    )
    client.force_login(admin)
    competition = CompetitionFactory()
    link = CompetitionApplicationLink.objects.create(competition=competition, token="people-token")
    club = Club.objects.create(name="Клуб форм")
    url = reverse("school:competition_apply", kwargs={"pk": competition.pk, "token": link.token})
    payload = {
        "surname": "СТАРТОВ",
        "name": "Ян",
        "date_of_birth": BORN.isoformat(),
        "gender": "male",
        "club": club.pk,
        "rank": Athlete.RANK_CHOICES[0][0],
    }
    client.post(url, payload)
    assert Person.objects.filter(surname__iexact="стартов").count() == 1
    assert Athlete.objects.filter(person=existing).exists()
