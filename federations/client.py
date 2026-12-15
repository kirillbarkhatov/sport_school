"""HTTP-клиент для сайтов федераций (C2, ADR-0002, решение BL-16).

Правила вежливого сбора:
- только GET и только разрешённые домены и разделы источника; robots.txt соблюдается;
- один запрос за раз на домен (блокировка на домен в процессе; очередь Celery `federations` — один воркер);
- пауза 2–5 с между запросами к одному домену;
- повторы с экспоненциальной паузой на сетевые ошибки и 5xx, `Retry-After` уважается;
- условные запросы (ETag / Last-Modified) — 304 не скачивает страницу заново;
- 403, 429 и страница с CAPTCHA — сбор останавливается (`SourceBlocked`), без повторов.

Клиент не знает о моделях: получает настройки источника (`SourceRules`), отдаёт `FetchResult`.
"""

from __future__ import annotations

import random
import re
import threading
import time
import urllib.robotparser
from collections.abc import Callable
from dataclasses import dataclass, field
from email.utils import parsedate_to_datetime
from urllib.parse import urljoin, urlsplit

import httpx

DEFAULT_USER_AGENT = "sport-school-federations-sync/1.0"
MAX_RETRY_AFTER = 120.0  # с: дольше не ждём, считаем попытку неудачной
MAX_REDIRECTS = 5
REDIRECT_CODES = (301, 302, 303, 307, 308)

CAPTCHA_MARKERS = re.compile(
    r"g-recaptcha|h-captcha|hcaptcha|cf-challenge|cf_chl_|smartcaptcha|captcha-form|"
    r"подтвердите,?\s+что\s+вы\s+не\s+робот|i'?m not a robot",
    re.IGNORECASE,
)


class FetchError(Exception):
    """Страницу не удалось получить (после повторов)."""


class NotAllowed(FetchError):
    """URL вне разрешённых доменов и разделов или закрыт robots.txt — запрос не отправлялся."""


class SourceBlocked(FetchError):
    """Сайт ответил 403/429 или показал CAPTCHA: сбор по источнику надо остановить."""

    def __init__(self, reason: str, *, url: str, retry_after: float | None = None):
        super().__init__(f"{reason}: {url}")
        self.reason = reason
        self.url = url
        self.retry_after = retry_after


@dataclass(frozen=True)
class SourceRules:
    base_url: str
    allowed_domains: tuple[str, ...]
    allowed_paths: tuple[str, ...] = ()
    min_delay: float = 2.0
    max_delay: float = 5.0

    @classmethod
    def from_source(cls, source) -> SourceRules:
        return cls(
            base_url=source.base_url,
            allowed_domains=tuple(d.lower() for d in source.allowed_domains),
            allowed_paths=tuple(source.allowed_paths or ()),
            min_delay=source.min_delay,
            max_delay=source.max_delay,
        )


@dataclass
class FetchResult:
    url: str
    status_code: int
    text: str = ""
    etag: str = ""
    last_modified: str = ""
    not_modified: bool = False


@dataclass
class _DomainState:
    lock: threading.Lock = field(default_factory=threading.Lock)
    last_request: float | None = None


_DOMAINS: dict[str, _DomainState] = {}
_DOMAINS_LOCK = threading.Lock()


def _domain_state(host: str) -> _DomainState:
    with _DOMAINS_LOCK:
        return _DOMAINS.setdefault(host, _DomainState())


def parse_retry_after(value: str | None, now: Callable[[], float] = time.time) -> float | None:
    """Retry-After: секунды или HTTP-дата → секунды ожидания."""
    if not value:
        return None
    value = value.strip()
    if value.isdigit():
        return float(value)
    try:
        return max(0.0, parsedate_to_datetime(value).timestamp() - now())
    except TypeError, ValueError:
        return None


def looks_like_captcha(text: str) -> bool:
    return bool(CAPTCHA_MARKERS.search(text[:200_000]))


