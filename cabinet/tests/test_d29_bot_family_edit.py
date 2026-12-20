"""D29: правка данных членов семьи в боте — через заявки BL-67 (`cabinet.data_changes`).

Свои телефон и e-mail — сразу, с журналом; ФИО и дата рождения ребёнка, своё ФИО — заявка менеджеру; остальное —
через менеджера. Сотрудник правит напрямую, как раньше. Данные синтетические."""

import datetime

import pytest
from asgiref.sync import async_to_sync

from cabinet.models import DataChangeRequest
from organizations.models import AuditLog
from school.models import Athlete, Family, FamilyAthleteProfile, FamilyMember, Person
from users.models import User

pytestmark = pytest.mark.django_db

BORN = datetime.date(2013, 6, 7)


@pytest.fixture
def fam():
    parent = Person.objects.create(surname="Пробная", name="Ольга", gender="female", phone="+79000000001")
    child = Person.objects.create(surname="Пробный", name="Глеб", gender="male", date_of_birth=BORN)
    athlete = Athlete.objects.create(person=child, rank="")
    family = Family.objects.create(family_name="Пробные", contact_person=parent)
    FamilyMember.objects.create(family=family, person=parent, relation="mother")
    FamilyMember.objects.create(family=family, person=child, relation="son")
    FamilyAthleteProfile.objects.create(family=family, athlete=athlete)
    user = User.objects.create(email="d29@example.test", tg_id=700000201, is_approved=True, person=parent)
    return parent, child, athlete, user


def _edit(user, person, field, value):
    from tg_bot.handlers.user import _apply_family_edit

    return async_to_sync(_apply_family_edit)(user, person.pk, field, value)


def test_child_name_change_becomes_request(fam):
    parent, child, athlete, user = fam

    ok, message = _edit(user, child, "surname", "Иной")

    child.refresh_from_db()
    assert child.surname == "Пробный"
    item = DataChangeRequest.objects.get(person=child)
    assert item.status == DataChangeRequest.Status.PENDING
    assert item.athlete_id == athlete.pk
    assert item.changes["surname"]["new"] == "Иной"
    assert ok and "провер" in message.lower()


def test_child_birth_date_change_becomes_request(fam):
    _parent, child, _athlete, user = fam

    _edit(user, child, "date_of_birth", "01.02.2013")

    child.refresh_from_db()
    assert child.date_of_birth == BORN
    assert DataChangeRequest.objects.get(person=child).changes["date_of_birth"]["new"] == "2013-02-01"


def test_own_name_change_becomes_request(fam):
    parent, _child, _athlete, user = fam

    _edit(user, parent, "name", "Оля")

    parent.refresh_from_db()
    assert parent.name == "Ольга"
    assert DataChangeRequest.objects.filter(person=parent, athlete__isnull=True).exists()


def test_own_phone_applies_immediately_with_audit(fam):
    parent, _child, athlete, user = fam

    ok, _ = _edit(user, parent, "phone", "+7 900 000-00-02")

    parent.refresh_from_db()
    assert ok and parent.phone == "+79000000002"
    entry = AuditLog.objects.get(action="cabinet_contacts_changed")
    assert entry.payload["fields"] == ["phone"] and entry.payload["athlete"] == athlete.pk
    assert "79000000002" not in str(entry.payload)


@pytest.mark.parametrize(("field", "value"), [("phone", "+7 900 000-00-03"), ("email", "x@example.test")])
def test_other_member_contacts_are_not_changed(fam, field, value):
    _parent, child, _athlete, user = fam

    ok, _ = _edit(user, child, field, value)

    child.refresh_from_db()
    assert not ok
    assert getattr(child, field) in (None, "")
    assert not DataChangeRequest.objects.exists()


def test_athlete_fields_are_not_changed_by_representative(fam):
    _parent, child, athlete, user = fam

    ok, _ = _edit(user, child, "rank", "1")

    athlete.refresh_from_db()
    assert not ok and athlete.rank == ""


def test_staff_edits_directly(fam):
    _parent, child, _athlete, _user = fam
    staff = User.objects.create(email="d29-staff@example.test", is_superuser=True, is_staff=True, is_approved=True)

    ok, _ = _edit(staff, child, "surname", "Иной")

    child.refresh_from_db()
    assert ok and child.surname == "Иной"
    assert not DataChangeRequest.objects.exists()
