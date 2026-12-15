"""C7: запуск сбора — календарь → карточки → протоколы, повторный запуск, разбор заново, остановки и ошибки."""

from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import httpx
import pytest
from django.contrib.admin.sites import site
from django.core.management import CommandError, call_command
from django.test import RequestFactory
from django.utils import timezone

from federations import sync
from federations.client import FedClient
from federations.models import Competition, FedPage, FedSource, Protocol, RaceResult, SyncRun

pytestmark = pytest.mark.django_db

SAMPLES = Path(__file__).parent / "samples"
ROBOTS = "User-agent: *\nDisallow: /kalendar-i-rezultaty/protokoli/\nAllow: /kalendar-i-rezultaty/protokoli/?pr_id=\n"


class FakeSite:
    """Синтетический fgsspb: образцы страниц, ETag у календаря, управляемые сбои."""

    def __init__(self):
        self.requests: list[str] = []
        self.missing: set[str] = set()
        self.status_for: dict[str, int] = {}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        full = path + (f"?{request.url.query.decode()}" if request.url.query else "")
        self.requests.append(full)
        for prefix, status in self.status_for.items():
            if full.startswith(prefix):
                return httpx.Response(status, text="blocked")
        if path == "/robots.txt":
            return httpx.Response(200, text=ROBOTS)
        if full in self.missing:
            return httpx.Response(404, text="not found")
        if path == "/kalendar-i-rezultaty/":
            if request.headers.get("if-none-match") == '"cal-1"':
                return httpx.Response(304)
            return httpx.Response(
                200, text=(SAMPLES / "fgsspb_calendar.html").read_text(), headers={"ETag": '"cal-1"'}
            )
        if path.startswith("/kalendar-i-rezultaty/protokoli/"):
            return httpx.Response(200, text=(SAMPLES / "fgsspb_protocol.html").read_text())
        if path.startswith("/kalendar-i-rezultaty/"):
            return httpx.Response(200, text=(SAMPLES / "fgsspb_card.html").read_text())
        return httpx.Response(404)


@pytest.fixture
def fake_site():
    return FakeSite()


@pytest.fixture
def factory(fake_site):
    def make(rules):
        return FedClient(rules, transport=httpx.MockTransport(fake_site), sleep=lambda s: None, jitter=lambda a, b: 0)

    return make


@pytest.fixture
def fgs():
    return FedSource.objects.get(code="fgsspb")


def _run(source, scope, factory, **kwargs):
    run = sync.start_run(source, scope, **kwargs)
    return sync.execute_run(run.pk, client_factory=factory)


def test_full_chain_calendar_cards_protocols(fgs, factory):
    run = _run(fgs, SyncRun.Scope.CALENDAR, factory)
    assert run.status == SyncRun.Status.SUCCESS
    assert run.counters["created"] == 5 and run.counters["pages_fetched"] == 1
    assert "календарь: 5 соревнований" in run.log
    assert FedPage.objects.get(source=fgs, kind=FedPage.Kind.CALENDAR).etag == '"cal-1"'

    cards = _run(fgs, SyncRun.Scope.COMPETITIONS, factory, params={"season": "2026-2027"})
    assert cards.status == SyncRun.Status.SUCCESS and cards.counters["pages_fetched"] == 4
    assert Protocol.objects.filter(competition__external_id="9101").count() == 4

    protocols = _run(fgs, SyncRun.Scope.PROTOCOLS, factory, params={"limit": 2})
    assert protocols.status == SyncRun.Status.SUCCESS
    assert protocols.counters["versions"] == 2 and protocols.counters["rows"] == 18
    assert RaceResult.objects.count() == 18
    assert Protocol.objects.filter(version=0).count() > 0  # лимит соблюдён, остальные ждут


def test_repeat_calendar_not_modified_no_changes(fgs, factory, fake_site):
    _run(fgs, SyncRun.Scope.CALENDAR, factory)
    again = _run(fgs, SyncRun.Scope.CALENDAR, factory)
    assert again.status == SyncRun.Status.SUCCESS
    assert again.counters == {"pages_not_modified": 1}
    assert "календарь не изменился" in again.log
    forced = _run(fgs, SyncRun.Scope.CALENDAR, factory, params={"force": True})
    assert forced.counters.get("unchanged") == 5 and not forced.counters.get("updated")


def test_reparse_from_saved_html_without_network(fgs, factory, fake_site):
    _run(fgs, SyncRun.Scope.CALENDAR, factory)
    Competition.objects.all().delete()
    requests_before = len(fake_site.requests)
    run = _run(fgs, SyncRun.Scope.REPARSE, factory)
    assert run.status == SyncRun.Status.SUCCESS and run.counters["pages_reparsed"] == 1
    assert Competition.objects.filter(source=fgs).count() == 5
    assert len(fake_site.requests) == requests_before  # ни одного запроса к сайту


def test_dry_run_writes_nothing(fgs, factory):
    run = _run(fgs, SyncRun.Scope.CALENDAR, factory, dry_run=True)
    assert run.status == SyncRun.Status.SUCCESS and run.counters["items_found"] == 5
    assert Competition.objects.count() == 0


