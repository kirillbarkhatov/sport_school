"""Ошибки приложения — в служебный чат Telegram (A4).

Отправка не блокирует запрос: `emit` только кладёт сообщение в очередь, в Telegram его отправляет фоновый поток.
Одинаковые ошибки за окно (5 минут) склеиваются: первая уходит сразу, остальные считаются и уходят одним
сообщением «×N» по окончании окна. Так волна однотипных ошибок даёт не больше двух сообщений на процесс.

Ошибку определяют логгер, уровень, шаблон сообщения и тип исключения с местом, где оно возникло, — без
значений аргументов, чтобы одна и та же ошибка с разными id считалась одной.
"""

from __future__ import annotations

import atexit
import logging
import queue
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

import httpx
from django.conf import settings

DEDUP_WINDOW_SECONDS = 300
QUEUE_SIZE = 200
FLUSH_EVERY_SECONDS = 5


@dataclass
class _Burst:
    first_line: str
    started: float
    repeats: int = 0  # сколько повторов после первого (первое уже отправлено)


class TelegramLogHandler(logging.Handler):
    """Logging handler: отправка в чат Telegram через очередь и фоновый поток, с антиспамом."""

    max_message_length = 4096

    def __init__(
        self,
        chat_id: str,
        *,
        timeout: float = 5.0,
        level=logging.NOTSET,
        window: float = DEDUP_WINDOW_SECONDS,
        send: Callable[[str], None] | None = None,
        clock: Callable[[], float] = time.monotonic,
        start_thread: bool = True,
    ):
        super().__init__(level)
        self.chat_id = str(chat_id)
        self.timeout = timeout
        self.window = window
        self.clock = clock
        self._send_impl = send or self._send_http
        self._queue: queue.Queue[str] = queue.Queue(maxsize=QUEUE_SIZE)
        self._bursts: dict[tuple, _Burst] = {}
        self._bursts_lock = threading.Lock()
        self._start_thread = start_thread
        self._thread: threading.Thread | None = None
        self._thread_lock = threading.Lock()
        self.dropped = 0

    # --- запись -----------------------------------------------------------------------------------

    def emit(self, record: logging.LogRecord) -> None:
        if not self.enabled():
            return
        try:
            message = self.format(record)
            if not message:
                return
            key = self.fingerprint(record)
            now = self.clock()
            with self._bursts_lock:
                self._flush_due(now)
                burst = self._bursts.get(key)
                if burst is not None:
                    burst.repeats += 1
                    return
                self._bursts[key] = _Burst(first_line=message.splitlines()[0][:300], started=now)
            self._enqueue(message)
            self._ensure_thread()
        except Exception:
            self.handleError(record)

    def enabled(self) -> bool:
        return bool(settings.BOT_TOKEN and self.chat_id)

    @staticmethod
    def fingerprint(record: logging.LogRecord) -> tuple:
        exc_type, where = "", ""
        if record.exc_info and record.exc_info[0] is not None:
            exc_type = record.exc_info[0].__name__
            tb = record.exc_info[2]
            while tb is not None and tb.tb_next is not None:
                tb = tb.tb_next
            if tb is not None:
                where = f"{tb.tb_frame.f_code.co_filename}:{tb.tb_lineno}"
        return (record.name, record.levelno, str(record.msg)[:300], exc_type, where)

    # --- склейка повторов -------------------------------------------------------------------------

    def _flush_due(self, now: float, *, force: bool = False) -> None:
        """Закрыть окна, которые истекли: по повторам — одно сообщение «×N». Вызывать под _bursts_lock."""
        for key, burst in list(self._bursts.items()):
            if not force and now - burst.started < self.window:
                continue
            del self._bursts[key]
            if burst.repeats:
                minutes = max(1, round(self.window / 60))
                self._enqueue(f"×{burst.repeats} за {minutes} мин — повторы ошибки:\n{burst.first_line}")

    def flush_due(self, *, force: bool = False) -> None:
        with self._bursts_lock:
            self._flush_due(self.clock(), force=force)

    # --- очередь и отправка -----------------------------------------------------------------------

    def _enqueue(self, message: str) -> None:
        if len(message) > self.max_message_length:
            message = f"{message[: self.max_message_length - 3]}..."
        try:
            self._queue.put_nowait(message)
        except queue.Full:
            self.dropped += 1  # чат журнала не должен держать память процесса

    def _ensure_thread(self) -> None:
        if not self._start_thread or (self._thread and self._thread.is_alive()):
            return
        with self._thread_lock:
            if self._thread and self._thread.is_alive():
                return
            self._thread = threading.Thread(target=self._run, name="telegram-log", daemon=True)
            self._thread.start()
            atexit.register(self.drain, 2.0, close=True)

    def _run(self) -> None:
        while True:
            try:
                message = self._queue.get(timeout=FLUSH_EVERY_SECONDS)
            except queue.Empty:
                self.flush_due()
                continue
            self._deliver(message)

    def drain(self, timeout: float = 2.0, *, close: bool = False) -> None:
        """Отправить всё, что в очереди, не дольше timeout секунд; close — сначала закрыть все окна повторов."""
        deadline = time.monotonic() + timeout
        self.flush_due(force=close)
        while time.monotonic() < deadline:
            try:
                message = self._queue.get_nowait()
            except queue.Empty:
                return
            self._deliver(message)

    def _deliver(self, message: str) -> None:
        try:
            self._send_impl(message)
        except Exception:  # noqa: BLE001 — сбой чата журнала не должен ронять процесс
            pass

    def _send_http(self, message: str) -> None:
        response = httpx.post(
            f"https://api.telegram.org/bot{settings.BOT_TOKEN}/sendMessage",
            json={"chat_id": self.chat_id, "text": message},
            timeout=self.timeout,
        )
        response.raise_for_status()
