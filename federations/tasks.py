"""Задачи Celery сбора с сайтов федераций (C7). Очередь — `CELERY_QUEUE_FEDERATIONS` (маршрут в settings)."""

from celery import shared_task

from federations import sync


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
