"""BL-36: приглашение в боте — разбор start-параметра, вопрос «Вы — …?» без дат и контактов, ответы."""

import pytest

from access import services
from organizations.context import organization_context
from organizations.models import Organization
from school.models import Athlete, Family, FamilyAthleteProfile, FamilyMember, Person
from tg_bot.handlers import invitation as handler
from users.models import User

pytestmark = pytest.mark.django_db


@pytest.fixture
def token():
    org = Organization.objects.get(slug="ksclub")
    with organization_context(org):
        parent = Person.objects.create(surname="Синтетова", name="Мария", phone="+70000000000")
        child = Person.objects.create(surname="Синтетов", name="Пётр")
        athlete = Athlete.objects.create(person=child)
        family = Family.objects.create(family_name="Синтетовы", contact_person=parent)
        FamilyMember.objects.create(family=family, person=parent, relation="mother")
        FamilyAthleteProfile.objects.create(family=family, athlete=athlete)
        _, token = services.create_invitation(parent, family=family)
    return token


def test_start_payload_parsing():
    assert handler.invitation_token("inv_abc") == "abc"
    assert handler.invitation_token("inv_") is None
    assert handler.invitation_token("auth_abc") is None
    assert handler.invitation_token(None) is None


def test_question_shows_names_only_and_buttons_carry_token(token):
    text, markup = handler._question(token)
    assert "Вы — Мария Синтетова, мама — Пётр?" in text
    assert "+7" not in text
    data = [b.callback_data for row in markup.inline_keyboard for b in row]
    assert data == [f"inv:y:{token}", f"inv:n:{token}"]
    assert all(len(d.encode()) <= 64 for d in data)


def test_answers(token):
    user = User.objects.create(email="777@autogen.local", tg_id=777)
    assert "доступ" in handler._accept(token, user)
    assert "уже использована" in handler._accept(token, user)
    text, markup = handler._question(token)
    assert markup is None and "уже использована" in text


def test_unknown_token():
    text, markup = handler._question("nope")
    assert markup is None and "не найдена" in text
