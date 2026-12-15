"""A4: ошибки в Telegram — через очередь в фоне, одинаковые за 5 минут склеиваются в «×N»."""

import logging
import threading
import time

import pytest

from config.logging_handlers import TelegramLogHandler


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def handler(settings):
    settings.BOT_TOKEN = "123456:TEST"
    sent = []
    clock = Clock()
    h = TelegramLogHandler("-100", send=sent.append, clock=clock, start_thread=False)
    h.setFormatter(logging.Formatter("%(levelname)s %(name)s: %(message)s"))
    logger = logging.getLogger("a4.test")
    logger.propagate = False
    logger.addHandler(h)
    yield logger, h, sent, clock
    logger.removeHandler(h)


def _fail(logger, item_id):
    try:
        raise ValueError(f"нет записи {item_id}")
    except ValueError:
        logger.exception("Ошибка обработки %s", item_id)


def test_fifty_identical_errors_at_most_two_messages(handler):
    logger, h, sent, clock = handler
    for i in range(50):
        _fail(logger, i)  # разные аргументы — та же ошибка
    h.drain()
    assert len(sent) == 1 and sent[0].startswith("ERROR a4.test: Ошибка обработки 0")
    clock.now += 301
    h.drain()
    assert len(sent) == 2
    assert sent[1].startswith("×49 за 5 мин — повторы ошибки:\nERROR a4.test: Ошибка обработки 0")


def test_different_errors_are_not_merged_and_window_restarts(handler):
    logger, h, sent, clock = handler
    _fail(logger, 1)
    logger.error("Другая ошибка")
    h.drain()
    assert len(sent) == 2
    clock.now += 301
    _fail(logger, 2)  # окно истекло, повторов не было — отдельного «×N» нет, ошибка уходит заново
    h.drain()
    assert len(sent) == 3 and "Ошибка обработки 2" in sent[2]


def test_emit_does_not_wait_for_telegram(settings):
    settings.BOT_TOKEN = "123456:TEST"
    gate = threading.Event()
    delivered = []

    def slow_send(message):
        gate.wait(5)
        delivered.append(message)

    h = TelegramLogHandler("-100", send=slow_send)
    record = logging.LogRecord("a4.slow", logging.ERROR, __file__, 1, "медленный чат", None, None)
    started = time.monotonic()
    h.emit(record)
    assert time.monotonic() - started < 0.1  # запрос не ждёт сети
    gate.set()
    deadline = time.monotonic() + 3
    while not delivered and time.monotonic() < deadline:
        time.sleep(0.01)
    assert delivered == ["медленный чат"]


def test_disabled_without_token_and_queue_bounded(settings):
    settings.BOT_TOKEN = ""
    h = TelegramLogHandler("-100", send=lambda m: None, start_thread=False)
    h.emit(logging.LogRecord("a4", logging.ERROR, __file__, 1, "x", None, None))
    assert h._queue.empty()
    settings.BOT_TOKEN = "123456:TEST"
    for i in range(500):
        h.emit(logging.LogRecord("a4", logging.ERROR, __file__, 1, f"ошибка {i}", None, None))
    assert h._queue.qsize() == 200 and h.dropped == 300