class FedClient:
    def __init__(
        self,
        rules: SourceRules,
        *,
        transport: httpx.BaseTransport | None = None,
        user_agent: str = DEFAULT_USER_AGENT,
        timeout: float = 20.0,
        max_retries: int = 3,
        backoff_base: float = 5.0,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        jitter: Callable[[float, float], float] = random.uniform,
    ):
        self.rules = rules
        self.max_retries = max_retries
        self.backoff_base = backoff_base
        self._sleep = sleep
        self._clock = clock
        self._jitter = jitter
        self._robots: dict[str, urllib.robotparser.RobotFileParser] = {}
        self._http = httpx.Client(
            transport=transport,
            timeout=timeout,
            follow_redirects=False,
            headers={"User-Agent": user_agent, "Accept": "text/html,application/xhtml+xml"},
        )
        self.requests_made = 0

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> FedClient:
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # --- Разрешения -----------------------------------------------------------------------------

    def check_allowed(self, url: str) -> None:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
        if parts.scheme not in ("http", "https") or host not in self.rules.allowed_domains:
            raise NotAllowed(f"домен не разрешён: {url}")
        path = parts.path or "/"
        if self.rules.allowed_paths and not any(path.startswith(p) for p in self.rules.allowed_paths):
            raise NotAllowed(f"раздел не разрешён: {url}")
        if not self._robots_for(parts.scheme, host).can_fetch(self._http.headers["User-Agent"], url):
            raise NotAllowed(f"закрыто robots.txt: {url}")

    def _robots_for(self, scheme: str, host: str) -> urllib.robotparser.RobotFileParser:
        key = f"{scheme}://{host}"
        parser = self._robots.get(key)
        if parser is None:
            parser = urllib.robotparser.RobotFileParser()
            try:
                response = self._request(f"{key}/robots.txt", {})
            except httpx.TransportError as exc:
                raise FetchError(f"robots.txt недоступен: {key}: {exc!r}") from exc
            if response.status_code in (401, 403):
                parser.disallow_all = True
            elif response.status_code >= 400:
                parser.allow_all = True  # robots.txt нет — ограничений нет (RFC 9309)
            else:
                parser.parse(response.text.splitlines())
            self._robots[key] = parser
        return parser

    # --- Запросы --------------------------------------------------------------------------------

    def fetch(self, url: str, *, etag: str = "", last_modified: str = "") -> FetchResult:
        """GET с условными заголовками. Редиректы — только внутри разрешённых адресов."""
        headers = {}
        if etag:
            headers["If-None-Match"] = etag
        if last_modified:
            headers["If-Modified-Since"] = last_modified

        current = url
        for _ in range(MAX_REDIRECTS + 1):
            self.check_allowed(current)
            response = self._request_with_retries(current, headers)
            if response.status_code in REDIRECT_CODES and response.headers.get("location"):
                current = urljoin(current, response.headers.get("location", ""))
                continue
            return self._result(current, response)
        raise FetchError(f"слишком много перенаправлений: {url}")

    def _result(self, url: str, response: httpx.Response) -> FetchResult:
        status = response.status_code
        if status == 304:
            return FetchResult(url=url, status_code=304, not_modified=True)
        if status == 403:
            raise SourceBlocked("403 Forbidden", url=url)
        if status == 429:
            raise SourceBlocked(
                "429 Too Many Requests", url=url, retry_after=parse_retry_after(response.headers.get("retry-after"))
            )
        text = response.text
        if looks_like_captcha(text):
            raise SourceBlocked("CAPTCHA", url=url)
        if status >= 400:
            raise FetchError(f"HTTP {status}: {url}")
        return FetchResult(
            url=url,
            status_code=status,
            text=text,
            etag=response.headers.get("etag", ""),
            last_modified=response.headers.get("last-modified", ""),
        )

    def _request_with_retries(self, url: str, headers: dict) -> httpx.Response:
        attempt = 0
        while True:
            try:
                response = self._request(url, headers)
            except httpx.TransportError as exc:
                if attempt >= self.max_retries:
                    raise FetchError(f"сеть: {exc!r}: {url}") from exc
                self._sleep(self._backoff(attempt))
                attempt += 1
                continue
            if response.status_code >= 500 and attempt < self.max_retries:
                wait = parse_retry_after(response.headers.get("retry-after"))
                if wait is not None and wait > MAX_RETRY_AFTER:
                    return response
                self._sleep(wait if wait is not None else self._backoff(attempt))
                attempt += 1
                continue
            return response

    def _backoff(self, attempt: int) -> float:
        return self.backoff_base * (2**attempt) + self._jitter(0, 1)

    def _request(self, url: str, headers: dict) -> httpx.Response:
        """Один GET с паузой от предыдущего запроса к тому же домену."""
        state = _domain_state((urlsplit(url).hostname or "").lower())
        with state.lock:
            if state.last_request is not None:
                delay = self._jitter(self.rules.min_delay, self.rules.max_delay)
                remaining = delay - (self._clock() - state.last_request)
                if remaining > 0:
                    self._sleep(remaining)
            try:
                self.requests_made += 1
                return self._http.get(url, headers=headers)
            finally:
                state.last_request = self._clock()
