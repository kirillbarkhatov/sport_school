"""BL-37: API Кабинета — вход по initData, состояния К1, согласие, «мои спортсмены», 404 на чужого,
отзыв действует сразу, изоляция двух организаций на каждом эндпоинте, no-store, контракт. Данные синтетические."""

import json
import time
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlencode

import pytest
import yaml
from django.conf import settings
from django.core.cache import cache
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from access import services as access_services
from cabinet import session
from cabinet.schema import generate
from consents import services as consents
from organizations.context import organization_context
from organizations.models import Membership, Organization, OrgDomain
from results.live_api.telegram_auth import sign
from school.models import (
    Athlete,
    AthleteDocument,
    Class,
    Document,
    DocumentType,
    Family,
    FamilyAthleteProfile,
    FamilyMember,
    Group,
    Person,
)
from users.models import User

pytestmark = pytest.mark.django_db

BOT_TOKEN = "123456:TEST-TOKEN"
HOSTS = {"KS": "ksclub.ru", "OT": "other.example"}


def init_data(tg_id: int, *, auth_date: int | None = None) -> str:
    fields = {
        "auth_date": str(auth_date or int(time.time())),
        "user": json.dumps({"id": tg_id, "first_name": "Тест"}),
        "query_id": "AAA",
    }
    return urlencode({**fields, "hash": sign(fields, BOT_TOKEN)})


def _world(tag: str, tg_id: int, org=None):
    parent = Person.objects.create(surname=f"Родитель{tag}", name="Анна", phone="+70000000001")
    other_parent = Person.objects.create(surname=f"Родитель{tag}", name="Сергей", phone="+70000000002")
    child = Person.objects.create(surname=f"Ребёнок{tag}", name="Иван", gender="male")
    athlete = Athlete.objects.create(person=child, first_season="unknown")
    stranger = Athlete.objects.create(
        person=Person.objects.create(surname=f"Чужой{tag}", name="Пётр"), first_season="unknown"
    )
    from tests.factories import make_member

    make_member(athlete, org)
    make_member(stranger, org)
    family = Family.objects.create(family_name=f"Семья{tag}", contact_person=parent)
    FamilyMember.objects.create(family=family, person=parent, relation="mother")
    FamilyMember.objects.create(family=family, person=other_parent, relation="father")
    FamilyMember.objects.create(family=family, person=child, relation="son")
    FamilyAthleteProfile.objects.create(family=family, athlete=athlete)
    group = Group.objects.create(name=f"Группа{tag}")
    group.athletes.add(athlete)
    Class.objects.create(
        group=group, date=timezone.now() + timedelta(days=1), duration=90, type="regular", location="snezny"
    )
    doc = Document.objects.create(file="documents/x.pdf", original_name="x.pdf")
    AthleteDocument.objects.create(
        athlete=athlete,
        document=doc,
        doc_type=DocumentType.MED_CERT,
        valid_until=timezone.localdate() + timedelta(days=10),
        is_actual=True,
    )
    user = User.objects.create(email=f"{tg_id}@autogen.local", tg_id=tg_id)
    invitation, token = access_services.create_invitation(parent, family=family)
    return SimpleNamespace(
        parent=parent, child=child, athlete=athlete, stranger=stranger, family=family, user=user, token=token
    )


@pytest.fixture
def world(settings):
    settings.ALLOWED_HOSTS = ["*"]
    settings.ORGS_ENFORCE_SCOPING = True
    settings.ORGS_ROLES_SOURCE = "memberships"  # как на проде
    settings.BOT_TOKEN = BOT_TOKEN
    cache.clear()
    ks = Organization.objects.get(slug="ksclub")
    other = Organization.objects.create(slug="otherclub", name="Другой клуб")
    OrgDomain.objects.create(organization=other, host=HOSTS["OT"])
    data = {}
    for org, tag, tg in ((ks, "KS", 7001), (other, "OT", 7002)):
        with organization_context(org):
            data[tag] = _world(tag, tg, org)
    yield SimpleNamespace(orgs={"KS": ks, "OT": other}, data=data)
    cache.clear()


def _publish(org):
    return consents.publish_text(org, version="1", body="Синтетический текст согласия")


def _ready(world, tag="KS"):
    """Представитель принял приглашение и дал согласие."""
    d = world.data[tag]
    access_services.accept_invitation(d.token, d.user)
    text = consents.current_text(world.orgs[tag]) or _publish(world.orgs[tag])
    consents.give_consent(d.user, world.orgs[tag], text_id=text.pk, text_sha256=text.sha256, personal_data=True)
    return d


def _login(tg_id: int, tag="KS"):
    client = Client(HTTP_HOST=HOSTS[tag])
    response = client.post(reverse("cabinet_api:session"), HTTP_X_TELEGRAM_INIT_DATA=init_data(tg_id))
    return client, response


def _api(client, token, name, *args, method="get", **extra):
    return getattr(client, method)(
        reverse(f"cabinet_api:{name}", args=args), HTTP_AUTHORIZATION=f"Cabinet {token}", **extra
    )


