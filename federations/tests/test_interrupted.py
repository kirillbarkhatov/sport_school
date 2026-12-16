"""C12 (BL-33): сбор переживает перезапуск воркера — отметка хода, «Прерван», продолжение, предел, алерт."""

import logging
from datetime import timedelta
from types import SimpleNamespace

import pytest
from django.utils import timezone

from federations import schedule, sync, tasks
from federations.models import FedSource, Protocol, RaceResult, SyncRun
from federations.tests.test_sync import FakeSite, factory, fake_site, fgs  # noqa: F401

pytestmark = pytest.mark.django_db


def _running(source, scope=SyncRun.Scope.PROTOCOLS, *, beat_ago=None, params=None, started_ago=timedelta(hours=1)):
    run = sync.start_run(source, scope, params=params or {"season": "2026-2027"})
    now = timezone.now()
    SyncRun.objects.filter(pk=run.pk).update(
        status=SyncRun.Status.RUNNING,
        started_at=now - started_ago,
        heartbeat_at=None if beat_ago is None else now - beat_ago,
        log="10:00:00 старт",
    )
    run.refresh_from_db()
    return run


def _consumer(queues):
    return SimpleNamespace(app=SimpleNamespace(amqp=SimpleNamespace(queues=SimpleNamespace(consume_from=queues))))


def test_worker_start_marks_orphan_interrupted_and_enqueues_one_continuation(fgs, settings, monkeypatch):  # noqa: F811
    queued = []
    monkeypatch.setattr(tasks, "enqueue", queued.append)
    orphan = _running(fgs, beat_ago=timedelta(seconds=20))  # отметка свежая: воркер убит только что

    tasks.recover_on_worker_ready(sender=_consumer({settings.CELERY_QUEUE_FEDERATIONS: object()}))

    orphan.refresh_from_db()
    assert orphan.status == SyncRun.Status.FAILED
    assert orphan.error == "Прерван: перезапуск воркера" and orphan.finished_at
    assert orphan.log.endswith("Прерван: перезапуск воркера")
    [continuation] = queued
    assert continuation.retry_of == orphan and continuation.status == SyncRun.Status.PENDING
    assert continuation.scope == orphan.scope
    assert continuation.params == {"season": "2026-2027", "continuation": 1}

    # повторный сигнал (второй воркер, повторная доставка) не плодит продолжений
    tasks.recover_on_worker_ready(sender=_consumer({settings.CELERY_QUEUE_FEDERATIONS: object()}))
    assert len(queued) == 1 and SyncRun.objects.filter(retry_of=orphan).count() == 1


def test_other_workers_do_not_touch_runs(fgs, monkeypatch):  # noqa: F811
    queued = []
    monkeypatch.setattr(tasks, "enqueue", queued.append)
    run = _running(fgs, beat_ago=timedelta(seconds=20))
    tasks.recover_on_worker_ready(sender=_consumer({"celery": object()}))
    tasks.recover_on_worker_ready(sender=_consumer(None))  # без -Q — только очередь по умолчанию
    run.refresh_from_db()
    assert run.status == SyncRun.Status.RUNNING and queued == []


def test_schedule_recovers_only_stale_runs(fgs, settings):  # noqa: F811
    settings.FEDERATIONS_SYNC_SCHEDULE_ENABLED = True
    FedSource.objects.exclude(pk=fgs.pk).update(is_active=False)
    alive = _running(fgs, beat_ago=timedelta(minutes=1))
    queued = []
    assert schedule.run_plan("calendar", enqueue=queued.append) == []  # живой запуск занимает источник
    alive.refresh_from_db()
    assert alive.status == SyncRun.Status.RUNNING

    SyncRun.objects.filter(pk=alive.pk).update(heartbeat_at=timezone.now() - timedelta(minutes=16))
    created = schedule.run_plan("calendar", enqueue=queued.append)
    alive.refresh_from_db()
    assert alive.status == SyncRun.Status.FAILED and alive.error.startswith("Прерван: нет отметки хода")
    # первым идёт продолжение прерванного; плановый календарь ждёт, пока оно в очереди
    assert created == []
    [continuation] = queued
    assert continuation.retry_of_id == alive.pk and continuation.status == SyncRun.Status.PENDING


def test_old_run_without_heartbeat_is_judged_by_start(fgs):  # noqa: F811
    fresh = _running(fgs, started_ago=timedelta(minutes=5))
    assert sync.active_run_exists(fgs)
    SyncRun.objects.filter(pk=fresh.pk).update(started_at=timezone.now() - timedelta(minutes=20))
    assert not sync.active_run_exists(fgs)


def test_continuation_limit_raises_alert(fgs, caplog):  # noqa: F811
    queued = []
    run = _running(fgs, params={"continuation": sync.MAX_CONTINUATIONS})
    with caplog.at_level(logging.ERROR, logger="federations.alerts"):
        assert sync.recover_interrupted(all_running=True, reason="перезапуск воркера", enqueue=queued.append) == []
    run.refresh_from_db()
    assert run.status == SyncRun.Status.FAILED and queued == []
    [record] = [r for r in caplog.records if r.name == "federations.alerts"]
    assert record.levelno == logging.ERROR and f"#{run.pk}" in record.getMessage()


def test_heartbeat_moves_during_run_and_continuation_skips_parsed(fgs, factory, monkeypatch):  # noqa: F811
    sync.execute_run(sync.start_run(fgs, SyncRun.Scope.CALENDAR).pk, client_factory=factory)
    sync.execute_run(
        sync.start_run(fgs, SyncRun.Scope.COMPETITIONS, params={"season": "2026-2027"}).pk, client_factory=factory
    )
    first = sync.execute_run(
        sync.start_run(fgs, SyncRun.Scope.PROTOCOLS, params={"limit": 2}).pk, client_factory=factory
    )
    assert first.heartbeat_at and first.heartbeat_at >= first.started_at
    rows = RaceResult.objects.count()
    parsed = Protocol.objects.exclude(version=0).count()

    # тот же запуск «оборвался»: продолжение берёт только неразобранные, дублей строк нет
    SyncRun.objects.filter(pk=first.pk).update(status=SyncRun.Status.RUNNING, heartbeat_at=None)
    [continuation] = sync.recover_interrupted(all_running=True, reason="перезапуск воркера", enqueue=lambda r: None)
    done = sync.execute_run(continuation.pk, client_factory=factory)
    assert done.status == SyncRun.Status.SUCCESS
    assert done.counters["pages_fetched"] == 2  # следующие неразобранные протоколы
    # образцы протоколов одинаковые: повторный импорт тех же строк не создаёт ни версий, ни строк
    assert Protocol.objects.exclude(version=0).count() == parsed
    assert RaceResult.objects.count() == rows


def test_dry_run_continuation_keeps_dry_run(fgs):  # noqa: F811
    run = sync.start_run(fgs, SyncRun.Scope.CALENDAR, dry_run=True)
    SyncRun.objects.filter(pk=run.pk).update(status=SyncRun.Status.RUNNING, started_at=timezone.now())
    [continuation] = sync.recover_interrupted(all_running=True, reason="x", enqueue=lambda r: None)
    assert continuation.dry_run is True


def test_inactive_source_continuation_fails_cleanly(fgs, factory):  # noqa: F811
    _running(fgs, beat_ago=timedelta(hours=1))
    [continuation] = sync.recover_interrupted(enqueue=lambda r: None)
    FedSource.objects.filter(pk=fgs.pk).update(is_active=False)
    done = sync.execute_run(continuation.pk, client_factory=factory)
    assert done.status == SyncRun.Status.FAILED and "выключен" in done.error