def test_blocked_by_site_stops_and_marks_source(fgs, factory, fake_site):
    fake_site.status_for["/kalendar-i-rezultaty/"] = 429
    run = _run(fgs, SyncRun.Scope.CALENDAR, factory)
    assert run.status == SyncRun.Status.STOPPED and "429" in run.error
    fgs.refresh_from_db()
    assert fgs.blocked_until > timezone.now() and "429" in fgs.blocked_reason
    # пока блокировка действует, новый запуск не обращается к сайту
    fake_site.status_for.clear()
    requests_before = len(fake_site.requests)
    blocked = _run(fgs, SyncRun.Scope.CALENDAR, factory)
    assert blocked.status == SyncRun.Status.STOPPED and len(fake_site.requests) == requests_before


def test_single_missing_page_does_not_stop_run(fgs, factory, fake_site):
    _run(fgs, SyncRun.Scope.CALENDAR, factory)
    fake_site.missing.add("/kalendar-i-rezultaty/9102/")
    run = _run(fgs, SyncRun.Scope.COMPETITIONS, factory, params={"season": "2026-2027"})
    assert run.status == SyncRun.Status.PARTIAL
    assert run.counters["fetch_errors"] == 1 and run.counters["pages_fetched"] == 3
    assert Competition.objects.get(external_id="9102").title  # данные не тронуты


def test_three_missing_pages_in_a_row_abort(fgs, factory, fake_site):
    _run(fgs, SyncRun.Scope.CALENDAR, factory)
    fake_site.missing.update({f"/kalendar-i-rezultaty/{i}/" for i in (9101, 9102, 9103, 9104)})
    run = _run(fgs, SyncRun.Scope.COMPETITIONS, factory, params={"season": "2026-2027"})
    assert run.status == SyncRun.Status.FAILED and "подряд" in run.error


def test_parse_error_is_recorded_and_run_partial(fgs, factory, fake_site):
    with patch.object(FakeSite, "__call__", lambda self, request: httpx.Response(200, text="<html>пусто</html>")):
        run = _run(fgs, SyncRun.Scope.CALENDAR, factory)
    assert run.status == SyncRun.Status.PARTIAL and run.counters["parse_errors"] == 1
    assert FedPage.objects.get(kind=FedPage.Kind.CALENDAR).parse_error


def test_one_run_per_source_and_no_double_execution(fgs, factory):
    running = sync.start_run(fgs, SyncRun.Scope.CALENDAR)
    SyncRun.objects.filter(pk=running.pk).update(status=SyncRun.Status.RUNNING, started_at=timezone.now())
    second = _run(fgs, SyncRun.Scope.CALENDAR, factory)
    assert second.status == SyncRun.Status.FAILED and "уже идёт" in second.error
    # зависший больше 6 часов запуск не блокирует
    SyncRun.objects.filter(pk=running.pk).update(started_at=timezone.now() - timedelta(hours=7))
    assert _run(fgs, SyncRun.Scope.CALENDAR, factory).status == SyncRun.Status.SUCCESS
    # повторная доставка задачи (acks_late) не выполняет завершённый запуск снова
    done = SyncRun.objects.filter(status=SyncRun.Status.SUCCESS).first()
    assert sync.execute_run(done.pk, client_factory=factory).finished_at == done.finished_at


def test_unsupported_scopes(factory):
    ski = FedSource.objects.get(code="ski47")
    assert _run(ski, SyncRun.Scope.COMPETITIONS, factory).status == SyncRun.Status.FAILED
    assert "нет каталога спортсменов" in _run(ski, SyncRun.Scope.ATHLETES, factory).error


def test_management_command(fgs, factory):
    with patch("federations.sync.FedClient", side_effect=lambda rules: factory(rules)):
        call_command("sync_federations", "--source", "fgsspb", "--scope", "calendar", "--dry-run")
    run = SyncRun.objects.get()
    assert run.dry_run and run.status == SyncRun.Status.SUCCESS
    with pytest.raises(CommandError):
        call_command("sync_federations", "--source", "nope", "--scope", "calendar")
    with patch("federations.tasks.sync_run_task.delay") as delay:
        delay.return_value.id = "task-1"
        call_command("sync_federations", "--source", "fgsspb", "--scope", "protocols", "--limit", "5", "--async")
    queued = SyncRun.objects.latest("pk")
    assert queued.status == SyncRun.Status.PENDING and queued.params == {"limit": 5} and queued.task_id == "task-1"


def test_admin_actions_enqueue_runs(fgs):
    request = RequestFactory().post("/")
    request.user = SimpleNamespace(is_superuser=True, is_staff=True)
    source_admin = site._registry[FedSource]
    with patch("federations.tasks.sync_run_task.delay") as delay, patch.object(source_admin, "message_user"):
        delay.return_value.id = "t"
        source_admin.run_calendar(request, FedSource.objects.filter(pk=fgs.pk))
        run = SyncRun.objects.get()
        assert run.scope == SyncRun.Scope.CALENDAR and run.params == {"force": True}
        source_admin.run_protocols(request, FedSource.objects.filter(pk=fgs.pk))
        assert SyncRun.objects.count() == 2 and SyncRun.objects.latest("pk").params["season"]
        run_admin = site._registry[SyncRun]
        with patch.object(run_admin, "message_user"):
            run_admin.restart(request, SyncRun.objects.filter(pk=run.pk))
        retried = SyncRun.objects.latest("pk")
        assert retried.retry_of == run and retried.scope == run.scope
    assert delay.call_count == 3
    assert run_admin.has_add_permission(request) is False
