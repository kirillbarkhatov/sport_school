"""Репетиция трансляции (B13): прошлая трансляция заново, в реальном времени, в новую трансляцию.

Снимки источника прошлой трансляции подаются в копию через тот же `ingest_snapshot`, что и у воркера, с теми же
паузами между снимками (ускоряется `speed`). Копия — ручной источник со статусом «Идёт», поэтому `results_worker`
ведёт её как настоящую: пересчёт, фокус, автофинализация. Публикации — в указанный тестовый канал; без канала —
только сайт и Mini App. Копия создаётся в организации исходной трансляции и ничего в исходной не меняет.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass

from django.utils import timezone

from organizations.context import organization_context

from .models import RawSnapshot, ResultsEvent
from .services import ingest_snapshot, set_status
from .tasks import enqueue_publication

MAX_PAUSE_SEC = 60.0  # длинный перерыв между заездами не держит репетицию часами
COPIED_FIELDS = (
    "column_mappings",
    "poll_interval_sec",
    "idle_interval_sec",
    "finalize_timeout_sec",
    "finalize_max_missing",
    "highlight_club",
)


@dataclass
class RehearsalStep:
    index: int
    total: int
    changed: bool


def create_copy(source: ResultsEvent, *, channel=None, title: str = "") -> ResultsEvent:
    with organization_context(source.organization):
        copy = ResultsEvent(
            organization=source.organization,
            title=(title or f"Репетиция: {source.title}")[:255],
            source_kind=ResultsEvent.SourceKind.MANUAL,
            telegram_channel=channel,
            telegram_enabled=channel is not None,
            public_enabled=True,
            **{name: getattr(source, name) for name in COPIED_FIELDS},
        )
        copy.save()
        set_status(copy.pk, ResultsEvent.Status.RUNNING)
    copy.refresh_from_db()
    return copy


def run(
    source: ResultsEvent,
    target: ResultsEvent,
    *,
    speed: float = 1.0,
    sleep: Callable[[float], None] = time.sleep,
    on_step: Callable[[RehearsalStep], None] | None = None,
) -> int:
    """Подать снимки source в target с паузами оригинала / speed. Возвращает число поданных снимков."""
    snapshots = list(RawSnapshot.objects.filter(event=source).order_by("taken_at", "id").values_list("pk", "taken_at"))
    previous = None
    with organization_context(target.organization):
        for index, (pk, taken_at) in enumerate(snapshots, start=1):
            if previous is not None:
                pause = (taken_at - previous).total_seconds() / max(speed, 0.01)
                sleep(min(max(pause, 0.0), MAX_PAUSE_SEC))
            previous = taken_at
            target.refresh_from_db(fields=["status"])
            if target.status != ResultsEvent.Status.RUNNING:
                break  # репетицию остановили из пульта
            sheets = RawSnapshot.objects.get(pk=pk).sheets()
            result = ingest_snapshot(target.pk, sheets, now=timezone.now())
            if result.changed or result.focus_changed:
                enqueue_publication(target.pk)
            if on_step:
                on_step(RehearsalStep(index=index, total=len(snapshots), changed=result.changed))
    return len(snapshots)
