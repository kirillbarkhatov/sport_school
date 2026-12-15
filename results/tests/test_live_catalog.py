"""B4: каталог трансляций, итоговый протокол, поиск участника, расписание — публично и только опубликованное."""

import copy
from datetime import date, timedelta

import pytest
from django.core.cache import cache
from django.urls import reverse
from django.utils import timezone

from federations.models import Competition, FedSource
from results import services
from results.models import ResultsEvent

from .fixtures import protocols

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def clean_cache():
    cache.clear()


def _event(title, status, *, public=True):
    event = ResultsEvent.objects.create(title=title, source_kind=ResultsEvent.SourceKind.MANUAL)
    services.ingest_snapshot(event.pk, copy.deepcopy(protocols.format_a_two_runs()), now=timezone.now())
    if status != ResultsEvent.Status.DRAFT:
        services.set_status(event.pk, ResultsEvent.Status.RUNNING)
        if status != ResultsEvent.Status.RUNNING:
            services.set_status(event.pk, status)
    ResultsEvent.objects.filter(pk=event.pk).update(public_enabled=public)
    event.refresh_from_db()
    return event


@pytest.fixture
def events():
    return {
        "live": _event("Идёт сейчас", ResultsEvent.Status.RUNNING),
        "past": _event("Прошлый кубок", ResultsEvent.Status.FINISHED),
        "draft": _event("Черновик", ResultsEvent.Status.DRAFT),
        "hidden": _event("Скрытая", ResultsEvent.Status.FINISHED, public=False),
    }


def test_event_list_live_and_past_only_published(client, events):
    data = client.get(reverse("live_api:event-list")).json()
    assert [e["title"] for e in data["live"]] == ["Идёт сейчас"]
    assert [e["title"] for e in data["past"]] == ["Прошлый кубок"]
    past = data["past"][0]
    assert past["token"] == events["past"].public_token and past["date"] == "15.02.2026"
    assert (past["groups"], past["participants"]) == (2, 8)


def test_final_protocol_all_groups(client, events):
    response = client.get(reverse("live_api:final", kwargs={"token": events["past"].public_token}))
    assert response.status_code == 200 and response["ETag"]
    data = response.json()
    assert data["finished"] is True
    assert [g["group"]["name"] for g in data["groups"]] == ["Девочки 2014-2015 г.р.", "Мальчики 2014-2015 г.р."]
    assert data["groups"][0]["rows"][0]["full_name"] == "Бета Вера"  # 70.40 — первое место
    closed = client.get(reverse("live_api:final", kwargs={"token": events["hidden"].public_token}))
    assert closed.status_code == 410


def test_search_by_name_only_published_min_length_and_limit(client, events):
    url = reverse("live_api:search")
    hits = client.get(url, {"q": "  альфа  "}).json()["hits"]
    assert {h["event"]["title"] for h in hits} == {"Идёт сейчас", "Прошлый кубок"}  # не черновик и не скрытая
    hit = hits[0]
    assert hit["full_name"] == "Альфа Анна" and hit["group"]["name"] == "Девочки 2014-2015 г.р."
    assert set(hit) == {"start_number", "full_name", "club", "birth_year", "event", "group"}
    assert client.get(url, {"q": "ал"}).json() == {"query": "ал", "hits": []}
    assert client.get(url).json()["hits"] == []


def test_schedule_from_federation_calendars_upcoming_only(client):
    source = FedSource.objects.get(code="fgsspb")
    today = timezone.localdate()
    Competition.objects.create(source=source, external_id="1", title="Прошедший", date_start=today - timedelta(9))
    Competition.objects.create(
        source=source,
        external_id="2",
        title="Идёт сейчас",
        date_start=today - timedelta(1),
        date_end=today + timedelta(1),
        venue="Тестовая гора",
        is_official=True,
    )
    Competition.objects.create(source=source, external_id="3", title="Скоро", date_start=today + timedelta(5))
    items = client.get(reverse("live_api:schedule")).json()["items"]
    assert [i["title"] for i in items] == ["Идёт сейчас", "Скоро"]
    assert items[0]["venue"] == "Тестовая гора" and items[0]["official"] is True and items[0]["source"]
    assert date.fromisoformat(items[1]["date_start"]) == today + timedelta(5)


def test_catalog_public_without_login_and_cached(client, events):
    response = client.get(reverse("live_api:event-list"))
    assert response.status_code == 200 and "max-age=30" in response["Cache-Control"]
    _event("Новая", ResultsEvent.Status.RUNNING)
    assert len(client.get(reverse("live_api:event-list")).json()["live"]) == 1  # 30 с из кэша


def test_other_organization_events_not_listed_or_found(client, settings, events):
    """Изоляция: на домене другой организации — только её трансляции; чужое не видно ни в списке, ни в поиске."""
    from organizations.context import organization_context
    from organizations.models import Organization, OrgDomain

    settings.ALLOWED_HOSTS = ["*"]
    settings.ORGS_ENFORCE_SCOPING = True  # как на проде
    other = Organization.objects.create(slug="otherclub", name="Другой клуб")
    OrgDomain.objects.create(organization=other, host="other.example")
    with organization_context(other):
        _event("Чужой старт", ResultsEvent.Status.FINISHED)
    cache.clear()
    on_other = client.get(reverse("live_api:event-list"), HTTP_HOST="other.example").json()
    assert [e["title"] for e in on_other["past"]] == ["Чужой старт"] and on_other["live"] == []
    on_ks = client.get(reverse("live_api:event-list")).json()
    assert "Чужой старт" not in [e["title"] for e in on_ks["past"]]
    found = client.get(reverse("live_api:search"), {"q": "Альфа"}, HTTP_HOST="other.example").json()["hits"]
    assert {h["event"]["title"] for h in found} == {"Чужой старт"}
