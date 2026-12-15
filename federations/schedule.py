"""Сбор с сайтов федераций по расписанию (C9).

Beat вызывает задачу `federations.scheduled_sync` с одним из планов:
- calendar (раз в 12 ч) — календари всех включённых источников;
- current (раз в 6 ч) — карточки и протоколы текущих стартов (начало за последние `CURRENT_DAYS` дней).
  Протоколы берутся все, а не только новые: судьи правят протокол после старта, а клиент всё равно
  не скачивает страницу заново, если сайт ответил «не изменилась».
- athletes (раз в сутки) — каталог спортсменов без карточек и связь результатов по кодам (C8).

Задача только создаёт запуски `SyncRun` (в параметрах `scheduled: true`) и ставит их в очередь сборщика: один
поток на сайт и паузы обеспечивают воркер `-c 1` и клиент. Источник пропускается, если он выключен, остановлен
после 403/429/CAPTCHA или по нему уже есть запуск в очереди или в работе — так медленный сайт не копит очередь.
Расписание выключается флагом `FEDERATIONS_SYNC_SCHEDULE_ENABLED`; в `STAGING_MODE` beat пуст целиком.
"""

from __future__ import annotations

import logging
from datetime import timedelta

from django.conf import settings
from django.db.models import Q
from django.utils import timezone

from federations import sync
from federations.models import FedSource, SyncRun

logger = logging.getLogger(__name__)

CURRENT_DAYS = 14
STALE_PENDING = timedelta(hours=6)

PLANS: dict[str, list[tuple[str, dict]]] = {
    "calendar": [(SyncRun.Scope.CALENDAR, {})],
    "current": [
        (SyncRun.Scope.COMPETITIONS, {"days": CURRENT_DAYS}),
        (SyncRun.Scope.PROTOCOLS, {"days": CURRENT_DAYS, "all": True}),
    ],
    "athletes": [(SyncRun.Scope.ATHLETES, {})],
}


def _supports(source: FedSource, scope: str) -> bool:
    adapter = sync.ADAPTERS.get(source.code)
    if adapter is None:
        return False
    if scope == SyncRun.Scope.COMPETITIONS:
        return adapter.parse_card is not None
    if scope == SyncRun.Scope.PROTOCOLS:
        return adapter.parse_protocol is not None
    if scope == SyncRun.Scope.ATHLETES:
        return adapter.parse_athlete_list is not None
    return True


def _busy(source: FedSource) -> bool:
    recent = timezone.now() - STALE_PENDING
    return (
        SyncRun.objects.filter(source=source, status__in=(SyncRun.Status.PENDING, SyncRun.Status.RUNNING))
        .filter(Q(created_at__gte=recent) | Q(started_at__gte=recent))
        .exists()
    )


def run_plan(plan: str, *, enqueue=None) -> list[SyncRun]:
    """Создать и поставить в очередь запуски плана. Возвращает созданные запуски."""
    if plan not in PLANS:
        raise ValueError(f"Неизвестный план сбора: {plan}")
    if not getattr(settings, "FEDERATIONS_SYNC_SCHEDULE_ENABLED", False):
        logger.info("federations schedule %s: выключено флагом", plan)
        return []
    if enqueue is None:
        from federations.tasks import enqueue
    now = timezone.now()
    created: list[SyncRun] = []
    for source in FedSource.objects.filter(is_active=True).order_by("code"):
        if source.blocked_until and source.blocked_until > now:
            logger.info("federations schedule %s: %s остановлен до %s", plan, source.code, source.blocked_until)
            continue
        if _busy(source):
            logger.info("federations schedule %s: по %s уже есть запуск", plan, source.code)
            continue
        for scope, params in PLANS[plan]:
            if not _supports(source, scope):
                continue
            run = sync.start_run(source, scope, params={**params, "scheduled": True})
            enqueue(run)
            created.append(run)
    return created
