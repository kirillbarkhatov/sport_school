"""B3: публичное API трансляции v1 на синтетическом протоколе (format_a_two_runs)."""

import copy
from pathlib import Path

import pytest
import yaml
from django.conf import settings
from django.urls import reverse
from django.utils import timezone

from results import services
from results.models import ResultsEvent

from .fixtures import protocols

pytestmark = pytest.mark.django_db

T0 = timezone.now().replace(microsecond=0)
GIRLS, BOYS = "СЛГ|Девочки 2014-2015 г.р.", "СЛГ|Мальчики 2014-2015 г.р."


@pytest.fixture
def event():
    event = ResultsEvent.objects.create(title="Кубок", source_kind=ResultsEvent.SourceKind.MANUAL)
    services.ingest_snapshot(event.pk, copy.deepcopy(protocols.format_a_two_runs()), now=T0)
    services.set_status(event.pk, ResultsEvent.Status.RUNNING)
    event.refresh_from_db()
    return event


def _ids(event):
    return dict(event.groups.values_list("key", "id"))


def _get(client, name, event, **kwargs):
    return client.get(reverse(f"live_api:{name}", kwargs={"token": event.public_token, **kwargs}))


def test_event_status_groups_live_and_version(client, event):
    response = _get(client, "event", event)
    assert response.status_code == 200
    data = response.json()
    assert data["title"] == "Кубок" and data["date"] == "15.02.2026"
    assert data["status"] == "running" and data["started"] and not data["finished"]
    assert data["version"] == event.version
    groups = {g["name"]: g for g in data["groups"]}
    girls, boys = groups["Девочки 2014-2015 г.р."], groups["Мальчики 2014-2015 г.р."]
    assert girls["phase"] == "completed" and girls["total"] == 4 and girls["finishers"] == 2 and girls["out"] == 2
    assert boys["phase"] == "run1" and boys["waiting"] == 4 and boys["current_run"] == 1
    assert boys["id"] == _ids(event)[BOYS]
    live = data["live"]
    assert live["focus"] == {"group_id": boys["id"], "run": 1}
    # в 1-м заезде мальчиков ждём только Тету: он «на трассе», следующих нет
    assert [a["full_name"] for a in live["on_course"]] == ["Тета Тимур"] and live["next"] == []
    assert live["on_course"][0]["eta"] is not None
    # B18: ожидаемые старты — расчёт старта, он раньше прогноза финиша; пропущенных нет
    assert [a["full_name"] for a in live["upcoming"]] == ["Тета Тимур"] and live["missing"] == []
    assert live["upcoming"][0]["eta"] < live["on_course"][0]["eta"]
    assert live["last_finisher"]["full_name"]
    # служебные поля и связь с учениками школы наружу не уходят
    assert not {"public_token", "source_ref", "athlete", "organization"} & set(str(data).split("'"))


def test_group_run_progress_matches_start_list(client, event):
    """B16: в 1-м заезде итога ещё нет ни у кого, но счётчик заезда видит уже пройденных; совпадает со стартовым."""
    groups = {g["name"]: g for g in _get(client, "event", event).json()["groups"]}
    boys = groups["Мальчики 2014-2015 г.р."]
    assert boys["waiting"] == boys["total"] == 4  # итоговый счётчик: «0 из 4» — то, что видели на тесте
    run1 = boys["runs"][0]
    assert [r["run"] for r in boys["runs"]] == [1, 2]
    assert (run1["total"], run1["processed"], run1["waiting"]) == (4, 3, 1)
    for group in groups.values():
        for run in group["runs"]:
            assert run["processed"] == run["finished"] + run["out"]
            assert run["processed"] + run["waiting"] == run["total"]
            assert sum(s["count"] for s in run["statuses"]) == run["out"]
    for run in (1, 2):
        url = reverse("live_api:group-start-list", kwargs={"token": event.public_token, "group_id": boys["id"]})
        rows = client.get(url, {"run": run}).json()["rows"]
        states = [r["state"] for r in rows]
        progress = boys["runs"][run - 1]
        assert len(rows) == progress["total"]
        assert (states.count("finished"), states.count("out"), states.count("waiting")) == (
            progress["finished"],
            progress["out"],
            progress["waiting"],
        )
    girls = groups["Девочки 2014-2015 г.р."]
    codes = {s["status"] for run in girls["runs"] for s in run["statuses"]}
    assert codes and all(code.isupper() for code in codes)  # статусы отдельно от финишей, по кодам


