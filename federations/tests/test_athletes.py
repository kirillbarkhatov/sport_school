"""C8: каталог спортсменов fgsspb — разбор, пагинация по ссылкам, карточки, связь результатов (только однозначная)."""

from pathlib import Path

import pytest

from federations import importer, sync
from federations.models import AthleteIdentifier, ExternalAthlete, FedPage, FedSource, Protocol, RaceResult, SyncRun
from federations.parsers import fgsspb
from federations.parsers.base import ParseError
from federations.tests.test_sync import factory, fake_site  # noqa: F401 — фикстуры сайта из C7

SAMPLES = Path(__file__).parent / "samples"
BASE = "https://fgsspb.ru/sportsmeny/"


def _sample(name):
    return (SAMPLES / name).read_text()


# --- разбор ------------------------------------------------------------------------------------


def test_parse_list_page_rows_codes_and_next_link():
    page = fgsspb.parse_athlete_list(_sample("fgsspb_athletes_p1.html"), BASE)
    assert page.total == 5 and page.next_url == "https://fgsspb.ru/sportsmeny/?PAGEN_1=2"
    first, inactive, masters = page.athletes
    assert first.external_id == "9001" and first.profile_url == "https://fgsspb.ru/sportsmeny/9001/"
    assert (first.full_name, first.birth_year, first.gender, first.team, first.region) == (
        "Альфа Антон Тестович",
        2010,
        "M",
        "СШ Север",
        "СПБ",
    )
    assert first.identifiers == (("spb", "СПБ-00001"),)
    assert inactive.identifiers == (("spb", "СПБ-00002"),)  # неактивный код — всё равно код этого человека
    assert masters.identifiers == () and masters.gender == "F"  # «—» — кода нет
    assert all(a.external_id != "12345" for a in page.athletes)  # ссылки вне каталога не берутся


def test_parse_last_page_has_no_next_and_tolerates_empty_fields():
    page = fgsspb.parse_athlete_list(_sample("fgsspb_athletes_p2.html"), BASE + "?PAGEN_1=2")
    assert page.next_url == ""
    last = page.athletes[-1]
    assert last.birth_year is None and last.team == "" and last.identifiers == ()


def test_parse_list_without_catalog_is_error():
    with pytest.raises(ParseError):
        fgsspb.parse_athlete_list("<html><body><p>Сайт на обслуживании</p></body></html>", BASE)


def test_parse_card_minimal_fields_and_protocol_links():
    card = fgsspb.parse_athlete(_sample("fgsspb_athlete.html"), BASE + "9004/")
    athlete = card.athlete
    assert (athlete.external_id, athlete.full_name, athlete.birth_year, athlete.team) == (
        "9004",
        "Дельта Денис Тестович",
        2012,
        "СШ Юг",
    )
    assert athlete.identifiers == (("spb", "СПБ-00004"),)
    assert card.protocol_urls == (
        "https://fgsspb.ru/kalendar-i-rezultaty/protokoli/?pr_id=1901&compt=9101",
        "https://fgsspb.ru/kalendar-i-rezultaty/protokoli/?pr_id=1902&compt=9101",
    )
    assert "Санкт" not in repr(card)  # место жительства не извлекается


def test_parse_card_without_name_is_error():
    with pytest.raises(ParseError):
        fgsspb.parse_athlete("<html><body><main></main></body></html>", BASE + "1/")


# --- сбор и связь ------------------------------------------------------------------------------


class AthleteSite:
    """Сайт C7 плюс каталог из двух страниц и карточки спортсменов."""

    def __init__(self, base):
        self.base = base
        self.requests = base.requests

    def __call__(self, request):
        import httpx

        path, query = request.url.path, request.url.query.decode()
        if path == "/sportsmeny/":
            self.requests.append(path + (f"?{query}" if query else ""))
            name = "fgsspb_athletes_p2.html" if query == "PAGEN_1=2" else "fgsspb_athletes_p1.html"
            return httpx.Response(200, text=_sample(name))
        if path.startswith("/sportsmeny/"):
            self.requests.append(path)
            html = _sample("fgsspb_athlete.html")
            key = path.strip("/").split("/")[-1]
            if key != "9004":  # у остальных — своя карточка без кода и без общих протоколов
                html = html.replace("Дельта Денис Тестович", f"Тест {key}").replace("СПБ-00004", "—")
                html = html.replace("pr_id=19", "pr_id=59")
            return httpx.Response(200, text=html)
        return self.base(request)


@pytest.fixture
def site_factory(fake_site):  # noqa: F811
    import httpx

    from federations.client import FedClient

    site = AthleteSite(fake_site)

    def make(rules):
        return FedClient(rules, transport=httpx.MockTransport(site), sleep=lambda s: None, jitter=lambda a, b: 0)

    make.site = site
    return make


def _run(scope, client_factory, **params):
    fgs = FedSource.objects.get(code="fgsspb")
    return sync.execute_run(sync.start_run(fgs, scope, params=params).pk, client_factory=client_factory)


def _load_protocols(client_factory):
    _run(SyncRun.Scope.CALENDAR, client_factory)
    _run(SyncRun.Scope.COMPETITIONS, client_factory, season="2026-2027")
    _run(SyncRun.Scope.PROTOCOLS, client_factory)


