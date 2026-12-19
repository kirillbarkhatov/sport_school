"""BL-60 (C5): вид тренера под флагом организации — пока флаг выключен, тренер на сайт и в API не попадает;
включён — свои группы, занятия на сегодня с отметкой посещаемости, документы, старты. Данные синтетические."""

import datetime as dt
import json

import pytest
from django.urls import reverse
from django.utils import timezone

from organizations.context import organization_context
from organizations.models import AuditLog, Membership
from school.models import Class, ClassEnrollment, Coach, Competition, CompetitionEntry, Group, Person

from .helpers import _client, _user

pytestmark = pytest.mark.django_db


def _enable(org, value=True):
    org.settings = {**(org.settings or {}), "manage_coach_enabled": value}
    org.save(update_fields=["settings"])


@pytest.fixture
def coach_world(world):
    org = world.orgs["KS"]
    user = _user("coach@example.test", org, "coach")
    with organization_context(org):
        person = Person.objects.create(surname="Тренерова", name="Синтетик")
        Membership.objects.filter(user=user, organization=org).update(person=person)
        coach = Coach.objects.create(person=person)
        mine = Group.objects.create(name="Моя группа")
        mine.coaches.add(coach)
        mine.athletes.add(world.data["KS"].athlete)
        other = Group.objects.create(name="Чужая группа")
        other.athletes.add(world.data["KS"].former)
        now = timezone.localtime()
        lesson = Class.objects.create(
            group=mine, date=now.replace(hour=12, minute=0), duration=90, type="regular", location="snezny"
        )
        foreign_lesson = Class.objects.create(
            group=other, date=now.replace(hour=12, minute=0), duration=90, type="regular", location="snezny"
        )
        competition = Competition.objects.create(
            name="Синтетический старт", date=timezone.localdate() + dt.timedelta(days=7)
        )
        CompetitionEntry.objects.create(athlete=world.data["KS"].athlete, competition=competition)
    return world, user, lesson, foreign_lesson


def test_coach_blocked_while_flag_off(coach_world, settings):
    world, user, lesson, _ = coach_world
    settings.SITE_STAFF_ONLY = True
    client = _client(user)
    assert client.get(reverse("manage_api:me")).status_code == 403
    assert client.get(reverse("manage_api:coach")).status_code == 403
    assert client.get("/manage/").status_code == 403  # страница «для сотрудников»
    # менеджеру вид тренера тоже закрыт, пока флаг выключен
    manager = _client(_user("m@example.test", world.orgs["KS"], "manager"))
    assert manager.get(reverse("manage_api:coach")).status_code == 403
    assert manager.get(reverse("manage_api:me")).json()["features"]["coach_view"] is False


def test_coach_view_when_enabled(coach_world):
    world, user, lesson, foreign_lesson = coach_world
    _enable(world.orgs["KS"])
    client = _client(user)
    me = client.get(reverse("manage_api:me")).json()
    assert me["features"]["coach_view"] is True and me["features"]["coach_only"] is True
    data = client.get(reverse("manage_api:coach")).json()
    assert [g["name"] for g in data["groups"]] == ["Моя группа"]
    assert [c["id"] for c in data["today"]] == [lesson.pk]
    assert data["today"][0]["attendees"][0]["status"] == "unknown"
    assert data["starts"][0]["name"] == "Синтетический старт"
    # данные менеджера тренеру закрыты
    assert client.get(reverse("manage_api:roster")).status_code == 403
    assert client.get(reverse("manage_api:access")).status_code == 403


def test_attendance_mark(coach_world):
    world, user, lesson, foreign_lesson = coach_world
    _enable(world.orgs["KS"])
    client = _client(user)
    athlete = world.data["KS"].athlete
    url = reverse("manage_api:coach-attendance", args=[lesson.pk])
    response = client.post(
        url, json.dumps({"athlete_id": athlete.pk, "status": "confirmed"}), content_type="application/json"
    )
    assert response.json() == {"athlete_id": athlete.pk, "status": "confirmed"}
    with organization_context(world.orgs["KS"]):
        enrollment = ClassEnrollment.objects.get(class_instance=lesson, athlete=athlete)
        assert enrollment.confirmed and enrollment.assistant_status == "confirmed"
        assert AuditLog.objects.filter(action="coach_attendance", target_id=str(lesson.pk)).exists()
    assert client.get(reverse("manage_api:coach")).json()["today"][0]["attendees"][0]["status"] == "confirmed"
    # занятие чужой группы и спортсмен не из группы — 404
    foreign = reverse("manage_api:coach-attendance", args=[foreign_lesson.pk])
    body = json.dumps({"athlete_id": world.data["KS"].former.pk, "status": "declined"})
    assert client.post(foreign, body, content_type="application/json").status_code == 404
    body = json.dumps({"athlete_id": world.data["KS"].former.pk, "status": "declined"})
    assert client.post(url, body, content_type="application/json").status_code == 404