def test_correction_by_judge_shown_for_ten_minutes_without_operator(client, event):
    from datetime import timedelta
    from types import SimpleNamespace
    from unittest.mock import patch

    assert _get(client, "event", event).json()["live"]["correction"] is None
    entry = event.entries.get(start_number=1)
    services.set_manual_result(entry.pk, 1, "35.80", user=SimpleNamespace(email="operator@example.com"))
    data = _get(client, "event", event).json()
    correction = data["live"]["correction"]
    assert correction["full_name"] == "Альфа Анна" and correction["run"] == 1
    assert correction["before"]["display"] == "35.10" and correction["after"] == {
        "ms": 35800,
        "status": None,
        "display": "35.80",
    }
    assert correction["group_id"] == _ids(event)[GIRLS] and correction["place"] == 2
    assert "operator@" not in str(data)
    later = timezone.now() + timedelta(minutes=11)
    with patch("results.live_api.views.timezone.now", return_value=later):
        assert _get(client, "event", event).json()["live"]["correction"] is None


def test_group_table_places_times_statuses(client, event):
    data = _get(client, "group-table", event, group_id=_ids(event)[GIRLS]).json()
    rows = data["rows"]
    assert [(r["place"], r["start_number"]) for r in rows] == [(1, 2), (2, 1), (3, 3), (4, 4)]
    leader, second = rows[0], rows[1]
    assert leader["full_name"] == "Бета Вера" and leader["club"] == "СШ Юг" and leader["birth_year"] == 2015
    assert leader["run1"] == {"ms": 34500, "status": None, "display": "34.50"}
    assert leader["total"]["ms"] == 70400 and leader["gap_ms"] == 0
    assert second["gap_ms"] == 700
    assert rows[2]["total"]["status"] == "DNS" and rows[2]["gap_ms"] is None
    assert rows[3]["run2"]["status"] == "DNF"
    assert [r["start_number"] for r in data["after_run1"]][:2] == [2, 1]
    assert data["group"]["phase"] == "completed"


def test_group_table_judge_note_and_waiting(client, event):
    rows = _get(client, "group-table", event, group_id=_ids(event)[BOYS]).json()["rows"]
    by_bib = {r["start_number"]: r for r in rows}
    assert by_bib[12]["note"] == "касание флага"
    assert by_bib[13]["run1"]["ms"] == 62500
    assert by_bib[14]["waiting"] and rows[-1]["start_number"] == 14
    assert rows[0]["run2"] == {"ms": None, "status": None, "display": ""}


def test_start_list_order_state_and_eta(client, event):
    data = _get(client, "group-start-list", event, group_id=_ids(event)[BOYS]).json()
    assert data["run"] == 1
    assert [(r["order"], r["start_number"], r["state"]) for r in data["rows"]] == [
        (1, 11, "finished"),
        (2, 12, "finished"),
        (3, 13, "finished"),
        (4, 14, "waiting"),
    ]
    assert data["rows"][3]["eta"] is not None and data["rows"][0]["eta"] is None
    # 2-й заезд девочек: без DNS из 1-го заезда
    girls = client.get(
        reverse("live_api:group-start-list", kwargs={"token": event.public_token, "group_id": _ids(event)[GIRLS]}),
        {"run": 2},
    ).json()
    assert [r["start_number"] for r in girls["rows"]] == [1, 2, 4]
    assert girls["rows"][2]["state"] == "out"


def test_etag_304_until_version_changes(client, event):
    url = reverse("live_api:event", kwargs={"token": event.public_token})
    first = client.get(url)
    etag = first["ETag"]
    assert first["Cache-Control"] == "no-cache" and first["X-Results-Version"] == str(event.version)
    again = client.get(url, HTTP_IF_NONE_MATCH=etag)
    assert again.status_code == 304 and again["ETag"] == etag and again.content == b""
    sheets = copy.deepcopy(protocols.format_a_two_runs())
    sheets["СЛГ"][15][4] = "34.00"  # Тета финишировал
    services.ingest_snapshot(event.pk, sheets, now=T0)
    changed = client.get(url, HTTP_IF_NONE_MATCH=etag)
    assert changed.status_code == 200 and changed["ETag"] != etag


def test_finished_event_etag_is_version_only(client, event):
    services.set_status(event.pk, ResultsEvent.Status.FINISHED)
    event.refresh_from_db()
    response = _get(client, "event", event)
    assert response["ETag"] == f'"{event.version}"' and response.json()["finished"]