@pytest.mark.django_db
def test_catalog_follows_next_links_and_saves_athletes(site_factory):
    run = _run(SyncRun.Scope.ATHLETES, site_factory)
    assert run.status == SyncRun.Status.SUCCESS, run.log
    assert "каталог: 2 стр., 5 спортсменов" in run.log
    assert [r for r in site_factory.site.requests if r.startswith("/sportsmeny")] == [
        "/sportsmeny/",
        "/sportsmeny/?PAGEN_1=2",
    ]  # только по ссылкам со страниц, без перебора id и без карточек
    assert ExternalAthlete.objects.count() == 5
    assert AthleteIdentifier.objects.filter(kind="spb").count() == 3
    assert FedPage.objects.filter(kind=FedPage.Kind.ATHLETE_LIST).count() == 2

    again = _run(SyncRun.Scope.ATHLETES, site_factory)
    assert again.counters.get("created", 0) == 0 and again.counters["unchanged"] == 5


@pytest.mark.django_db
def test_rows_linked_by_profile_link_code_and_card_only_when_unambiguous(site_factory):
    _load_protocols(site_factory)
    by_link = RaceResult.objects.filter(athlete__isnull=False).count()
    assert by_link > 0  # строки со ссылкой на профиль связаны ещё при импорте протокола (C6)

    # строка без ссылки, но с кодом СПб спортсмена 9004 из каталога → связь по коду
    protocol = Protocol.objects.filter(version__gt=0).order_by("external_id").first()
    gamma = RaceResult.objects.get(protocol=protocol, name_raw="Гамма Глеб Тестович")
    gamma.raw = {**gamma.raw, "identifiers": [["spb", "СПБ-00004"]]}
    gamma.save()

    run = _run(SyncRun.Scope.ATHLETES, site_factory, cards=True, limit=5)
    assert run.status == SyncRun.Status.SUCCESS, run.log
    assert sum(r.startswith("/sportsmeny/9") for r in site_factory.site.requests) == 5
    gamma.refresh_from_db()
    assert gamma.athlete.external_id == "9004"  # по коду
    # по карточке 9004: протоколы 1901 и 1902, строка «Дельта Денис Тестович» без ссылки
    delta = RaceResult.objects.filter(name_raw="Дельта Денис Тестович", athlete__external_id="9004")
    assert sorted(delta.values_list("protocol__external_id", flat=True)) == ["9101:1901", "9101:1902"]
    assert run.counters["linked"] == 3
    assert ExternalAthlete.objects.get(external_id="9004").full_name == "Дельта Денис Тестович"


@pytest.mark.django_db
def test_card_links_rows_from_its_protocols_by_exact_name():
    fgs = FedSource.objects.get(code="fgsspb")
    card = fgsspb.parse_athlete(_sample("fgsspb_athlete.html"), BASE + "9004/")
    protocols = _protocols_with_rows(fgs, ["Дельта Денис Тестович", "Тета Тимур Тестович"], ["1901", "1902", "1903"])
    stats = importer.import_athlete_card(fgs, card)
    assert stats.linked == 2  # 1901 и 1902 из карточки; 1903 в карточке нет — не трогаем
    linked = RaceResult.objects.filter(athlete__external_id="9004")
    assert sorted(r.protocol.external_id for r in linked) == ["1901", "1902"]
    assert not RaceResult.objects.filter(protocol=protocols["1903"], athlete__isnull=False).exists()


@pytest.mark.django_db
def test_card_does_not_link_namesakes():
    fgs = FedSource.objects.get(code="fgsspb")
    card = fgsspb.parse_athlete(_sample("fgsspb_athlete.html"), BASE + "9004/")
    _protocols_with_rows(fgs, ["Дельта Денис Тестович", "Дельта  Денис тестович"], ["1901"])
    assert importer.import_athlete_card(fgs, card).linked == 0
    assert not RaceResult.objects.filter(athlete__isnull=False).exists()


@pytest.mark.django_db
def test_code_shared_by_two_athletes_is_not_linked():
    fgs = FedSource.objects.get(code="fgsspb")
    for key in ("1", "2"):
        athlete = ExternalAthlete.objects.create(source=fgs, external_id=key, full_name=f"Тест {key}")
        AthleteIdentifier.objects.create(athlete=athlete, kind="spb", value="СПБ-00777")
    protocols = _protocols_with_rows(fgs, ["Тест Один"], ["1901"])
    RaceResult.objects.filter(protocol=protocols["1901"]).update(raw={"identifiers": [["spb", "СПБ-00777"]]})
    assert importer.link_by_identifiers(fgs).linked == 0


def _protocols_with_rows(source, names, keys):
    from federations.models import Competition

    competition = Competition.objects.create(source=source, external_id="c1", title="Тестовые старты")
    protocols = {}
    for key in keys:
        protocol = Protocol.objects.create(
            source=source,
            competition=competition,
            external_id=key,
            url=f"https://fgsspb.ru/kalendar-i-rezultaty/protokoli/?pr_id={key}&compt=9101",
            version=1,
        )
        for index, name in enumerate(names):
            RaceResult.objects.create(protocol=protocol, version=1, row_index=index, name_raw=name)
        protocols[key] = protocol
    return protocols
