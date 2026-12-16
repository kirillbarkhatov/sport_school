"""Задачи Celery сбора с сайтов федераций (C7). Очередь — `CELERY_QUEUE_FEDERATIONS` (маршрут в settings)."""

import logging

from celery import shared_task
from celery.signals import worker_ready
from django.conf import settings

from federations import sync

logger = logging.getLogger(__name__)


@shared_task(name="federations.sync_run", ignore_result=True)
def sync_run_task(run_id: int) -> None:
    """Выполнить запуск сбора. Повторная доставка (acks_late) не запускает его второй раз: статус уже не pending."""
    sync.execute_run(run_id)


def enqueue(run) -> None:
    result = sync_run_task.delay(run.pk)
    run.task_id = result.id or ""
    run.save(update_fields=["task_id"])


@shared_task(name="federations.scheduled_sync", ignore_result=True)
def scheduled_sync_task(plan: str) -> None:
    """Запуски по расписанию (C9): только создаёт `SyncRun` и ставит их в очередь сборщика."""
    from federations import schedule

    schedule.run_plan(plan)


def consumed_queues(consumer) -> set[str]:
    """Очереди, которые слушает воркер: из `-Q`, а без него — очередь по умолчанию."""
    app = getattr(consumer, "app", None)
    queues = getattr(getattr(app, "amqp", None), "queues", None)
    consume_from = getattr(queues, "consume_from", None)
    if consume_from:
        return set(consume_from)
    default = getattr(getattr(app, "conf", None), "task_default_queue", None) or "celery"
    return {default}


@worker_ready.connect(dispatch_uid="federations_recover_on_worker_ready", weak=False)
def recover_on_worker_ready(sender=None, **_kwargs) -> None:
    """C12: воркер сборщика стартовал — запуски «Идёт» никто не выполняет, их прервал перезапуск."""
    if settings.CELERY_QUEUE_FEDERATIONS not in consumed_queues(sender):
        return
    try:
        created = sync.recover_interrupted(all_running=True, reason="перезапуск воркера")
    except Exception:  # noqa: BLE001 — старт воркера не должен падать из-за восстановления
        logger.exception("federations: не удалось восстановить прерванные запуски при старте воркера")
        return
    if created:
        logger.warning("federations: после перезапуска воркера поставлено продолжений: %s", len(created))
