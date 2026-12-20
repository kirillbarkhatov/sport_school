"""BL-75: любой путь, создающий спортсмена клуба, открывает период в клубе организации. Данные синтетические."""

import datetime as dt
from types import SimpleNamespace

import pytest
from django.urls import reverse

from organizations.models import Organization
from people import services as people
from school import clubs
from school.models import Athlete, Club, ClubMembership, Family, Person
from users.models import User

pytestmark = pytest.mark.django_db
BORN = dt.date(2013, 3, 3)


@pytest.fixture
def org_club():
    org = Organization.objects.get(slug="ksclub")
    found = clubs.organization_clubs(org)
    return found[0] if found else Club.objects.create(name="Клуб организации", organization=org)


@pytest.fixture
def admin_client(client):
    admin = User.objects.create(email="bl75@example.test", is_superuser=True, is_staff=True, is_approved=True)
    client.force_login(admin)
    return client


def _open(athlete):
    return clubs.open_membership(athlete)


def test_ensure_role_club_member_opens_period_once(org_club):
    person = people.create_person(source="t", surname="Периодов", name="Ян", gender="male", date_of_birth=BORN)
    athlete = people.ensure_role(person, people.ATHLETE, club_member=True)
    people.ensure_role(person, people.ATHLETE, club_member=True)
    assert _open(athlete).club == org_club and ClubMembership.objects.filter(athlete=athlete).count() == 1
    person.refresh_from_db()
    assert person.club == org_club


def test_crm_make_athlete_opens_period(org_club, admin_client):
    person = people.create_person(source="t", surname="Тоглов", name="Ян", gender="male", date_of_birth=BORN)
    admin_client.post(reverse("members:person_toggle_athlete", kwargs={"pk": person.pk}))
    assert _open(Athlete.objects.get(person=person)).club == org_club


def test_crm_make_athlete_without_birth_is_refused(org_club, admin_client):
    person = people.create_person(source="t", surname="Бездатный", name="Ян", gender="male")
    admin_client.post(reverse("members:person_toggle_athlete", kwargs={"pk": person.pk}))
    assert not Athlete.objects.filter(person=person).exists()


def test_crm_family_form_athlete_opens_period(org_club, admin_client):
    data = {
        "family_name": "Семейные",
        "status": Family.STATUS_ACTIVE,
        "members-TOTAL_FORMS": "1",
        "members-INITIAL_FORMS": "0",
        "members-0-surname": "Семейный",
        "members-0-name": "Ян",
        "members-0-date_of_birth": BORN.isoformat(),
        "members-0-gender": "male",
        "members-0-relation": "son",
        "members-0-is_athlete": "on",
    }
    admin_client.post(reverse("members:family_list"), data)
    person = Person.objects.get(surname="Семейный")
    assert _open(person.athlete).club == org_club


def test_ai_document_athlete_opens_period(org_club):
    from school.document_binding import create_athlete_from_analysis

    extracted = {"person": {"last_name": "Документов", "first_name": "Ян", "birth_date": BORN.isoformat()}}
    document = SimpleNamespace(ai_analysis=SimpleNamespace(extracted=extracted))
    athlete = create_athlete_from_analysis(document=document, gender="male")
    assert _open(athlete).club == org_club


def test_organization_without_club_gets_no_club_period():
    Club.objects.filter(organization__slug="ksclub").update(organization=None)
    person = people.create_person(source="t", surname="Безклубов", name="Ян", gender="male", date_of_birth=BORN)
    athlete = people.ensure_role(person, people.ATHLETE, club_member=True)
    period = _open(athlete)
    assert period is not None and period.club is None
