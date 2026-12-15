"""A6: алерты — воркер трансляций молчит, посты в канал не доходят; одно сообщение на случай и «восстановлено»."""

import json
import os
import subprocess
import sys
import time
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

import pytest
from django.core.cache import cache
from django.utils import timezone

from bot.models import TelegramChat
from results import watchdog
from results.models import ResultsEvent, TelegramPublication
from results.worker import Supervisor

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def clean_cache():
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def running():
    return ResultsEvent.objects.create(
        title="Открытие сезона", source_kind=ResultsEvent.SourceKind.MANUAL, status=ResultsEvent.Status.RUNNING
    )


def test_worker_stopped_during_broadcast_alerts_once_then_recovers(running, caplog):
    now = time.time()
    watchdog.heartbeat(now)
    assert watchdog.check(now + 10) == []
    # воркер остановлен: отметка стареет — сообщение не позже чем через минуту (проверка раз в 30 с)
    sent = watchdog.check(now + 31)
    assert len(sent) == 1 and "Воркер трансляций не отвечает (31 с без отметки)" in sent[0]
    assert "Открытие сезона" in sent[0]
    assert watchdog.check(now + 61) == []  # одно сообщение на случай
    watchdog.heartbeat(now + 70)
    assert watchdog.check(now + 75) == ["✅ Воркер трансляций снова работает."]
    assert [r.name for r in caplog.records if r.levelname == "ERROR"] == ["results.alerts"] * 2


def test_no_broadcast_no_alert_and_supervisor_writes_heartbeat(running):
    ResultsEvent.objects.filter(pk=running.pk).update(status=ResultsEvent.Status.FINISHED)
    assert watchdog.check() == []
    supervisor = Supervisor()
    with patch("results.worker.close_old_connections"):  # в тесте соединение держит транзакцию
        supervisor.scan()
    assert abs(cache.get(watchdog.HEARTBEAT_KEY) - time.time()) < 5


def test_channel_publication_error_and_lag(running):
    running.telegram_enabled = True
    running.telegram_channel = TelegramChat.objects.create(chat_id=-1001, type=TelegramChat.ChatType.CHANNEL)
    running.save()
    watchdog.heartbeat()
    pub = TelegramPublication.objects.create(event=running, published_version=running.version, last_error="Forbidden")
    sent = watchdog.check()
    assert sent == ["⚠️ «Открытие сезона»: посты в канал не доходят — Forbidden"]
    TelegramPublication.objects.filter(pk=pub.pk).update(last_error="")
    assert watchdog.check() == ["✅ «Открытие сезона»: посты в канал снова доходят."]
    # данные ушли вперёд, а публикации нет больше 2 минут
    ResultsEvent.objects.filter(pk=running.pk).update(version=running.version + 3)
    TelegramPublication.objects.filter(pk=pub.pk).update(updated_at=timezone.now() - timedelta(minutes=3))
    assert "отстают от результатов" in watchdog.check()[0]


def test_prod_config_beat_schedule_and_alerts_logger_to_telegram():
    """Как на проде (с токеном и чатом журнала): проверка раз в 30 с, логгер алертов подключён к Telegram."""
    root = Path(__file__).resolve().parents[2]
    code = (
        "import json, config.settings as s; "
        "print(json.dumps([s.CELERY_BEAT_SCHEDULE['results-watchdog'], s.LOGGING['loggers']['results.alerts']]))"
    )
    env = {
        "PATH": os.environ.get("PATH", ""),
        "ENV_FILE": "",
        "SECRET_KEY": "x",
        "SITE_BASE_URL": "https://example.org",
        "BOT_TOKEN": "123456:TEST-TOKEN",
        "TELEGRAM_LOG_CHAT_ID": "-100",
        "LOG_DIR": str(root / "logs"),
    }
    out = subprocess.run([sys.executable, "-c", code], cwd=root, env=env, capture_output=True, text=True, check=True)
    beat, logger = json.loads(out.stdout.strip().splitlines()[-1])
    assert beat == {"task": "results.watchdog", "schedule": 30.0}
    assert "telegram" in logger["handlers"] and logger["propagate"] is False
