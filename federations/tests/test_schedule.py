"""C9: сбор по расписанию — запуски видны в SyncRun, пропуски, флаг, окно текущих стартов, beat как на проде."""

import json
import os
import subprocess
import sys
from datetime import timedelta
from pathlib import Path

import pytest
from django.utils import timezone

from federations import schedule, sync
from federations.models import Competition, FedSource, SyncRun
from federations.tests.test_sync import (  # noqa: F401
    FakeSite,  # noqa: F401 — фикстуры ниже
    factory,
    fake_site,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def queued():
    return []


@pytest.fixture(autouse=True)
def enabled(settings):
    settings.FEDERATIONS_SYNC_SCHEDULE_ENABLED = True


def _plan(name, queued):
    return schedule.run_plan(name, enqueue=queued.append)


def test_calendar_plan_creates_runs_for_active_sources(queued):
    FedSource.objects.exclude(code__in=sync.ADAPTERS).update(is_active=False)
    runs = _plan("calendar", queued)
    codes = sorted(run.source.code for run in runs)
    assert codes == sorted(FedSource.objects.filter(is_active=True).values_list("code", flat=True))
    assert queued == runs
    stored = SyncRun.objects.filter(scope=SyncRun.Scope.CALENDAR, params__scheduled=True)
    assert stored.count() == len(runs) and all(r.status == SyncRun.Status.PENDING for r in stored)


def test_current_plan_cards_and_protocols_only_where_supported(queued):
    runs = _plan("current", queued)
    by_source = {(r.source.code, r.scope): r.params for r in runs}
    assert by_source[("fgsspb", SyncRun.Scope.COMPETITIONS)] == {"days": 14, "scheduled": True}
    assert by_source[("fgsspb", SyncRun.Scope.PROTOCOLS)] == {"days": 14, "all": True, "scheduled": True}
    assert not any(code == "ski47" for code, _ in by_source)  # у ski47 нет карточек и протоколов


def test_skips_blocked_inactive_and_busy_sources(queued):
    fgs = FedSource.objects.get(code="fgsspb")
    fgs.blocked_until = timezone.now() + timedelta(hours=1)
    fgs.save()
    FedSource.objects.filter(code="ski47").update(is_active=False)
    assert _plan("calendar", queued) == []

    fgs.blocked_until = timezone.now() - timedelta(minutes=1)
    fgs.save()
    sync.start_run(fgs, SyncRun.Scope.PROTOCOLS)  # уже в очереди
    assert _plan("calendar", queued) == []

    SyncRun.objects.update(created_at=timezone.now() - timedelta(hours=7))  # зависший старый — не мешает
    assert [r.source.code for r in _plan("calendar", queued)] == ["fgsspb"]


def test_flag_off_creates_nothing(settings, queued):
    settings.FEDERATIONS_SYNC_SCHEDULE_ENABLED = False
    assert _plan("calendar", queued) == [] and not SyncRun.objects.exists()


def test_unknown_plan_rejected(queued):
    with pytest.raises(ValueError):
        _plan("everything", queued)


def test_task_enqueues_real_runs(settings):
    from federations import tasks

    settings.CELERY_TASK_ALWAYS_EAGER = False
    calls = []
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(tasks.sync_run_task, "delay", lambda pk: calls.append(pk) or type("R", (), {"id": f"t{pk}"})())
        tasks.scheduled_sync_task.run("calendar")
    runs = SyncRun.objects.filter(params__scheduled=True)
    assert sorted(calls) == sorted(runs.values_list("pk", flat=True)) and all(r.task_id for r in runs)


def test_current_window_limits_cards_to_recent_starts(factory):  # noqa: F811
    fgs = FedSource.objects.get(code="fgsspb")
    sync.execute_run(sync.start_run(fgs, SyncRun.Scope.CALENDAR).pk, client_factory=factory)
    today = timezone.localdate()
    competitions = list(Competition.objects.filter(source=fgs, season="2026-2027").order_by("external_id"))
    shifts = [-3, -30, 0, 5]  # 9101 недавно, 9102 давно, 9103 сегодня, 9104 ещё не скоро
    for competition, shift in zip(competitions, shifts, strict=True):
        competition.date_start = today + timedelta(days=shift)
        competition.save(update_fields=["date_start"])
    run = sync.start_run(fgs, SyncRun.Scope.COMPETITIONS, params={"days": 14})
    run = sync.execute_run(run.pk, client_factory=factory)
    assert run.status == SyncRun.Status.SUCCESS
    assert run.counters["pages_fetched"] == 2


def test_prod_beat_has_schedule_and_flag_removes_it():
    root = Path(__file__).resolve().parents[2]
    code = (
        "import json, config.settings as s; "
        "print(json.dumps({k: [v['task'], list(v.get('args', ()))] for k, v in s.CELERY_BEAT_SCHEDULE.items() "
        "if k.startswith('federations-')}))"
    )
    base = {
        "PATH": os.environ.get("PATH", ""),
        "ENV_FILE": "",
        "SECRET_KEY": "x",
        "SITE_BASE_URL": "https://example.org",
        "LOG_DIR": str(root / "logs"),
    }

    def beat(**extra):
        out = subprocess.run(
            [sys.executable, "-c", code], cwd=root, env={**base, **extra}, capture_output=True, text=True, check=True
        )
        return json.loads(out.stdout.strip().splitlines()[-1])

    assert beat() == {
        "federations-calendar": ["federations.scheduled_sync", ["calendar"]],
        "federations-current": ["federations.scheduled_sync", ["current"]],
        "federations-athletes": ["federations.scheduled_sync", ["athletes"]],
    }
    assert beat(FEDERATIONS_SYNC_SCHEDULE_ENABLED="False") == {}
    assert beat(STAGING_MODE="True") == {}
