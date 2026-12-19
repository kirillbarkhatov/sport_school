"""Счётчики отправок бота за день (BL-26): успешные и неуспешные по видам рассылок — для ежедневного отчёта.

Только числа, без получателей и текста. Хранятся в кэше (Redis) трое суток; потеря счётчиков не ломает отправку.
"""

from __future__ import annotations

import datetime as dt
import logging

from django.core.cache import cache
from django.utils import timezone

logger = logging.getLogger(__name__)

TTL = 3 * 24 * 3600
KINDS = {
    "staff": "служебные уведомления (администраторы, тренеры, менеджеры)",
    "reminders": "напоминания о тренировках",
    "cabinet_reminders": "напоминания о сроках документов",
    "cabinet_decisions": "решения по загрузкам Кабинета",
}


def _key(day: dt.date, kind: str, ok: bool) -> str:
    return f"bot:delivery:{day.isoformat()}:{kind}:{'ok' if ok else 'fail'}"


def record(kind: str, *, ok: bool) -> None:
    key = _key(timezone.localdate(), kind, ok)
    try:
        if not cache.add(key, 1, TTL):
            cache.incr(key)
    except Exception:  # noqa: BLE001 — статистика не должна мешать отправке
        logger.debug("delivery stats: не удалось записать %s", key, exc_info=True)


def snapshot(day: dt.date) -> dict[str, dict[str, int]]:
    """{kind: {"ok": n, "fail": n}} — только виды, по которым были отправки."""
    keys = {(kind, ok): _key(day, kind, ok) for kind in KINDS for ok in (True, False)}
    try:
        values = cache.get_many(list(keys.values()))
    except Exception:  # noqa: BLE001
        logger.debug("delivery stats: кэш недоступен", exc_info=True)
        return {}
    out: dict[str, dict[str, int]] = {}
    for (kind, ok), key in keys.items():
        count = int(values.get(key) or 0)
        if count:
            out.setdefault(kind, {"ok": 0, "fail": 0})["ok" if ok else "fail"] = count
    return out