def test_unknown_token_closed_draft_and_missing_group(client, event):
    assert client.get(reverse("live_api:event", kwargs={"token": "missing"})).status_code == 404
    assert _get(client, "group-table", event, group_id=999999).status_code == 404
    ResultsEvent.objects.filter(pk=event.pk).update(public_enabled=False)
    assert _get(client, "event", event).status_code == 410
    ResultsEvent.objects.filter(pk=event.pk).update(public_enabled=True, status=ResultsEvent.Status.DRAFT)
    assert _get(client, "group-table", event, group_id=_ids(event)[GIRLS]).status_code == 410


def test_group_of_another_event_is_not_found(client, event):
    other = ResultsEvent.objects.create(title="Другое", source_kind=ResultsEvent.SourceKind.MANUAL)
    services.ingest_snapshot(other.pk, copy.deepcopy(protocols.format_a_two_runs()), now=T0)
    services.set_status(other.pk, ResultsEvent.Status.RUNNING)
    foreign_group = other.groups.first().id
    assert _get(client, "group-table", event, group_id=foreign_group).status_code == 404


def test_read_only_and_public_without_login(client, event):
    url = reverse("live_api:event", kwargs={"token": event.public_token})
    assert client.post(url).status_code == 405
    assert client.get(url).status_code == 200  # без входа и без CSRF


def test_openapi_schema_is_up_to_date():
    """Схема в репозитории совпадает с кодом. Обновить: см. docs/api/README.md."""
    from drf_spectacular.generators import SchemaGenerator

    generated = SchemaGenerator().get_schema(request=None, public=True)
    committed = yaml.safe_load(Path(settings.BASE_DIR, "docs/api/live-v1.openapi.yaml").read_text(encoding="utf-8"))
    assert set(generated["paths"]) == {
        "/api/live/v1/events/",
        "/api/live/v1/search/",
        "/api/live/v1/schedule/",
        "/api/live/v1/telegram/me/",
        "/api/live/v1/events/{token}/",
        "/api/live/v1/events/{token}/final/",
        "/api/live/v1/events/{token}/groups/{group_id}/",
        "/api/live/v1/events/{token}/groups/{group_id}/start-list/",
    }
    assert yaml.safe_load(yaml.safe_dump(generated, allow_unicode=True)) == committed, (
        "docs/api/live-v1.openapi.yaml устарела: manage.py spectacular --file docs/api/live-v1.openapi.yaml"
    )


def _validator():
    """Валидатор ответов по компонентам схемы из репозитория (OpenAPI 3.1 = JSON Schema 2020-12)."""
    from jsonschema import Draft202012Validator
    from referencing import Registry
    from referencing.jsonschema import DRAFT202012

    spec = yaml.safe_load(Path(settings.BASE_DIR, "docs/api/live-v1.openapi.yaml").read_text(encoding="utf-8"))
    registry = Registry().with_resource("urn:live-v1", DRAFT202012.create_resource(spec))

    def validate(component: str, data) -> None:
        schema = {"$ref": f"urn:live-v1#/components/schemas/{component}"}
        Draft202012Validator(schema, registry=registry).validate(data)

    return validate


def test_responses_match_committed_contract(client, event):
    """Реальные ответы (включая null, пустые списки и ошибки) проходят проверку по схеме из репозитория."""
    validate = _validator()
    ids = _ids(event)
    validate("Event", _get(client, "event", event).json())
    for group_id in ids.values():
        validate("GroupTable", _get(client, "group-table", event, group_id=group_id).json())
        validate("StartList", _get(client, "group-start-list", event, group_id=group_id).json())
    validate("Error", client.get(reverse("live_api:event", kwargs={"token": "missing"})).json())
    # не начавшаяся трансляция: фокуса и последнего финиша нет
    empty = ResultsEvent.objects.create(title="Пусто", source_kind=ResultsEvent.SourceKind.MANUAL)
    services.set_status(empty.pk, ResultsEvent.Status.RUNNING)
    data = _get(client, "event", empty).json()
    validate("Event", data)
    assert data["groups"] == [] and data["live"]["focus"] is None and data["live"]["last_finisher"] is None


def test_response_computed_once_per_version(client, event):
    """B14: ответ на версию данных считается один раз; новая версия — новый расчёт."""
    from unittest.mock import patch

    from django.core.cache import cache

    from results.live_api import builders

    cache.clear()
    with patch.object(builders, "event_detail", wraps=builders.event_detail) as built:
        first = _get(client, "event", event).json()
        assert _get(client, "event", event).json() == first
        assert built.call_count == 1
        services.set_status(event.pk, ResultsEvent.Status.PAUSED)  # версия растёт
        assert _get(client, "event", event).json()["status"] == "paused"
        assert built.call_count == 2
    group = _get(client, "group-table", event, group_id=999999)
    assert group.status_code == 404 and _get(client, "group-table", event, group_id=999999).status_code == 404
