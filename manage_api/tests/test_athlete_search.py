"""BL-64: «Найдено в базе» при добавлении спортсмена (карточки, федерации, трансляции), связь новой карточки с
`ExternalAthlete`, «Бывшие» — все с закрытым периодом. Данные синтетические."""

import datetime as dt
import json

import pytest
from django.urls import reverse

from federations.models import Competition, ExternalAthlete, FedSource, Protocol, RaceResult
from organizations.context import organization_context
from results.models import ResultEntry, ResultGroup, ResultsEvent
from school import clubs, seasons
from school.models import Athlete, AthleteExternalLink

from .helpers import _athlete, _client, _user

pytestmark = pytest.mark.django_db


@pytest.fixture
def manager(world):
    return _client(_user("m@example.test", world.orgs["KS"], "manager"))


def _federation():
    source = FedSource.objects.get(code="fgsspb")
    found = ExternalAthlete.objects.create(
        source=source, external_id="a1", full_name="Ёлкина Синтетика", birth_year=2014, gender="F", team="СШ"
    )
    ExternalAthlete.objects.create(source=source, external_id="a2", full_name="Елкина Другая", birth_year=2014)
    ExternalAthlete.objects.create(source=source, external_id="a3", full_name="Елкина Синтетика", birth_year=2010)
    for i, day in enumerate((dt.date(2026, 1, 10), dt.date(2026, 3, 5))):
        competition = Competition.objects.create(source=source, external_id=f"c{i}", title="Кубок", date_start=day)
        protocol = Protocol.objects.create(source=source, competition=competition, external_id=f"p{i}", version=1)
        RaceResult.objects.create(
            protocol=protocol, version=1, row_index=1, name_raw="Ёлкина Синтетика", athlete=found
        )
    return found


def _search(client, **params):
    return client.get(reverse("manage_api:athlete-search"), params).json()


def test_search_finds_cards_federation_and_live(world, manager):
    ks = world.orgs["KS"]
    with organization_context(ks):
        member = _athlete("Елкина", ks, born=dt.date(2014, 5, 6))
        event = ResultsEvent.objects.create(title="Первенство школы", source_kind=ResultsEvent.SourceKind.MANUAL)
        group = ResultGroup.objects.create(event=event, key="g", sheet_name="Л", name="Девочки 12")
        ResultEntry.objects.create(
            event=event, group=group, key="k", start_number=7, full_name="ЕЛКИНА Синтетик", birth_year=2014, club="СШ"
        )
    with organization_context(world.orgs["OT"]):
        _athlete("Елкина", world.orgs["OT"], born=dt.date(2014, 5, 6))  # чужая карточка не видна
    found = _federation()

    body = _search(manager, surname="ёлкина", name="Синтетик", date_of_birth="2014-05-06")
    assert [c["id"] for c in body["cards"]] == [member.pk] and body["cards"][0]["status"] == "member"
    assert [f["id"] for f in body["federation"]] == []  # имя «Синтетика» ≠ «Синтетик»
    body = _search(manager, surname="Елкина", name="Синтетика", date_of_birth="2014-05-06")
    assert [f["id"] for f in body["federation"]] == [found.pk]  # год рождения и имя отсекают остальных
    fed = body["federation"][0]
    assert fed["starts"] == 2 and fed["last_start"] == "2026-03-05" and fed["gender"] == "female"
    body = _search(manager, surname="Елкина", name="Синтетик", date_of_birth="2014-05-06")
    assert [e["group"] for e in body["live"]] == ["Девочки 12"]
    assert _search(manager, surname="Е") == {"cards": [], "federation": [], "live": []}


def test_create_with_federation_link(world, manager):
    found = _federation()
    response = manager.post(
        reverse("manage_api:athlete-create"),
        json.dumps(
            {
                "surname": "Ёлкина",
                "name": "Синтетика",
                "gender": "female",
                "date_of_birth": "2014-02-03",
                "external_athlete_id": found.pk,
            }
        ),
        content_type="application/json",
    )
    assert response.status_code == 201, response.content
    card = response.json()
    assert card["external"][0]["id"] == found.pk and card["is_member"] is True
    with organization_context(world.orgs["KS"]):
        assert AthleteExternalLink.objects.filter(athlete_id=card["id"], external_athlete=found).count() == 1
    body = _search(manager, surname="Елкина", name="Синтетика", date_of_birth="2014-02-03")
    assert body["federation"][0]["linked_athlete_ids"] == [card["id"]]

    bad = manager.post(
        reverse("manage_api:athlete-create"),
        json.dumps({"surname": "Х", "name": "У", "gender": "male", "external_athlete_id": 999999}),
        content_type="application/json",
    )
    assert bad.status_code == 400
    assert not Athlete.all_objects.filter(person__surname="Х").exists()  # транзакция откатилась


def test_search_requires_staff(world):
    parent = _client(_user("p@example.test", world.orgs["KS"]))
    assert parent.get(reverse("manage_api:athlete-search"), {"surname": "Елкина"}).status_code == 403


def test_former_lists_all_closed_periods(world, manager):
    ks = world.orgs["KS"]
    with organization_context(ks):
        old = _athlete("Давнишний", ks)
        clubs.close_period(clubs.open_membership(old), season_to=seasons.shift(seasons.current_season(), -5))
    ids = {r["id"] for r in manager.get(reverse("manage_api:former")).json()}
    assert old.pk in ids and world.data["KS"].former.pk in ids and world.data["KS"].athlete.pk not in ids


def test_search_is_isolated_without_enforced_scoping(world, manager, settings):
    """Фильтрация по контексту на проде выключена: поиск сам отсекает чужие карточки, трансляции и связи."""
    settings.ORGS_ENFORCE_SCOPING = False
    other = world.orgs["OT"]
    with organization_context(other):
        stranger = _athlete("Елкина", other, born=dt.date(2014, 5, 6))
        event = ResultsEvent.objects.create(title="Чужая трансляция", source_kind=ResultsEvent.SourceKind.MANUAL)
        group = ResultGroup.objects.create(event=event, key="g", sheet_name="Л", name="Девочки 12")
        ResultEntry.objects.create(
            event=event, group=group, key="k", start_number=7, full_name="Елкина Синтетик", birth_year=2014, club="СШ"
        )
    found = _federation()
    with organization_context(other):
        AthleteExternalLink.objects.create(athlete=stranger, external_athlete=found)

    body = _search(manager, surname="Елкина", date_of_birth="2014-05-06")
    assert body["cards"] == [] and body["live"] == []
    assert [f["linked_athlete_ids"] for f in body["federation"] if f["id"] == found.pk] == [[]]
