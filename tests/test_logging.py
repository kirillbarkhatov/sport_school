"""A1 (BL-22): запросы с чужим Host — 400 и строка в файле журнала, в Telegram ничего."""

import json
import logging
import logging.handlers
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
LOGGER = "django.security.DisallowedHost"


def _prod_logging() -> dict:
    """LOGGING из config.settings в отдельном процессе, как на проде: с токеном бота и чатом журнала."""
    code = "import json, config.settings as s; print(json.dumps(s.LOGGING['loggers']))"
    env = {
        "PATH": os.environ.get("PATH", ""),
        "ENV_FILE": "",
        "SECRET_KEY": "x",
        "SITE_BASE_URL": "https://example.org",
        "BOT_TOKEN": "123456:TEST-TOKEN",
        "TELEGRAM_LOG_CHAT_ID": "-100",
        "LOG_DIR": str(ROOT / "logs"),
    }
    out = subprocess.run(
        [sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True, check=True
    ).stdout
    return json.loads(out.strip().splitlines()[-1])


def test_prod_config_disallowed_host_only_to_file():
    loggers = _prod_logging()
    assert loggers[LOGGER]["handlers"] == ["file"]
    assert loggers[LOGGER]["propagate"] is False
    # Остальные ошибки Django по-прежнему уходят в Telegram.
    assert "telegram" in loggers["django"]["handlers"]


class _Recorder(logging.Handler):
    def __init__(self):
        super().__init__(logging.DEBUG)
        self.records = []

    def emit(self, record):
        self.records.append(record)


@pytest.mark.django_db
def test_foreign_host_400_logged_to_file_not_telegram(client):
    django_logger = logging.getLogger("django")
    host_logger = logging.getLogger(LOGGER)
    telegram = _Recorder()  # стоит там же, где на проде TelegramLogHandler
    in_file = _Recorder()
    django_logger.addHandler(telegram)
    host_logger.addHandler(in_file)
    try:
        response = client.get("/healthz/", HTTP_HOST="scan.example.invalid")
    finally:
        django_logger.removeHandler(telegram)
        host_logger.removeHandler(in_file)

    assert response.status_code == 400
    assert [r.name for r in in_file.records] == [LOGGER]
    assert telegram.records == []
    assert host_logger.propagate is False
    assert any(isinstance(h, logging.handlers.TimedRotatingFileHandler) for h in host_logger.handlers)
