# ruff: noqa: F811 — фикстура world импортируется из test_cabinet_api
"""BL-68: «Пригласить представителя» в Кабинете — человек и член семьи через `create_representative`, ссылка
со «Старт», подтверждение — заявка в «Доступ» с пометкой, кто пригласил, одобрение через `grant`; одно
действующее приглашение на человека, отмена пригласившим, лимит в сутки, чужой спортсмен — 404. Данные
синтетические."""

import json
from urllib.parse import parse_qs, urlparse

import pytest

from access import services as access_services
from access.models import RepresentativeInvitation
from organizations.context import organization_context
from organizations.models import AuditLog, Membership
from school.models import FamilyMember, Person
from users.models import User, UserPersonLink, UserPersonLinkStatus

from .test_cabinet_api import _api, world  # noqa: F401
from .test_documents import _ready

pytestmark = pytest.mark.django_db

GRANDMA = {"surname": "Бабушкина", "name": "Вера", "relation": "grandmother"}


@pytest.fixture(autouse=True)
def bot_name(settings):
    settings.BOT_NAME = "synthetic_test_bot"


def _invite(client, token, athlete_id, body=GRANDMA):
    return _api(
        client,
        token,
        "athlete-invites",
        athlete_id,
        method="post",
        data=json.dumps(body),
        content_type="application/json",
    )


def _token(link: str) -> str:
    start = parse_qs(urlparse(link).query)["start"][0]
    return start.removeprefix(access_services.START_PREFIX)


def test_invite_creates_member_and_link_and_request_goes_to_manager(world):
    d, client, token = _ready(world)
    response = _invite(client, token, d.athlete.pk)
    assert response.status_code == 200, response.content
    body = response.json()
    assert body["link"].startswith("https://t.me/synthetic_test_bot?start=inv_")
    assert body["share_url"].startswith("https://t.me/share/url?url=")
    assert "Иван" not in body["share_url"]  # без имён детей
    grandma = Person.objects.get(surname="Бабушкина")
    assert FamilyMember.objects.filter(family=d.family, person=grandma, relation="grandmother").exists()
    invitation = RepresentativeInvitation.objects.get(person=grandma)
    assert invitation.needs_approval and invitation.created_by == d.user

    recipient = User.objects.create(email="9100@autogen.local", tg_id=9100)
    access_services.accept_invitation(_token(body["link"]), recipient)
    link = UserPersonLink.objects.get(user=recipient)
    assert link.status == UserPersonLinkStatus.PENDING and link.suggested_person == grandma
    assert "Анна РодительKS" in link.user_comment and "мама" in link.user_comment
    membership = Membership.objects.get(user=recipient, organization=world.orgs["KS"])
    assert membership.status == Membership.Status.PENDING  # доступа ещё нет
    assert AuditLog.objects.filter(action="access_invitation_requested").exists()

    overview = _api(client, token, "athlete-invites", d.athlete.pk).json()
    assert overview["invitations"][0]["state"] == "accepted"

    with organization_context(world.orgs["KS"]):
        access_services.link_request(recipient, grandma, actor=None)  # «Связать» в «Доступе» — grant
    membership.refresh_from_db()
    assert membership.status == Membership.Status.ACTIVE
    overview = _api(client, token, "athlete-invites", d.athlete.pk).json()
    assert overview["invitations"][0]["state"] == "active" and "бабушка" in overview["with_access"]


def test_one_open_invitation_per_person_cancel_and_limits(world, settings):
    d, client, token = _ready(world)
    first = _invite(client, token, d.athlete.pk).json()
    second = _invite(client, token, d.athlete.pk).json()
    grandma = Person.objects.get(surname="Бабушкина")  # тот же человек — дубль не создан
    open_ = [i for i in RepresentativeInvitation.objects.filter(person=grandma) if i.is_open]
    assert [i.pk for i in open_] == [second["id"]] and first["id"] != second["id"]

    cancel = _api(client, token, "athlete-invite-cancel", d.athlete.pk, second["id"], method="post")
    assert cancel.status_code == 200 and cancel.json()["invitations"][0]["state"] == "revoked"
    again = _api(client, token, "athlete-invite-cancel", d.athlete.pk, second["id"], method="post")
    assert again.status_code == 400

    assert _invite(client, token, d.athlete.pk, {**GRANDMA, "relation": "son"}).status_code == 400
    me = {"surname": d.parent.surname, "name": d.parent.name, "relation": "mother"}
    assert _invite(client, token, d.athlete.pk, me).status_code == 400  # себя — нельзя
    left = _api(client, token, "athlete-invites", d.athlete.pk).json()["limit_left"]
    for i in range(left):
        _invite(client, token, d.athlete.pk, {**GRANDMA, "name": f"Вера{i}"})
    over = _invite(client, token, d.athlete.pk, {**GRANDMA, "name": "Лишняя"})
    assert over.status_code == 400 and "завтра" in over.json()["detail"]


def test_foreign_athlete_and_foreign_invitation_are_404(world):
    d, client, token = _ready(world)
    assert _invite(client, token, d.stranger.pk).status_code == 404
    assert _api(client, token, "athlete-invites", d.stranger.pk).status_code == 404
    with organization_context(world.orgs["KS"]):
        staff_invitation, _ = access_services.create_invitation(d.parent, family=d.family)  # от администратора
    cancel = _api(client, token, "athlete-invite-cancel", d.athlete.pk, staff_invitation.pk, method="post")
    assert cancel.status_code == 404


def test_staff_invitation_still_grants_immediately(world):
    d = world.data["KS"]
    recipient = User.objects.create(email="9200@autogen.local", tg_id=9200)
    with organization_context(world.orgs["KS"]):
        invitation, token = access_services.create_invitation(d.parent, family=d.family)
    assert invitation.needs_approval is False
    access_services.accept_invitation(token, recipient)
    assert Membership.objects.get(user=recipient, organization=world.orgs["KS"]).status == Membership.Status.ACTIVE
