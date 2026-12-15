"""Запуск сбора с сайтов федераций (C7): загрузка → `FedPage` → разбор → импорт, ход и ошибки — в `SyncRun`.

Области (`SyncRun.Scope`):
- calendar — страница календаря источника;
- competitions — карточки соревнований (fgsspb), ссылки — из календаря, сохранённого в базе;
- protocols — протоколы по ссылкам из карточек; по умолчанию только ещё не разобранные;
- reparse — разбор сохранённого HTML без обращения к сайту (после исправления парсера);
- athletes — каталог спортсменов (fgsspb, C8): страницы каталога по ссылке «След.», затем связь строк протоколов
  по кодам; с `cards` — ещё карточки спортсменов (не больше `limit`) и связь по протоколам из карточки.

Параметр `days` у competitions и protocols — только «текущие старты»: начало не раньше `days` дней назад и
не позже завтрашнего дня. Так их собирает расписание (C9, `federations/schedule.py`).

Правила сайта соблюдает клиент (`client.py`). На 403/429/CAPTCHA источник помечается остановленным
до `blocked_until`, запуск — `stopped`; новые запуски по источнику не начинаются, пока блокировка не истекла.
Ошибка разбора одной страницы не останавливает запуск: она пишется в `FedPage.parse_error` и в журнал.
"""

from __future__ import annotations

import logging
import traceback
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from urllib.parse import urljoin

from django.db.models import Q
from django.utils import timezone

from federations import importer
from federations.client import FedClient, FetchError, FetchResult, NotAllowed, SourceBlocked, SourceRules
from federations.models import Competition, FedPage, FedSource, Protocol, SyncRun
from federations.parsers import fgsspb, ski47
from federations.parsers.base import ParseError

logger = logging.getLogger(__name__)

DEFAULT_BLOCK = timedelta(hours=6)
MAX_CONSECUTIVE_ERRORS = 3


@dataclass(frozen=True)
class Adapter:
    calendar_path: str
    parse_calendar: Callable
    parse_card: Callable | None = None
    parse_protocol: Callable | None = None
    athletes_path: str = ""
    parse_athlete_list: Callable | None = None
    parse_athlete: Callable | None = None


MAX_ATHLETE_PAGES = 200  # предохранитель от зацикленной пагинации


ADAPTERS = {
    "fgsspb": Adapter(
        calendar_path="/kalendar-i-rezultaty/",
        parse_calendar=fgsspb.parse_calendar,
        parse_card=fgsspb.parse_card,
        parse_protocol=fgsspb.parse_protocol,
        athletes_path="/sportsmeny/",
        parse_athlete_list=fgsspb.parse_athlete_list,
        parse_athlete=fgsspb.parse_athlete,
    ),
    "ski47": Adapter(calendar_path="/календарь/", parse_calendar=ski47.parse_calendar),
}


class SyncNotSupported(Exception):
    pass


