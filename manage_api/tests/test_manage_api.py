"""BL-58: API кабинета менеджера — права (аноним, родитель, тренер — нет; менеджер, админ, суперпользователь — да),
изоляция двух организаций, 404 на чужого, статусы документов словами, сезон, страница /manage/, контракт.
Данные синтетические."""

import datetime as dt
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from django.conf import settings
from django.core.cache import cache
from django.test import Client
from django.urls import reverse

from manage_api.roster import age_group, status_text
from manage_api.schema import generate
from organizations.context import organization_context
from organizations.models import Membership, Organization, OrgDomain, OrgRole, RoleAssignment
from school import clubs, seasons
from school.models import Athlete, AthleteDocument, Document, DocumentType, Person
from tests.factories import make_member
from users.models import User

pytestmark = pytest.mark.django_db
HOSTS = {"KS": "ksclub.ru", "OT": "other.example"}


def _athlete(surname, org, *, member=True, born=dt.date(2014, 2, 3)):
    athlete = Athlete.objects.create(
        person=Person.objects.create(surname=surname, name="Синтетик", date_of_birth=born, gender="female")
    )
    if member:
        make_member(athlete, org)
    return athlete


def _user(email, org, role=None, *, superuser=False):
    user = User.objects.create(email=email, is_approved=True, is_superuser=superuser, is_staff=superuser)
    membership, _ = Membership.objects.get_or_create(
        user=user, organization=org, defaults={"status": Membership.Status.ACTIVE}
    )
    if role:
        RoleAssignment.objects.get_or_create(membership=membership, role=OrgRole.objects.get(code=role))
    return user


@pytest.fixture
def world(settings):
    settings.ALLOWED_HOSTS = ["*"]
    settings.ORGS_ENFORCE_SCOPING = True
    settings.ORGS_ROLES_SOURCE = "memberships"
    settings.SITE_STAFF_ONLY = True
    cache.clear()
    ks = Organization.objects.get(slug="ksclub")
    other = Organization.objects.create(slug="otherclub", name="Другой клуб")
    OrgDomain.objects.create(organization=other, host=HOSTS["OT"])
    data = {}
    for org, tag in ((ks, "KS"), (other, "OT")):
        with organization_context(org):
            athlete = _athlete(f"Спортсмен{tag}", org)
            former = _athlete(f"Бывший{tag}", org)
            clubs.close_period(clubs.open_membership(former), season_to=seasons.shift(seasons.current_season(), -1))
            data[tag] = SimpleNamespace(athlete=athlete, former=former)
    yield SimpleNamespace(orgs={"KS": ks, "OT": other}, data=data)
    cache.clear()


def _client(user, host="KS"):
    client = Client(HTTP_HOST=HOSTS[host])
    if user is not None:
        client.force_login(user)
    return client


def _get(client, name, *args, **params):
    return client.get(reverse(f"manage_api:{name}", args=args), params)


@pytest.mark.parametrize(
    ("role", "superuser", "expected"),
    [
        (None, False, 403),  # родитель / член без роли
        ("coach", False, 403),  # вид тренера выключен (BL-60)
        ("competition_secretary", False, 403),
        ("manager", False, 200),
        ("admin", False, 200),
        ("owner", False, 200),
        (None, True, 200),
    ],
)
def test_permissions(world, role, superuser, expected):
    user = _user("u@example.test", world.orgs["KS"], role, superuser=superuser)
    client = _client(user)
    for name, args in (("me", ()), ("roster", ()), ("athlete", (world.data["KS"].athlete.pk,))):
        response = _get(client, name, *args)
        assert response.status_code == expected, (name, response.status_code)
        assert response["Cache-Control"] == "no-store"


def test_anonymous_denied(world):
    assert _get(_client(None), "roster").status_code == 403


def test_roster_is_current_members_only_and_isolated(world):
    manager = _user("m@example.test", world.orgs["KS"], "manager")
    data = _get(_client(manager), "roster").json()
    assert [r["surname"] for r in data["rows"]] == ["СпортсменKS"]
    assert data["read_only"] is False and data["summary"]["total"] == 1
    # тот же менеджер на домене чужой организации — не сотрудник там
    assert _get(_client(manager, "OT"), "roster").status_code == 403


def test_previous_season_includes_former(world):
    manager = _user("m@example.test", world.orgs["KS"], "manager")
    previous = seasons.shift(seasons.current_season(), -1)
    data = _get(_client(manager), "roster", season=previous).json()
    assert data["read_only"] is True
    assert {r["surname"] for r in data["rows"]} >= {"БывшийKS"}
    assert "БывшийOT" not in {r["surname"] for r in data["rows"]}
    # будущий или мусорный сезон — текущий
    assert _get(_client(manager), "roster", season="2099-2100").json()["season"] == seasons.current_season()
    assert _get(_client(manager), "roster", season="abc").json()["season"] == seasons.current_season()


def test_foreign_athlete_is_404(world):
    manager = _user("m@example.test", world.orgs["KS"], "manager")
    client = _client(manager)
    assert _get(client, "athlete", world.data["KS"].athlete.pk).status_code == 200
    assert _get(client, "athlete", world.data["KS"].former.pk).status_code == 200  # бывший своего клуба
    assert _get(client, "athlete", world.data["OT"].athlete.pk).status_code == 404
    assert _get(client, "athlete", 10**9).status_code == 404


