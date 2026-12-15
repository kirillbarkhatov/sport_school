"""C2: HTTP-клиент федераций на заглушке сервера — без сети."""

import httpx
import pytest

from federations import client as fc
from federations.client import FedClient, FetchError, NotAllowed, SourceBlocked, SourceRules

ROBOTS = "User-agent: *\nDisallow: /wp-admin/\nDisallow: /bitrix/\n"
RULES = SourceRules(base_url="https://fed.example/", allowed_domains=("fed.example", "www.fed.example"))


class FakeTime:
    def __init__(self):
        self.now = 1000.0
        self.sleeps: list[float] = []

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


@pytest.fixture(autouse=True)
def _reset_domains():
    fc._DOMAINS.clear()
    yield
    fc._DOMAINS.clear()


def make_client(handler, rules=RULES, **kw):
    t = FakeTime()
    log: list[httpx.Request] = []

    def wrapped(request: httpx.Request) -> httpx.Response:
        log.append(request)
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text=ROBOTS)
        return handler(request)

    c = FedClient(
        rules,
        transport=httpx.MockTransport(wrapped),
        sleep=t.sleep,
        clock=t.clock,
        jitter=lambda a, b: a,  # детерминированно: нижняя граница
        **kw,
    )
    return c, t, log


def test_ok_and_conditional_get():
    def handler(request):
        if request.headers.get("if-none-match") == '"v1"':
            return httpx.Response(304)
        return httpx.Response(200, text="<html>Календарь</html>", headers={"ETag": '"v1"', "Last-Modified": "x"})

    c, _, log = make_client(handler)
    first = c.fetch("https://fed.example/calendar/")
    assert (first.status_code, first.etag, first.text) == (200, '"v1"', "<html>Календарь</html>")
    second = c.fetch("https://fed.example/calendar/", etag=first.etag, last_modified=first.last_modified)
    assert second.not_modified and second.text == ""
    assert log[-1].headers["if-modified-since"] == "x"


def test_pause_between_requests_to_same_domain():
    c, t, _ = make_client(lambda r: httpx.Response(200, text="ok"))
    c.fetch("https://fed.example/a/")
    c.fetch("https://fed.example/b/")
    # robots.txt, /a/, /b/ — перед каждым следующим запросом пауза ≥ min_delay (2 с)
    assert t.sleeps == [2.0, 2.0]


def test_foreign_domain_and_robots_blocked_without_request():
    c, _, log = make_client(lambda r: httpx.Response(200, text="ok"))
    with pytest.raises(NotAllowed):
        c.fetch("https://other.example/")
    assert log == []
    with pytest.raises(NotAllowed):
        c.fetch("https://fed.example/wp-admin/")
    assert [r.url.path for r in log] == ["/robots.txt"]


def test_allowed_paths_restrict_sections():
    rules = SourceRules(base_url=RULES.base_url, allowed_domains=RULES.allowed_domains, allowed_paths=("/calendar/",))
    c, _, _ = make_client(lambda r: httpx.Response(200, text="ok"), rules=rules)
    assert c.fetch("https://fed.example/calendar/2026/").status_code == 200
    with pytest.raises(NotAllowed):
        c.fetch("https://fed.example/athletes/")


@pytest.mark.parametrize(
    ("response", "reason"),
    [
        (httpx.Response(403), "403 Forbidden"),
        (httpx.Response(429, headers={"Retry-After": "600"}), "429 Too Many Requests"),
        (httpx.Response(200, text='<div class="g-recaptcha"></div>'), "CAPTCHA"),
        (httpx.Response(200, text="Подтвердите, что вы не робот"), "CAPTCHA"),
    ],
)
def test_stop_on_block_without_retries(response, reason):
    calls = []

    def handler(request):
        calls.append(request)
        return response

    c, _, _ = make_client(handler)
    with pytest.raises(SourceBlocked) as exc:
        c.fetch("https://fed.example/p/")
    assert exc.value.reason == reason
    assert len(calls) == 1
    if reason.startswith("429"):
        assert exc.value.retry_after == 600.0


def test_retry_5xx_with_backoff_then_ok():
    answers = iter([httpx.Response(502), httpx.Response(503, headers={"Retry-After": "7"}), httpx.Response(200)])
    c, t, _ = make_client(lambda r: next(answers), backoff_base=5.0)
    assert c.fetch("https://fed.example/p/").status_code == 200
    # robots→/p/ пауза 2; backoff 5·2⁰; Retry-After 7 (поглощает паузу домена)
    assert t.sleeps[:3] == [2.0, 5.0, 7.0]


def test_network_errors_give_up_after_retries():
    def handler(request):
        raise httpx.ConnectError("down", request=request)

    calls = []

    def counting(request):
        calls.append(request)
        return handler(request)

    c, t, _ = make_client(counting, max_retries=2, backoff_base=10.0)
    with pytest.raises(FetchError):
        c.fetch("https://fed.example/p/")
    assert len(calls) == 3  # первая попытка + 2 повтора
    assert [s for s in t.sleeps if s >= 10] == [10.0, 20.0]  # экспоненциальная пауза


def test_redirects_only_inside_allowed_domains():
    def handler(request):
        if request.url.path == "/old/":
            return httpx.Response(301, headers={"Location": "https://www.fed.example/new/"})
        if request.url.path == "/new/":
            return httpx.Response(200, text="новая")
        if request.url.path == "/away/":
            return httpx.Response(302, headers={"Location": "https://evil.example/"})
        return httpx.Response(404)

    c, _, _ = make_client(handler)
    result = c.fetch("https://fed.example/old/")
    assert (result.url, result.text) == ("https://www.fed.example/new/", "новая")
    with pytest.raises(NotAllowed):
        c.fetch("https://fed.example/away/")


def test_rules_from_source_model(db):
    from federations.models import FedSource

    rules = SourceRules.from_source(FedSource.objects.get(code="ski47"))
    assert "ski47.ru" in rules.allowed_domains
    assert (rules.min_delay, rules.max_delay) == (2.0, 5.0)


def test_parse_retry_after_http_date():
    assert fc.parse_retry_after("Wed, 21 Oct 2015 07:28:10 GMT", now=lambda: 1445412480.0) == 10.0
    assert fc.parse_retry_after("garbage") is None