class Runner:
    def __init__(self, run: SyncRun, *, client_factory: Callable[[SourceRules], FedClient] | None = None):
        self.run = run
        self.source: FedSource = run.source
        self.adapter = ADAPTERS.get(self.source.code)
        self.counters: Counter = Counter()
        self.lines: list[str] = []
        self._client_factory = client_factory or (lambda rules: FedClient(rules))
        self._client: FedClient | None = None
        self._consecutive_errors = 0

    # --- журнал и счётчики ---------------------------------------------------------------------

    def note(self, message: str) -> None:
        stamp = timezone.localtime().strftime("%H:%M:%S")
        self.lines.append(f"{stamp} {message}")
        logger.info("federations sync #%s: %s", self.run.pk, message)

    def _save_progress(self, **extra) -> None:
        self.run.counters = dict(self.counters)
        self.run.log = "\n".join(self.lines[-500:])
        for name, value in extra.items():
            setattr(self.run, name, value)
        self.run.save(update_fields=["counters", "log", *extra])

    def _add_stats(self, stats: importer.ImportStats) -> None:
        for name, value in stats.as_dict().items():
            self.counters[name] += value
        for warning in stats.warnings:
            self.note(f"предупреждение: {warning}")

    # --- загрузка -------------------------------------------------------------------------------

    @property
    def client(self) -> FedClient:
        if self._client is None:
            self._client = self._client_factory(SourceRules.from_source(self.source))
        return self._client

    def fetch_page(self, url: str, kind: str) -> tuple[FedPage, bool]:
        """Страница из сети с условными заголовками. Возвращает (страница, изменилась ли)."""
        page = FedPage.objects.filter(source=self.source, url=url).first() or FedPage(
            source=self.source, url=url, kind=kind
        )
        result: FetchResult = self.client.fetch(url, etag=page.etag, last_modified=page.last_modified)
        now = timezone.now()
        page.fetched_at = now
        page.status_code = result.status_code
        if result.not_modified and page.pk:
            self.counters["pages_not_modified"] += 1
            page.save(update_fields=["fetched_at", "status_code"])
            return page, False
        changed = page.set_html(result.text)
        page.etag, page.last_modified, page.kind = result.etag, result.last_modified, kind
        if changed:
            page.changed_at = now
        page.save()
        self.counters["pages_fetched"] += 1
        return page, changed

    def try_fetch(self, url: str, kind: str) -> tuple[FedPage | None, bool]:
        """Как fetch_page, но ошибка одной страницы (404, сеть после повторов) не обрывает запуск.

        Сохранённые данные этой страницы не трогаются. Три ошибки подряд — сайт, видимо, недоступен: стоп.
        Ограничение доступа (403/429/CAPTCHA) пробрасывается — сбор по источнику останавливается.
        """
        try:
            result = self.fetch_page(url, kind)
        except SourceBlocked:
            raise
        except FetchError as exc:
            self.counters["fetch_errors"] += 1
            self._consecutive_errors += 1
            self.note(f"страница недоступна, данные не тронуты: {exc}")
            if self._consecutive_errors >= MAX_CONSECUTIVE_ERRORS:
                raise FetchError(f"{MAX_CONSECUTIVE_ERRORS} страницы подряд недоступны, запуск прерван") from exc
            return None, False
        self._consecutive_errors = 0
        return result

    def _parsed(self, page: FedPage, parse: Callable, *args):
        try:
            value = parse(page.get_html(), page.url, *args)
        except ParseError as exc:
            page.parse_error = str(exc)[:2000]
            page.save(update_fields=["parse_error"])
            self.counters["parse_errors"] += 1
            self.note(f"ошибка разбора {page.url}: {exc}")
            return None
        page.parse_error = ""
        page.parsed_at = timezone.now()
        page.save(update_fields=["parse_error", "parsed_at"])
        return value

    # --- области --------------------------------------------------------------------------------

    def scope_calendar(self) -> None:
        url = urljoin(self.source.base_url, self.adapter.calendar_path)
        page, changed = self.fetch_page(url, FedPage.Kind.CALENDAR)
        if not changed and not self.run.params.get("force"):
            self.note("календарь не изменился")
            return
        self.import_calendar_page(page)

    def import_calendar_page(self, page: FedPage) -> None:
        result = self._parsed(page, self.adapter.parse_calendar)
        if result is None:
            return
        for warning in result.warnings:
            self.note(f"предупреждение: {warning}")
        self.counters["items_found"] += len(result.items)
        self.note(f"календарь: {len(result.items)} соревнований")
        if not self.run.dry_run:
            self._add_stats(importer.import_calendar(self.source, result.items))

    def _limit(self) -> int | None:
        limit = self.run.params.get("limit")
        return int(limit) if limit else None

    def _current_window(self, queryset, prefix: str = ""):
        days = self.run.params.get("days")
        if not days:
            return queryset
        today = timezone.localdate()
        return queryset.filter(
            **{
                f"{prefix}date_start__gte": today - timedelta(days=int(days)),
                f"{prefix}date_start__lte": today + timedelta(days=1),
            }
        )

    def scope_competitions(self) -> None:
        if self.adapter.parse_card is None:
            raise SyncNotSupported(f"У источника {self.source.code} нет карточек соревнований")
        queryset = Competition.objects.filter(source=self.source).exclude(url="").order_by("-date_start")
        if season := self.run.params.get("season"):
            queryset = queryset.filter(season=season)
        queryset = self._current_window(queryset)
        for competition in queryset[: self._limit()]:
            page, changed = self.try_fetch(competition.url, FedPage.Kind.COMPETITION)
            if page and (changed or self.run.params.get("force")):
                self.import_card_page(page)

    def import_card_page(self, page: FedPage) -> None:
        card = self._parsed(page, self.adapter.parse_card)
        if card is None:
            return
        self.counters["items_found"] += len(card.protocols)
        if not self.run.dry_run:
            self._add_stats(importer.import_card(self.source, card))

    def scope_protocols(self) -> None:
        if self.adapter.parse_protocol is None:
            raise SyncNotSupported(f"У источника {self.source.code} нет протоколов")
        queryset = Protocol.objects.filter(source=self.source).exclude(url="").select_related("competition")
        if not self.run.params.get("all"):
            queryset = queryset.filter(version=0)
        if season := self.run.params.get("season"):
            queryset = queryset.filter(competition__season=season)
        queryset = self._current_window(queryset, "competition__")
        for protocol in queryset.order_by("-competition__date_start", "external_id")[: self._limit()]:
            page, changed = self.try_fetch(protocol.url, FedPage.Kind.PROTOCOL)
            if page and (changed or protocol.version == 0 or self.run.params.get("force")):
                self.import_protocol_page(page)

    def import_protocol_page(self, page: FedPage) -> None:
        result = self._parsed(page, self.adapter.parse_protocol)
        if result is None:
            return
        for warning in result.warnings:
            self.note(f"предупреждение {page.url}: {warning}")
        for data in result.items:
            self.counters["rows_found"] += len(data.rows)
            if self.run.dry_run:
                continue
            try:
                self._add_stats(importer.import_protocol(self.source, data, page=page))
            except importer.ImportProblem as exc:
                self.counters["import_errors"] += 1
                self.note(str(exc))

    def scope_athletes(self) -> None:
        if self.adapter.parse_athlete_list is None:
            raise SyncNotSupported(f"У источника {self.source.code} нет каталога спортсменов")
        url, seen, found = urljoin(self.source.base_url, self.adapter.athletes_path), set(), []
        while url and url not in seen and len(seen) < MAX_ATHLETE_PAGES:
            seen.add(url)
            page, _changed = self.fetch_page(url, FedPage.Kind.ATHLETE_LIST)
            listing = self._parsed(page, self.adapter.parse_athlete_list)
            if listing is None:
                break
            self.counters["items_found"] += len(listing.athletes)
            found.extend(listing.athletes)
            if not self.run.dry_run:
                self._add_stats(importer.import_athletes(self.source, listing.athletes))
            url = listing.next_url
        self.note(f"каталог: {len(seen)} стр., {len(found)} спортсменов")
        if self.run.params.get("cards") and self.adapter.parse_athlete:
            for record in found[: self._limit()]:
                page, changed = self.try_fetch(record.profile_url, FedPage.Kind.ATHLETE)
                if page:
                    self.import_athlete_page(page)
        if not self.run.dry_run:
            self._add_stats(importer.link_by_identifiers(self.source))

    def import_athlete_page(self, page: FedPage) -> None:
        card = self._parsed(page, self.adapter.parse_athlete)
        if card is not None and not self.run.dry_run:
            self._add_stats(importer.import_athlete_card(self.source, card))

    def scope_reparse(self) -> None:
        """Разбор сохранённого HTML без сети; kinds — какие страницы (по умолчанию все)."""
        handlers = {
            FedPage.Kind.CALENDAR: self.import_calendar_page,
            FedPage.Kind.COMPETITION: self.import_card_page if self.adapter.parse_card else None,
            FedPage.Kind.PROTOCOL: self.import_protocol_page if self.adapter.parse_protocol else None,
            FedPage.Kind.ATHLETE: self.import_athlete_page if self.adapter.parse_athlete else None,
        }
        kinds = self.run.params.get("kinds") or [k for k, h in handlers.items() if h]
        pages = FedPage.objects.filter(source=self.source, kind__in=kinds).exclude(html_gz=None)
        if self.run.params.get("errors_only"):
            pages = pages.exclude(parse_error="")
        order = {
            FedPage.Kind.CALENDAR: 0,
            FedPage.Kind.COMPETITION: 1,
            FedPage.Kind.PROTOCOL: 2,
            FedPage.Kind.ATHLETE: 3,
        }
        for page in sorted(pages[: self._limit()], key=lambda p: (order.get(p.kind, 9), p.pk)):
            handler = handlers.get(page.kind)
            if handler:
                self.counters["pages_reparsed"] += 1
                handler(page)

    # --- запуск ---------------------------------------------------------------------------------

    def execute(self) -> SyncRun:
        run = self.run
        if self.adapter is None:
            return self._finish(SyncRun.Status.FAILED, f"Нет адаптера для источника {self.source.code}")
        if not self.source.is_active:
            return self._finish(SyncRun.Status.FAILED, "Сбор по источнику выключен")
        if (
            run.scope != SyncRun.Scope.REPARSE
            and self.source.blocked_until
            and self.source.blocked_until > timezone.now()
        ):
            return self._finish(
                SyncRun.Status.STOPPED,
                f"Источник остановлен до {timezone.localtime(self.source.blocked_until):%d.%m %H:%M}: "
                f"{self.source.blocked_reason}",
            )
        self._save_progress(status=SyncRun.Status.RUNNING, started_at=timezone.now())
        self.note(f"старт: {run.get_scope_display()}{' (без записи в базу)' if run.dry_run else ''}")
        try:
            handler = getattr(self, f"scope_{run.scope}", None)
            if handler is None:
                raise SyncNotSupported(f"Область {run.scope} не поддерживается")
            handler()
        except SourceBlocked as exc:
            until = timezone.now() + (timedelta(seconds=exc.retry_after) if exc.retry_after else DEFAULT_BLOCK)
            FedSource.objects.filter(pk=self.source.pk).update(blocked_until=until, blocked_reason=str(exc)[:255])
            self.note(f"сайт ограничил доступ, сбор остановлен: {exc}")
            return self._finish(SyncRun.Status.STOPPED, str(exc))
        except (SyncNotSupported, NotAllowed) as exc:
            return self._finish(SyncRun.Status.FAILED, str(exc))
        except FetchError as exc:
            self.note(f"сеть: {exc}")
            return self._finish(SyncRun.Status.FAILED, str(exc))
        except Exception as exc:  # noqa: BLE001 — запуск должен закончиться записью об ошибке, а не висеть «Идёт»
            logger.exception("federations sync #%s failed", run.pk)
            return self._finish(SyncRun.Status.FAILED, f"{exc!r}\n{traceback.format_exc(limit=5)}")
        finally:
            if self._client is not None:
                self._client.close()
        errors = self.counters["parse_errors"] + self.counters["import_errors"] + self.counters["fetch_errors"]
        return self._finish(SyncRun.Status.PARTIAL if errors else SyncRun.Status.SUCCESS, "")

    def _finish(self, status: str, error: str) -> SyncRun:
        if error:
            self.note(f"ошибка: {error.splitlines()[0]}")
        self.note(f"итог: {dict(self.counters)}")
        self._save_progress(status=status, error=error[:5000], finished_at=timezone.now())
        return self.run


