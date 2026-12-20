"""BL-72: бот не перезаписывает Telegram-поля человека — дописывает пустые, расхождение — подсказка менеджеру.
Данные синтетические."""

import pytest

from organizations.models import AuditLog
from people.services import create_person
from users.models import User
from users.services.linking import UserTelegramProfile, update_user_from_telegram

pytestmark = pytest.mark.django_db


def _profile(tg_id=700000501, username="synthetic_new"):
    return UserTelegramProfile(tg_id=tg_id, username=username, first_name="Тест", last_name="Тестов", phone="")


def _user(person, tg_id=700000501):
    return User.objects.create(email=f"{tg_id}@autogen.local", tg_id=tg_id, person=person)


def test_empty_telegram_fields_are_filled():
    person = create_person(source="t", surname="Пустов", name="Илья", gender="male")
    update_user_from_telegram(_user(person), _profile())
    person.refresh_from_db()
    assert person.telegram_id == 700000501
    assert person.telegram_username == "synthetic_new"
    assert not AuditLog.objects.filter(action="person_telegram_mismatch").exists()


def test_filled_telegram_fields_are_not_overwritten_and_noted_once():
    person = create_person(
        source="t",
        surname="Полнов",
        name="Илья",
        gender="male",
        telegram_id=700000599,
        telegram="https://t.me/old_nick",
    )
    user = _user(person)
    for _ in range(3):  # бот вызывает это на каждом сообщении
        update_user_from_telegram(user, _profile())
    person.refresh_from_db()
    assert person.telegram_id == 700000599
    assert person.telegram_username == "old_nick"
    notes = AuditLog.objects.filter(action="person_telegram_mismatch", target_id=str(person.pk))
    assert notes.count() == 1
    assert notes.get().payload == {"fields": ["telegram_id", "telegram"], "user": user.pk}


def test_same_values_change_nothing():
    person = create_person(
        source="t",
        surname="Ровнов",
        name="Илья",
        gender="male",
        telegram_id=700000501,
        telegram="https://t.me/synthetic_new",
    )
    update_user_from_telegram(_user(person), _profile())
    assert not AuditLog.objects.filter(action="person_telegram_mismatch").exists()