def test_card_has_periods_and_journal(world):
    manager = _user("m@example.test", world.orgs["KS"], "manager")
    card = _get(_client(manager), "athlete", world.data["KS"].former.pk).json()
    assert card["is_member"] is False
    assert len(card["periods"]) == 1 and card["periods"][0]["is_open"] is False
    assert {j["action"] for j in card["journal"]} >= {"club_membership_close"}


def test_document_status_words(world):
    today = dt.date(2026, 12, 19)
    with organization_context(world.orgs["KS"]):
        athlete = world.data["KS"].athlete
        file = Document.objects.create(file="documents/synthetic.pdf", original_name="synthetic.pdf")
        med = AthleteDocument.objects.create(
            athlete=athlete,
            document=file,
            doc_type=DocumentType.MED_CERT,
            valid_until=dt.date(2027, 5, 1),
            is_actual=True,
        )
        paper = AthleteDocument.objects.create(
            athlete=athlete,
            document=None,
            doc_type=DocumentType.BIRTH_CERTIFICATE,
            paper_original=True,
            is_actual=True,
        )
        no_date = AthleteDocument.objects.create(
            athlete=athlete, document=None, doc_type=DocumentType.INSURANCE, is_actual=True
        )
    assert status_text(DocumentType.MED_CERT, med, today) == "до 01.05.2027"
    assert status_text(DocumentType.MED_CERT, med, dt.date(2027, 4, 20)) == "истекает 01.05"
    assert status_text(DocumentType.MED_CERT, med, dt.date(2027, 6, 1)) == "истёк 01.05.2027"
    assert status_text(DocumentType.BIRTH_CERTIFICATE, paper, today) == "есть у клуба, файла нет"
    assert status_text(DocumentType.INSURANCE, no_date, today) == "срок не указан · есть у клуба, файла нет"
    assert status_text(DocumentType.OMS, None, today) == "нет документа"

    manager = _user("m@example.test", world.orgs["KS"], "manager")
    data = _get(_client(manager), "roster").json()
    row = data["rows"][0]
    assert row["attention"] is True and row["no_file"] is True
    by_type = {d["type"]: d for d in row["documents"]}
    assert by_type["birth_certificate"]["has_file"] is False
    assert by_type["oms"]["status"] == "missing"


def test_age_group_pairs():
    assert age_group(dt.date(2013, 1, 1)) == age_group(dt.date(2014, 12, 31)) == "2013–2014"
    assert age_group(None) == "Без даты рождения"


def test_me_features(world):
    superuser = _user("s@example.test", world.orgs["KS"], superuser=True)
    manager = _user("m@example.test", world.orgs["KS"], "manager")
    assert _get(_client(superuser), "me").json()["features"]["legacy_site"] is True
    me = _get(_client(manager), "me").json()
    assert me["features"]["legacy_site"] is False
    assert me["features"]["coach_view"] is False and me["features"]["file_delete"] is False
    assert me["user"]["roles"] == ["manager"]
    assert me["current_season"]["value"] == seasons.current_season()


# --- Страница /manage/ -------------------------------------------------------------------------------------


def test_shell_access(world, settings, tmp_path):
    settings.LIVE_FRONTEND_DIR = tmp_path
    assert _client(None).get("/manage/").status_code == 302
    parent = _user("p@example.test", world.orgs["KS"])
    assert _client(parent).get("/manage/").status_code == 403
    manager = _user("m@example.test", world.orgs["KS"], "manager")
    assert _client(manager).get("/manage/roster").status_code == 503  # сборки нет
    (tmp_path / "manage.html").write_text("<!doctype html><div id=root></div>", encoding="utf-8")
    response = _client(manager).get("/manage/athletes/1")
    assert response.status_code == 200
    assert response["Referrer-Policy"] == "no-referrer"
    assert "csrftoken" in response.cookies


# --- Контракт ----------------------------------------------------------------------------------------------


def _committed():
    return yaml.safe_load(Path(settings.BASE_DIR, "docs/api/manage-v1.openapi.yaml").read_text(encoding="utf-8"))


def test_contract_is_up_to_date():
    generated = generate()
    assert all(path.startswith("/api/manage/v1/") for path in generated["paths"])
    assert yaml.safe_load(yaml.safe_dump(generated, allow_unicode=True)) == _committed(), (
        "docs/api/manage-v1.openapi.yaml устарела: manage.py manage_schema --file docs/api/manage-v1.openapi.yaml"
    )


def test_responses_match_contract(world):
    from jsonschema import Draft202012Validator
    from referencing import Registry
    from referencing.jsonschema import DRAFT202012

    registry = Registry().with_resource("urn:manage-v1", DRAFT202012.create_resource(_committed()))

    def validate(component, data):
        Draft202012Validator({"$ref": f"urn:manage-v1#/components/schemas/{component}"}, registry=registry).validate(
            data
        )

    manager = _user("m@example.test", world.orgs["KS"], "manager")
    client = _client(manager)
    validate("Me", _get(client, "me").json())
    validate("Roster", _get(client, "roster").json())
    validate("AthleteCard", _get(client, "athlete", world.data["KS"].former.pk).json())
    validate("Error", _get(client, "athlete", world.data["OT"].athlete.pk).json())
