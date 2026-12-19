# ruff: noqa: F811 — фикстура world импортируется из test_cabinet_api
"""BL-67: «Мои данные» в Кабинете — телефон и e-mail сразу (журнал карточки), ФИО и сведения о ребёнке — на
проверку; «Изменения данных» в /manage/ — принять, отклонить с причиной; сообщение в бот без персональных
данных и не в STAGING_MODE; изоляция организаций. Данные синтетические."""

import json
from unittest import mock

import pytest
from django.urls import reverse

from cabinet.models import DataChangeRequest
from cabinet.tasks import notify_data_change_decision
from manage_api.tests.helpers import _client, _user
from organizations.context import organization_context
from organizations.models import AuditLog
from school.models import Person

from .test_cabinet_api import _api, world  # noqa: F401
from .test_documents import _ready

pytestmark = pytest.mark.django_db


def _post(client, token, name, body, method="post"):
    return _api(client, token, name, method=method, data=json.dumps(body), content_type="application/json")


@pytest.fixture
def manager(world):
    return _client(_user("manager@example.test", world.orgs["KS"], "manager"))


def test_my_data_lists_self_and_children(world):
    d, client, token = _ready(world)
    body = _api(client, token, "my-data").json()
    assert body["self"]["surname"] == "РодительKS" and body["self"]["phone"] == "+70000000001"
    assert [c["athlete_id"] for c in body["children"]] == [d.athlete.pk]
    assert body["requests"] == []


def test_contacts_change_immediately_and_go_to_card_journal(world):
    d, client, token = _ready(world)
    response = _post(
        client, token, "my-contacts", {"phone": "8 (900) 000-00-09", "email": "New@Example.test"}, "patch"
    )
    assert response.status_code == 200
    d.parent.refresh_from_db()
    assert d.parent.phone == "+79000000009" and d.parent.email == "new@example.test"
    entry = AuditLog.objects.get(action="cabinet_contacts_changed")
    assert entry.payload == {"athlete": d.athlete.pk, "fields": ["phone", "email"]}  # без значений
    assert _post(client, token, "my-contacts", {"phone": "12345"}, "patch").status_code == 400
    assert _post(client, token, "my-contacts", {"email": "не-адрес"}, "patch").status_code == 400
    assert not DataChangeRequest.objects.exists()


def test_name_and_child_changes_go_to_review_one_pending_per_person(world):
    d, client, token = _ready(world)
    response = _post(client, token, "my-changes", {"surname": "РодительНовая", "name": "Анна"})
    assert response.status_code == 200
    d.parent.refresh_from_db()
    assert d.parent.surname == "РодительKS"  # до проверки не меняется
    first = DataChangeRequest.objects.get()
    assert first.changes == {"surname": {"old": "РодительKS", "new": "РодительНовая"}}
    assert first.athlete_id is None and first.person_id == d.parent.pk

    _post(client, token, "my-changes", {"surname": "РодительДругая"})
    assert DataChangeRequest.objects.count() == 1  # новое заменило ждущее проверки

    child = {"athlete_id": d.athlete.pk, "date_of_birth": "2015-04-05", "comment": "Опечатка в дате"}
    assert _post(client, token, "my-changes", child).status_code == 200
    item = DataChangeRequest.objects.get(athlete=d.athlete)
    assert item.changes["date_of_birth"]["new"] == "2015-04-05" and item.person_id == d.child.pk
    body = _api(client, token, "my-data").json()
    assert {r["athlete_id"] for r in body["requests"]} == {None, d.athlete.pk}

    assert _post(client, token, "my-changes", {"athlete_id": d.stranger.pk, "name": "Пётр"}).status_code == 404
    assert _post(client, token, "my-changes", {"surname": ""}).status_code == 400
    assert _post(client, token, "my-changes", {}).status_code == 400
    assert (
        _post(client, token, "my-changes", {"athlete_id": d.athlete.pk, "date_of_birth": "2999-01-01"}).status_code
        == 400
    )