# --- Вход и состояния К1 ------------------------------------------------------------------------------------


def test_bad_init_data_is_rejected(world):
    client = Client(HTTP_HOST=HOSTS["KS"])
    assert client.post(reverse("cabinet_api:session"), HTTP_X_TELEGRAM_INIT_DATA="user=1&hash=x").status_code == 403
    old = init_data(7001, auth_date=int(time.time()) - 25 * 3600)
    assert client.post(reverse("cabinet_api:session"), HTTP_X_TELEGRAM_INIT_DATA=old).status_code == 403
    response = client.post(reverse("cabinet_api:session"))
    assert response.status_code == 403 and response["Cache-Control"] == "no-store"


def test_unknown_telegram_gets_no_account_without_session(world):
    _, response = _login(9999)
    assert response.status_code == 200
    assert response.json() == {"token": "", "expires_in": 0, "state": "no_account"}


def test_states_pending_closed_consent_ready_revoked(world):
    d = world.data["KS"]
    client, response = _login(7001)
    token = response.json()["token"]
    assert response.json()["state"] == "pending" and token
    assert _api(client, token, "athletes").status_code == 403

    access_services.accept_invitation(d.token, d.user)
    assert _api(client, token, "me").json()["state"] == "closed"  # текста согласия нет — Кабинет закрыт (BL-49)

    text = _publish(world.orgs["KS"])
    me = _api(client, token, "me").json()
    assert me["state"] == "consent_required"
    assert me["consent_text"]["sha256"] == text.sha256 and me["consent_text"]["body"].startswith("Синтетический")
    assert _api(client, token, "athletes").status_code == 403  # без согласия данных детей нет

    body = {"text_id": text.pk, "text_sha256": text.sha256, "personal_data": True, "distribution": True}
    without_init = _api(client, token, "consent", method="post", data=body, content_type="application/json")
    assert without_init.status_code == 403  # согласие — только со свежим initData
    foreign = _api(
        client,
        token,
        "consent",
        method="post",
        data=body,
        content_type="application/json",
        HTTP_X_TELEGRAM_INIT_DATA=init_data(7999),
    )
    assert foreign.status_code == 403  # initData другого Telegram
    given = _api(
        client,
        token,
        "consent",
        method="post",
        data=body,
        content_type="application/json",
        HTTP_X_TELEGRAM_INIT_DATA=init_data(7001),
    )
    assert given.status_code == 200 and given.json()["state"] == "ready"
    assert given.json()["consent"]["distribution"] is True and given.json()["consent"]["health"] is False
    assert _api(client, token, "athletes").status_code == 200

    # отзыв доступа сотрудником — та же сессия сразу без данных
    access_services.revoke_access(d.user, None, world.orgs["KS"])
    assert _api(client, token, "athletes").status_code == 403
    assert _api(client, token, "me").json()["state"] == "revoked"


def test_consent_revoke_closes_data_immediately(world):
    _ready(world)
    client, response = _login(7001)
    token = response.json()["token"]
    assert _api(client, token, "athletes").status_code == 200
    revoked = _api(client, token, "consent-revoke", method="post")
    assert revoked.json()["state"] == "consent_required"
    assert _api(client, token, "athletes").status_code == 403


def test_session_end_and_unknown_token(world):
    _ready(world)
    client, response = _login(7001)
    token = response.json()["token"]
    assert _api(client, token, "session-end", method="post").status_code == 204
    assert _api(client, token, "me").status_code == 401
    assert _api(client, "garbage", "me").status_code == 401
    assert client.get(reverse("cabinet_api:me")).status_code == 401


def test_session_ttl_and_touch(world):
    token = session.create(user_id=1, tg_id=2, organization_id=3)
    assert session.lookup(token).tg_id == 2
    assert session.TTL_SECONDS == 30 * 60
    assert session.lookup("x" * 200) is None


# --- Данные ------------------------------------------------------------------------------------------------


def test_my_athletes_minimal_fields(world):
    d = _ready(world)
    client, response = _login(7001)
    token = response.json()["token"]
    athletes = _api(client, token, "athletes")
    assert athletes["Cache-Control"] == "no-store"
    [card] = athletes.json()
    assert card["id"] == d.athlete.pk and card["name"] == "Иван" and card["groups"] == ["ГруппаKS"]
    med = next(c for c in card["documents"] if c["type"] == "medical_certificate")
    assert med["status"] == "expiring" and med["valid_until"]  # сроки видны и без согласия на здоровье
    assert {c["type"]: c["status"] for c in card["documents"]}["insurance"] == "missing"
    assert card["next_training"]["location"] == "Снежный"
    assert set(card) == {"id", "name", "surname", "age", "groups", "documents", "next_training"}
    text = athletes.content.decode()
    assert "+7000" not in text and "x.pdf" not in text and "documents/" not in text  # ни контактов, ни файлов

    detail = _api(client, token, "athlete", d.athlete.pk).json()
    assert detail["representatives"] == ["мама"]  # доступ только у мамы; папа без учётной записи
    assert "phone" not in json.dumps(detail) and "Сергей" not in json.dumps(detail)
    trainings = _api(client, token, "athlete-trainings", d.athlete.pk).json()
    assert len(trainings) == 1 and trainings[0]["attendance"] == "unknown"


