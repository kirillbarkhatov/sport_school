"""BL-26: ежедневный отчёт бота — действия пользователей, успешные отправки и ошибки доставки отдельно; служебные
адреса `@autogen.local` в отчёт не попадают. Данные синтетические, Telegram не вызывается."""

from unittest import mock

import pytest
from asgiref.sync import async_to_sync
from django.core.cache import cache
from django.utils import timezone
from telegram.error import Forbidden

from tg_bot.services import delivery_stats
from tg_bot.services.notifications import notify_admins_bot
from users.models import User
from users.tasks import build_bot_activity_report

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def clean_cache():
    cache.clear()
    yield
    cache.clear()


def test_report_sections_and_no_autogen_email():
    now = timezone.now()
    User.objects.create(
        email="7001@autogen.local", tg_id=7001, tg_username="synthetic_parent", last_bot_interaction_at=now
    )
    User.objects.create(
        email="coach@example.com", first_name="Тренер", last_name="Синтетик", tg_id=7002, last_bot_interaction_at=now
    )
    delivery_stats.record("reminders", ok=True)
    delivery_stats.record("reminders", ok=True)
    delivery_stats.record("reminders", ok=False)
    delivery_stats.record("cabinet_decisions", ok=True)

    text, count = build_bot_activity_report(timezone.localdate())
    assert count == 2
    assert "autogen" not in text
    assert "@synthetic_parent" in text and "Тренер Синтетик" in text and "email: coach@example.com" in text
    actions, sent, failed = text.split("\n\n")[1:]
    assert actions.startswith("Действия пользователей: 2")
    assert sent.splitlines() == [
        "Отправлено ботом: 3",
        "• напоминания о тренировках: 2",
        "• решения по загрузкам Кабинета: 1",
    ]
    assert failed.splitlines() == ["Ошибки доставки: 1", "• напоминания о тренировках: 1"]


def test_empty_day():
    text, count = build_bot_activity_report(timezone.localdate())
    assert count == 0
    assert "взаимодействий не зафиксировано" in text
    assert "Отправлено ботом: 0" in text and "Ошибки доставки: 0" in text


def test_staff_notifications_counted():
    bot = mock.AsyncMock()
    bot.send_message.side_effect = [None, Forbidden("blocked")]
    with mock.patch("tg_bot.services.notifications._resolve_recipient_ids", mock.AsyncMock(return_value=[1, 2])):
        async_to_sync(notify_admins_bot)(bot, "синтетическое уведомление")
    assert delivery_stats.snapshot(timezone.localdate()) == {"staff": {"ok": 1, "fail": 1}}