def test_manager_accepts_and_rejects(world, manager, django_capture_on_commit_callbacks):
    d, client, token = _ready(world)
    _post(client, token, "my-changes", {"athlete_id": d.athlete.pk, "name": "Иоанн", "date_of_birth": "2015-04-05"})
    _post(client, token, "my-changes", {"surname": "РодительНовая"})
    listing = manager.get(reverse("manage_api:data-changes")).json()
    assert len(listing["pending"]) == 2
    child_item = next(i for i in listing["pending"] if i["athlete_id"] == d.athlete.pk)
    assert child_item["subject"] == "спортсмен" and {c["field"] for c in child_item["changes"]} == {
        "name",
        "date_of_birth",
    }

    with mock.patch("cabinet.tasks.notify_data_change_decision.delay") as delay:
        with django_capture_on_commit_callbacks(execute=True):
            assert manager.post(reverse("manage_api:data-change-accept", args=[child_item["id"]])).status_code == 200
        assert delay.called
    d.child.refresh_from_db()
    assert d.child.name == "Иоанн" and d.child.date_of_birth.isoformat() == "2015-04-05"
    assert manager.post(reverse("manage_api:data-change-accept", args=[child_item["id"]])).status_code == 400

    parent_item = next(i for i in listing["pending"] if i["athlete_id"] is None)
    url = reverse("manage_api:data-change-reject", args=[parent_item["id"]])
    assert manager.post(url, {"reason": ""}, content_type="application/json").status_code == 400
    with mock.patch("cabinet.tasks.notify_data_change_decision.delay"):
        assert manager.post(url, {"reason": "Данные уже верны"}, content_type="application/json").status_code == 200
    d.parent.refresh_from_db()
    assert d.parent.surname == "РодительKS"
    journal = manager.get(reverse("manage_api:athlete", args=[d.athlete.pk])).json()["journal"]
    assert "Исправление данных принято" in [j["text"] for j in journal]


def test_other_organization_and_coach_cannot_review(world, manager):
    d, client, token = _ready(world)
    _post(client, token, "my-changes", {"surname": "РодительНовая"})
    item = DataChangeRequest.objects.get()
    other = _client(_user("other@example.test", world.orgs["OT"], "manager"), host="OT")
    assert other.get(reverse("manage_api:data-changes")).json()["pending"] == []
    assert other.post(reverse("manage_api:data-change-accept", args=[item.pk])).status_code == 404
    assert _client(None).get(reverse("manage_api:data-changes")).status_code in (401, 403)


def test_decision_message_has_no_personal_data(world, settings):
    settings.STAGING_MODE = False
    d, client, token = _ready(world)
    _post(client, token, "my-changes", {"athlete_id": d.athlete.pk, "name": "Иоанн"})
    item = DataChangeRequest.objects.get()
    with organization_context(world.orgs["KS"]):
        from cabinet import data_changes

        with mock.patch("cabinet.tasks.notify_data_change_decision.delay"):
            data_changes.accept(item.pk, reviewer=None, organization=world.orgs["KS"])
    with mock.patch("cabinet.tasks.Bot") as bot:
        bot.return_value.send_message = mock.AsyncMock()
        assert notify_data_change_decision(item.pk, organization_id=world.orgs["KS"].pk) is True
        assert notify_data_change_decision(item.pk, organization_id=world.orgs["KS"].pk) is False
        text = bot.return_value.send_message.call_args.kwargs["text"]
    assert "Иоанн" not in text and "Иван" not in text and d.child.surname not in text


def test_no_decision_message_in_staging(world, settings):
    settings.STAGING_MODE = True
    d, client, token = _ready(world)
    _post(client, token, "my-changes", {"surname": "РодительНовая"})
    item = DataChangeRequest.objects.get()
    with organization_context(world.orgs["KS"]):
        from cabinet import data_changes

        with mock.patch("cabinet.tasks.notify_data_change_decision.delay"):
            data_changes.reject(item.pk, reviewer=None, reason="Данные уже верны", organization=world.orgs["KS"])
    with mock.patch("cabinet.tasks.Bot") as bot:
        assert notify_data_change_decision(item.pk, organization_id=world.orgs["KS"].pk) is False
        bot.assert_not_called()
    assert Person.objects.filter(surname="РодительНовая").count() == 0