def test_foreign_athlete_is_404(world):
    d = _ready(world)
    client, response = _login(7001)
    token = response.json()["token"]
    for athlete_id in (d.stranger.pk, world.data["OT"].athlete.pk, 999999):
        assert _api(client, token, "athlete", athlete_id).status_code == 404
        assert _api(client, token, "athlete-trainings", athlete_id).status_code == 404


@pytest.mark.parametrize(
    "name,args",
    [("me", ()), ("athletes", ()), ("athlete", ("ks",)), ("athlete-trainings", ("ks",)), ("consent-revoke", ())],
)
def test_session_does_not_work_on_other_org_host(world, name, args):
    """Изоляция организаций на каждом эндпоинте: сессия ksclub на адресе другой организации — 401."""
    d = _ready(world)
    _, response = _login(7001)
    token = response.json()["token"]
    other = Client(HTTP_HOST=HOSTS["OT"])
    resolved = tuple(d.athlete.pk if a == "ks" else a for a in args)
    method = "post" if name == "consent-revoke" else "get"
    assert _api(other, token, name, *resolved, method=method).status_code == 401


def test_other_org_parent_sees_only_own(world):
    _ready(world, "OT")
    client, response = _login(7002, "OT")
    token = response.json()["token"]
    ids = [a["id"] for a in _api(client, token, "athletes").json()]
    assert ids == [world.data["OT"].athlete.pk]
    assert _api(client, token, "athlete", world.data["KS"].athlete.pk).status_code == 404


def test_suspended_membership_is_revoked(world):
    d = _ready(world)
    Membership.objects.filter(user=d.user, organization=world.orgs["KS"]).update(status=Membership.Status.SUSPENDED)
    client, response = _login(7001)
    assert response.json()["state"] == "revoked"


def test_closed_club_period_closes_athlete_and_cabinet(world):
    """BL-56: Кабинет — только для действующих членов клуба. Закрыли период — спортсмен 404, список пуст →
    «Доступ закрыт»; вернули в клуб — снова виден."""
    from school import clubs
    from tests.factories import make_member

    d = _ready(world)
    with organization_context(world.orgs["KS"]):
        sibling = Athlete.objects.create(person=Person.objects.create(surname="РебёнокKS", name="Ольга"))
        FamilyAthleteProfile.objects.create(family=d.family, athlete=sibling)
        make_member(sibling, world.orgs["KS"])
    client, response = _login(7001)
    token = response.json()["token"]
    assert _api(client, token, "athlete", d.athlete.pk).status_code == 200
    with organization_context(world.orgs["KS"]):
        clubs.close_period(clubs.open_membership(d.athlete), season_to="2025-2026")
    assert _api(client, token, "athlete", d.athlete.pk).status_code == 404
    assert [a["id"] for a in _api(client, token, "athletes").json()] == [sibling.pk]
    with organization_context(world.orgs["KS"]):
        clubs.close_period(clubs.open_membership(sibling), season_to="2025-2026")
    assert _api(client, token, "me").json()["state"] == "revoked"  # фронтенд: «Доступ закрыт»
    with organization_context(world.orgs["KS"]):
        clubs.open_period(d.athlete, clubs.organization_clubs(world.orgs["KS"])[0])
    assert _api(client, token, "athlete", d.athlete.pk).status_code == 200


# --- Контракт ----------------------------------------------------------------------------------------------


def _committed():
    return yaml.safe_load(Path(settings.BASE_DIR, "docs/api/cabinet-v1.openapi.yaml").read_text(encoding="utf-8"))


def test_contract_is_up_to_date():
    generated = generate()
    assert all(path.startswith("/api/cabinet/v1/") for path in generated["paths"])
    assert yaml.safe_load(yaml.safe_dump(generated, allow_unicode=True)) == _committed(), (
        "docs/api/cabinet-v1.openapi.yaml устарела: manage.py cabinet_schema --file docs/api/cabinet-v1.openapi.yaml"
    )


def test_responses_match_contract(world):
    from jsonschema import Draft202012Validator
    from referencing import Registry
    from referencing.jsonschema import DRAFT202012

    registry = Registry().with_resource("urn:cabinet-v1", DRAFT202012.create_resource(_committed()))

    def validate(component, data):
        Draft202012Validator({"$ref": f"urn:cabinet-v1#/components/schemas/{component}"}, registry=registry).validate(
            data
        )

    d = _ready(world)
    client, response = _login(7001)
    validate("Session", response.json())
    token = response.json()["token"]
    validate("Me", _api(client, token, "me").json())
    for card in _api(client, token, "athletes").json():
        validate("AthleteCard", card)
    validate("AthleteDetail", _api(client, token, "athlete", d.athlete.pk).json())
    for item in _api(client, token, "athlete-trainings", d.athlete.pk).json():
        validate("Training", item)
    validate("Error", _api(client, token, "athlete", d.stranger.pk).json())
