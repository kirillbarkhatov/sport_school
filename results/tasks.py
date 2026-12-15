import logging

from celery import shared_task
from django.conf import settings
from django.core.cache import cache

logger = logging.getLogger(__name__)


def _keys(event_id: int) -> tuple[str, str]:
    return f"results:tg:lock:{event_id}", f"results:tg:pending:{event_id}"


@shared_task(bind=True, ignore_result=True)
def publish_event_to_telegram(self, event_id: int) -> None:
    """Одна публикация на трансляцию за раз. Изменения во время публикации не теряются: ставится флаг pending,
    и по окончании задача перезапускается с паузой (лимиты Telegram на редактирование).

    Сбой воркера посреди публикации (B15): задача с acks_late возвращается в очередь с тем же id. Блокировка
    хранит id задачи, поэтому повтор забирает её сразу, а не ждёт 120 с; публикация досылает только
    недостающие посты (`telegram.publish` сохраняет каждый шаг).
    """
    from .telegram import publish

    lock_key, pending_key = _keys(event_id)
    task_id = self.request.id or "sync"
    if not cache.add(lock_key, task_id, timeout=120) and cache.get(lock_key) != task_id:
        cache.set(pending_key, "1", timeout=300)
        return
    try:
        publish(event_id)
    except Exception:
        logger.exception("results: публикация в Telegram не удалась event=%s", event_id)
    finally:
        cache.delete(lock_key)
    if cache.delete(pending_key):
        interval = float(getattr(settings, "RESULTS_TELEGRAM_MIN_INTERVAL_SEC", 2.0))
        publish_event_to_telegram.apply_async((event_id,), countdown=interval)


def enqueue_publication(event_id: int) -> None:
    if getattr(settings, "RESULTS_TELEGRAM_SYNC", False):
        publish_event_to_telegram(event_id)
        return
    try:
        publish_event_to_telegram.delay(event_id)
    except Exception:  # брокер недоступен — трансляция не должна падать
        logger.exception("results: не удалось поставить публикацию в очередь event=%s", event_id)


@shared_task(name="results.watchdog", ignore_result=True)
def results_watchdog_task() -> int:
    """A6: раз в 30 с — воркер трансляций жив, посты в канал доходят. Возвращает число отправленных алертов."""
    from .watchdog import check

    return len(check())
