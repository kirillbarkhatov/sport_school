"""Алерты трансляции в служебный чат (A6): воркер не отвечает, посты в канал не доходят.

Воркер (`results_worker`) на каждом обходе пишет в кэш отметку времени. Периодическая задача Celery раз в 30 с
проверяет: если идёт хотя бы одна трансляция, а отметке больше WORKER_STALE_SECONDS, — сообщение в чат.
Так же для каждой идущей трансляции с публикацией в канал: последняя публикация с ошибкой или отстаёт от
данных дольше PUBLICATION_LAG_SECONDS. Одно сообщение на случай; когда всё восстановилось — сообщение об этом.

Сообщения идут через логгер `results.alerts`, он подключён к чату журнала (config/settings.py, LOGGING).
Если упал сам общий воркер Celery со встроенным beat, проверка не выполнится — это видно по healthcheck.
"""

from __future__ import annotations

import logging
import time

from django.core.cache import cache
from django.utils import timezone

from .models import ResultsEvent, TelegramPublication

logger = logging.getLogger("results.alerts")

HEARTBEAT_KEY = "results:worker:heartbeat"
WORKER_STALE_SECONDS = 30
PUBLICATION_LAG_SECONDS = 120
_INCIDENT_TTL = 24 * 3600


def heartbeat(now: float | None = None) -> None:
    cache.set(HEARTBEAT_KEY, now if now is not None else time.time(), timeout=3600)


def _incident(key: str, active: bool, open_message: str, close_message: str) -> str | None:
    """Открыть случай (одно сообщение) или закрыть его (сообщение о восстановлении)."""
    flag = f"results:alert:{key}"
    if active:
        if cache.add(flag, 1, timeout=_INCIDENT_TTL):
            logger.error(open_message)
            return open_message
    elif cache.get(flag):
        cache.delete(flag)
        logger.error(close_message)
        return close_message
    return None


def check(now: float | None = None) -> list[str]:
    """Проверить воркер и публикации; вернуть отправленные сообщения."""
    now = now if now is not None else time.time()
    sent: list[str] = []
    running = list(
        ResultsEvent.all_objects.filter(status=ResultsEvent.Status.RUNNING).values("id", "title", "version")
    )
    beat = cache.get(HEARTBEAT_KEY)
    silent = None if beat is None else int(now - beat)
    worker_down = bool(running) and (silent is None or silent > WORKER_STALE_SECONDS)
    titles = ", ".join(e["title"] or f"#{e['id']}" for e in running[:5])
    since = "нет отметок" if silent is None else f"{silent} с без отметки"
    message = _incident(
        "worker",
        worker_down,
        f"⚠️ Воркер трансляций не отвечает ({since}). Идут: {titles}. Результаты не обновляются.",
        "✅ Воркер трансляций снова работает.",
    )
    if message:
        sent.append(message)

    publications = {
        p["event_id"]: p
        for p in TelegramPublication.all_objects.filter(event_id__in=[e["id"] for e in running]).values(
            "event_id", "published_version", "last_error", "updated_at"
        )
    }
    tg_events = set(
        ResultsEvent.all_objects.filter(
            pk__in=[e["id"] for e in running], telegram_enabled=True, telegram_channel__isnull=False
        ).values_list("pk", flat=True)
    )
    moment = timezone.now()
    for event in running:
        if event["id"] not in tg_events:
            continue
        pub = publications.get(event["id"])
        lagging = bool(
            pub
            and pub["published_version"] < event["version"]
            and (moment - pub["updated_at"]).total_seconds() > PUBLICATION_LAG_SECONDS
        )
        failing = bool(pub and pub["last_error"]) or lagging
        reason = (pub or {}).get("last_error") or "посты отстают от результатов больше 2 минут"
        title = event["title"] or f"#{event['id']}"
        message = _incident(
            f"pub:{event['id']}",
            failing,
            f"⚠️ «{title}»: посты в канал не доходят — {reason[:300]}",
            f"✅ «{title}»: посты в канал снова доходят.",
        )
        if message:
            sent.append(message)
    return sent