def start_run(
    source: FedSource,
    scope: str,
    *,
    params: dict | None = None,
    dry_run: bool = False,
    retry_of: SyncRun | None = None,
) -> SyncRun:
    return SyncRun.objects.create(source=source, scope=scope, params=params or {}, dry_run=dry_run, retry_of=retry_of)


def active_run_exists(source: FedSource, *, exclude_pk: int | None = None) -> bool:
    """Идёт ли уже запуск по источнику (один поток на домен). Зависший дольше 6 ч не считается."""
    recent = timezone.now() - timedelta(hours=6)
    queryset = SyncRun.objects.filter(source=source, status=SyncRun.Status.RUNNING).filter(
        Q(started_at__gte=recent) | Q(started_at__isnull=True)
    )
    if exclude_pk:
        queryset = queryset.exclude(pk=exclude_pk)
    return queryset.exists()


def execute_run(run_id: int, *, client_factory=None) -> SyncRun:
    run = SyncRun.objects.select_related("source").get(pk=run_id)
    if run.status not in (SyncRun.Status.PENDING,):
        logger.info("federations sync #%s: уже %s, повтор не нужен", run.pk, run.status)
        return run
    if active_run_exists(run.source, exclude_pk=run.pk):
        run.status = SyncRun.Status.FAILED
        run.error = "По источнику уже идёт другой запуск — один поток на сайт"
        run.finished_at = timezone.now()
        run.save(update_fields=["status", "error", "finished_at"])
        return run
    return Runner(run, client_factory=client_factory).execute()


def retry(run: SyncRun) -> SyncRun:
    return start_run(run.source, run.scope, params=run.params, dry_run=run.dry_run, retry_of=run)
