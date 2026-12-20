"""BL-70: сервис people — порядок ключей, подсказки, создание с журналом, роли. Данные синтетические."""

import datetime

import pytest

from members.models import PersonMergeRedirect
from organizations.models import AuditLog, Organization
from people import services as people
from school.models import Athlete, Coach, Person

pytestmark = pytest.mark.django_db
BORN = datetime.date(2012, 4, 9)


@pytest.fixture
def org():
    return Organization.objects.get(slug="ksclub")


def _person(**kw):
    defaults = {"surname": "Ёлкин", "name": "Артём", "gender": "male", "date_of_birth": BORN}
    defaults.update(kw)
    return people.create_person(source="test", **defaults)


def test_telegram_id_is_exact(org):
    p = _person(date_of_birth=None, telegram_id=700000301)
    match = people.find_person(org, telegram_id=700000301, surname="Другой", name="Человек")
    assert match.kind == people.EXACT and match.person == p and match.reason == "telegram_id"


def test_duplicate_telegram_id_is_refused_by_database(org):
    from django.db import IntegrityError, transaction

    _person(telegram_id=700000302)
    with pytest.raises(IntegrityError), transaction.atomic():
        _person(surname="Иной", telegram_id=700000302)


def test_name_and_birth_exact_ignores_yo_and_case(org):
    p = _person()
    match = people.find_person(org, surname="ЕЛКИН", name="артем", born=BORN)
    assert match.kind == people.EXACT and match.person == p and match.reason == "name_birth"


def test_middlename_conflict_is_not_exact(org):
    _person(middlename="Ильич")
    assert (
        people.find_person(org, surname="Елкин", name="Артем", middlename="Петрович", born=BORN).kind != people.EXACT
    )


@pytest.mark.parametrize(
    ("kwargs", "reason"),
    [
        ({"surname": "Елкин", "name": "Артем"}, "name"),
        ({"surname": "Елкин", "name": "Артем", "born": datetime.date(2012, 12, 1)}, "name_year"),
        ({"surname": "Совсем", "name": "Другой", "phone": "8 (900) 000-00-11"}, "phone"),
    ],
)
def test_hints_are_only_candidates(org, kwargs, reason):
    _person(phone="+79000000011")
    match = people.find_person(org, **kwargs)
    assert match.kind == people.CANDIDATES and reason in match.candidates[0].reasons


def test_redirected_people_do_not_take_part(org):
    keep, drop = _person(surname="Оставь"), _person()
    PersonMergeRedirect.objects.create(source_person=drop, target_person=keep)
    assert people.find_person(org, surname="Елкин", name="Артем", born=BORN).kind == people.NONE


def test_external_person_is_only_candidate(org):
    p = _person()
    Person.all_objects.filter(pk=p.pk).update(is_external=True)  # прежние «внешние» (BL-78): сервис их не создаёт
    match = people.find_person(org, surname="Елкин", name="Артем", born=BORN)
    assert match.kind == people.CANDIDATES and match.candidates[0].person == p


def test_find_or_create_exact_fills_only_empty_fields(org):
    p = _person(phone="+79000000012")
    result = people.find_or_create_person(
        org,
        surname="Елкин",
        name="Артем",
        born=BORN,
        phone="+79000000099",
        email="e@example.test",
        source="test",
        role=people.ATHLETE,
    )
    p.refresh_from_db()
    assert result == p and p.phone == "+79000000012" and p.email == "e@example.test"
    assert Athlete.objects.filter(person=p).count() == 1


def test_find_or_create_candidates_need_decision(org):
    _person()
    before = Person.objects.count()
    result = people.find_or_create_person(org, surname="Елкин", name="Артем", source="test")
    assert isinstance(result, people.PendingDecision) and Person.objects.count() == before


def test_force_new_creates_with_reason_in_audit(org):
    _person()
    created = people.find_or_create_person(
        org, surname="Елкин", name="Артем", source="test", actor=None, force_new=True, force_reason="manager_said"
    )
    entry = AuditLog.objects.filter(action="person_created", target_id=str(created.pk)).get()
    assert entry.payload == {"source": "test", "reason": "manager_said"}


def test_create_writes_audit_without_personal_data(org):
    p = people.find_or_create_person(org, surname="Новый", name="Человек", born=BORN, source="unit", role=people.COACH)
    entry = AuditLog.objects.get(action="person_created", target_id=str(p.pk))
    assert entry.payload == {"source": "unit"} and "Новый" not in str(entry.payload)
    assert Coach.objects.filter(person=p).exists()


def test_ensure_role_is_idempotent(org):
    p = _person()
    assert people.ensure_role(p, people.ATHLETE) == people.ensure_role(p, people.ATHLETE)
    with pytest.raises(people.PeopleError):
        people.ensure_role(p, "pilot")


def test_save_new_person_refuses_exact_duplicate(org):
    _person()
    with pytest.raises(people.PeopleError):
        people.save_new_person(Person(surname="Елкин", name="Артём", date_of_birth=BORN, gender="male"), source="t")
