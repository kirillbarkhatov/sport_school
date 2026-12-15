"""B5: на воспроизведении трансляции по снимкам API экранов совпадает с пультом (results.state).

Синтетический протокол заполняется результат за результатом, как на старте; после каждого снимка таблицы,
последний финишёр, фокус и счётчики групп в API сверяются с тем, что показывает пульт.
"""

import copy
from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from results import services
from results.core.values import format_gap
from results.models import ResultsEvent
from results.state import build_state

from .fixtures import protocols

pytestmark = pytest.mark.django_db

T0 = timezone.now().replace(microsecond=0) - timedelta(hours=1)
RUN1, RUN2, TOTAL, PLACE, NOTE = 4, 5, 6, 7, 8


def _replay_steps() -> list[dict]:
    """Снимки от пустого протокола до полного: сначала 1-й заезд по стартовому порядку, затем 2-й."""
    full = protocols.format_a_two_runs()
    rows = full["СЛГ"]
    data = [i for i, row in enumerate(rows) if row and isinstance(row[0], int)]
    current = copy.deepcopy(full)
    for i in data:
        for col in (RUN1, RUN2, TOTAL, PLACE, NOTE):
            current["СЛГ"][i][col] = ""
    steps = [copy.deepcopy(current)]
    for i in data:
        if rows[i][RUN1] == "":
            continue
        current["СЛГ"][i][RUN1] = rows[i][RUN1]
        if rows[i][RUN2] == "":
            current["СЛГ"][i][NOTE] = rows[i][NOTE]
        steps.append(copy.deepcopy(current))
    for i in data:
        if rows[i][RUN2] == "":
            continue
        for col in (RUN2, TOTAL, PLACE, NOTE):
            current["СЛГ"][i][col] = rows[i][col]
        steps.append(copy.deepcopy(current))
    assert current == full
    return steps


def _pult_rows(view):
    return [(r.start_number, r.place, r.total, r.gap, r.waiting, r.delta) for r in view.rows]


def _api_rows(table):
    return [
        (
            r["start_number"],
            r["place"],
            r["total"]["display"] or "—",
            format_gap(r["gap_ms"]),
            r["waiting"],
            r["place_change"],
        )
        for r in table["rows"]
    ]


def test_api_matches_pult_on_every_replay_step(client):
    event = ResultsEvent.objects.create(title="Кубок", source_kind=ResultsEvent.SourceKind.MANUAL)
    steps = _replay_steps()
    assert len(steps) > 8
    for n, sheets in enumerate(steps):
        services.ingest_snapshot(event.pk, sheets, now=T0 + timedelta(seconds=5 * n))
        if n == 0:
            services.set_status(event.pk, ResultsEvent.Status.RUNNING)
        event.refresh_from_db()
        token = event.public_token
        pult = build_state(event)
        api = client.get(reverse("live_api:event", kwargs={"token": token})).json()
        ids = dict(event.groups.values_list("key", "id"))
        names = {g["id"]: g["name"] for g in api["groups"]}

        # группы: состав, порядок, счётчики «финиш X из Y»
        assert [g["name"] for g in api["groups"]] == [v.name for v in pult.groups], n
        for summary, view in zip(api["groups"], pult.groups, strict=True):
            counts = (summary["finishers"], summary["out"], summary["waiting"], summary["total"])
            assert counts == (view.finishers, view.out, view.waiting, view.total), (n, view.name)

        # фокус и последний финишёр
        focus = api["live"]["focus"]
        assert (names.get(focus["group_id"]) if focus else None) == (
            pult.focus_group.name if pult.focus_group else None
        ), n
        last, fin = api["live"]["last_finisher"], pult.finisher
        if fin is None:
            assert last is None, n
        else:
            got = (last["start_number"], last["run"], last["result"]["display"] or "—", last["place"])
            assert got == (fin.start_number, fin.run_number, fin.value, fin.place), n

        # полная таблица каждой группы: порядок, места, итог, отставание, ожидание, изменение места
        for view in pult.groups:
            group_id = ids[view.key]
            table = client.get(reverse("live_api:group-table", kwargs={"token": token, "group_id": group_id})).json()
            assert _api_rows(table) == _pult_rows(view), (n, view.name)
            if view.run1_rows:
                after = [(r["start_number"], r["place"]) for r in table["after_run1"]]
                assert after == [(r.start_number, r.place) for r in view.run1_rows], (n, view.name)
