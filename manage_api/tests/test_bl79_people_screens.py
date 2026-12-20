"""BL-79: экраны менеджера по людям — API, права, изоляция организаций, нет ПДн в журнале. Данные синтетические."""

import datetime as dt
import json

import pytest
from django.urls import reverse

from bot.models import TelegramChat, TelegramParticipant
from federations.models import Competition, ExternalAthlete, FedSource, Protocol, RaceResult
from members.models import PersonDedupJob, PersonDuplicateCluster, PersonDuplicateItem, PersonMergeRedirect
from organizations.context import organization_context
from organizations.models import AuditLog, Membership
from school.models import Athlete, AthleteExternalLink, Family, FamilyAthleteProfile, FamilyMember, Person
from users.models import User

from .helpers import _athlete, _client, _user

pytestmark = pytest.mark.django_db

TG_PARENT = 900000101  # синтетические Telegram ID
PHONE = "+79990000101"


@pytest.fixture(autouse=True)
def bot(settings):
    settings.BOT_NAME = "test_bot"


@pytest.fixture
def manager(world):
    return _client(_user("m@example.test", world.orgs["KS"], "manager"))


def _url(name, *args):
    return reverse(f"manage_api:{name}", args=args)


def _post(client, name, *args, data=None):
    return client.post(_url(name, *args), json.dumps(data or {}), content_type="application/json")


def _family(world, tag="KS", **parent):
    with organization_context(world.orgs[tag]):
        mother = Person.objects.create(surname=f"Мама{tag}", name="Анна", **parent)
        father = Person.objects.create(surname=f"Папа{tag}", name="Иван")
        family = Family.objects.create(family_name=f"Семья{tag}", contact_person=mother)
        FamilyMember.objects.create(family=family, person=mother, relation="mother")
        FamilyMember.objects.create(family=family, person=father, relation="father")
        FamilyMember.objects.create(family=family, person=world.data[tag].athlete.person, relation="daughter")
        FamilyAthleteProfile.objects.create(family=family, athlete=world.data[tag].athlete)
    return mother, father, family


def _no_pd_in_audit(*values):
    payloads = json.dumps(list(AuditLog.objects.values_list("payload", flat=True)), ensure_ascii=False)
    for value in values:
        assert str(value) not in payloads


# --- «Готовы к Кабинету» -----------------------------------------------------------------------------------------


def test_ready_lists_contactable_representatives_without_account(world, manager):
    mother, father, _family_row = _family(world, telegram_id=TG_PARENT, phone=PHONE)
    _family(world, "OT", phone="+79990000202")

    rows = manager.get(_url("people-ready")).json()

    assert [r["person_id"] for r in rows] == [mother.pk]  # у папы нет контактов; другой клуб не виден
    row = rows[0]
    assert row["children"] == [{"id": world.data["KS"].athlete.pk, "name": "СпортсменKS Синтетик"}]
    assert row["has_telegram_id"] and row["has_phone"] and row["status"] == "none"


def test_ready_skips_existing_account_and_former_athletes(world, manager):
    mother, _father, _f = _family(world, telegram_id=TG_PARENT)
    User.objects.create(email="acc@example.test", tg_id=TG_PARENT)  # вошёл в бот, но не связан
    assert manager.get(_url("people-ready")).json() == []


def test_ready_invite_returns_link_and_whatsapp(world, manager):
    mother, _father, _f = _family(world, phone=PHONE)
    response = _post(manager, "people-ready-invite", mother.pk)
    assert response.status_code == 201
    body = response.json()
    assert "inv_" in body["link"]
    assert body["whatsapp"].startswith("https://wa.me/79990000101?text=")
    _no_pd_in_audit(PHONE, "79990000101")
    # после приглашения — уже не в списке
    assert manager.get(_url("people-ready")).json() == []


def test_ready_invite_isolated(world, manager):
    other_mother, _father, _f = _family(world, "OT", phone=PHONE)
    assert _post(manager, "people-ready-invite", other_mother.pk).status_code == 400


# --- «Почему не видит» -------------------------------------------------------------------------------------------


def test_visibility_steps(world, manager):
    mother, father, _f = _family(world, telegram_id=TG_PARENT)
    athlete = world.data["KS"].athlete

    data = manager.get(_url("athlete-visibility", athlete.pk)).json()

    assert data["is_member"] is True
    by_person = {r["person_id"]: r for r in data["representatives"]}
    mom, dad = by_person[mother.pk], by_person[father.pk]
    assert [s["ok"] for s in mom["steps"][:2]] == [True, False]  # контакт есть, учётной записи нет
    assert mom["reason"] == "не входил в бот" and "invite" in mom["actions"]
    assert dad["steps"][0]["ok"] is False and "via_other" in dad["actions"]


def test_visibility_active_parent_sees(world, manager):
    from consents import services as consents

    mother, _father, _f = _family(world, telegram_id=TG_PARENT)
    org = world.orgs["KS"]
    user = User.objects.create(email="mom@example.test", tg_id=TG_PARENT, is_approved=True)
    Membership.objects.update_or_create(
        user=user, organization=org, defaults={"person": mother, "status": Membership.Status.ACTIVE}
    )
    data = manager.get(_url("athlete-visibility", world.data["KS"].athlete.pk)).json()
    mom = next(r for r in data["representatives"] if r["person_id"] == mother.pk)
    steps = {s["key"]: s for s in mom["steps"]}
    assert list(steps) == ["contact", "account", "access", "consent", "period", "sees"]
    assert steps["account"]["ok"] and steps["access"]["ok"] and steps["period"]["ok"]
    given = consents.scope_for(user, org).state == "given"
    assert steps["consent"]["ok"] is given and steps["sees"]["ok"] is given
    assert mom["actions"] == []


def test_visibility_other_org_404(world, manager):
    assert manager.get(_url("athlete-visibility", world.data["OT"].athlete.pk)).status_code == 404


# --- Подсказки ---------------------------------------------------------------------------------------------------


def _participant(user_id, username="", first="Синт"):
    chat, _ = TelegramChat.objects.get_or_create(chat_id=-100500, defaults={"title": "Синтетический чат"})
    return TelegramParticipant.objects.create(chat=chat, user_id=user_id, username=username, first_name=first)


def test_telegram_hint_accept_links_participant_without_access(world, manager):
    mother, _father, _f = _family(world, telegram_id=TG_PARENT)
    part = _participant(TG_PARENT)
    _participant(900000999)  # чужой участник — не подсказка

    hints = manager.get(_url("people-hints")).json()["hints"]
    (hint,) = [h for h in hints if h["kind"] == "telegram"]
    assert hint["person_id"] == mother.pk and hint["ref"] == str(part.pk)

    done = _post(manager, "people-hint-action", "accept", data={k: hint[k] for k in ("kind", "ref", "person_id")})
    assert done.status_code == 200
    part.refresh_from_db()
    assert part.linked_person_id == mother.pk
    assert not Membership.objects.filter(person=mother).exists()  # доступ не выдан
    assert manager.get(_url("people-hints")).json()["hints"] == []
    _no_pd_in_audit(TG_PARENT)


def test_hint_by_username_and_dismiss(world, manager):
    mother, _father, _f = _family(world, telegram="synthetic_mom")
    _participant(900000102, username="Synthetic_Mom")
    (hint,) = manager.get(_url("people-hints")).json()["hints"]
    assert hint["detail"] == "совпал ник"
    assert (
        _post(
            manager, "people-hint-action", "dismiss", data={k: hint[k] for k in ("kind", "ref", "person_id")}
        ).status_code
        == 200
    )
    assert manager.get(_url("people-hints")).json()["hints"] == []
    bad = _post(manager, "people-hint-action", "accept", data={k: hint[k] for k in ("kind", "ref", "person_id")})
    assert bad.status_code == 400


def test_federation_hints_rank_accept(world, manager):
    org = world.orgs["KS"]
    athlete = world.data["KS"].athlete
    source = FedSource.objects.get(code="fgsspb")
    ext = ExternalAthlete.objects.create(
        source=source, external_id="h1", full_name="СпортсменKS Синтетик", birth_year=2013, team="Другая СШ"
    )
    competition = Competition.objects.create(
        source=source, external_id="c1", title="Синтетический старт", date_start=dt.date(2026, 1, 10)
    )
    protocol = Protocol.objects.create(source=source, competition=competition, external_id="p1")
    RaceResult.objects.create(protocol=protocol, version=1, row_index=1, athlete=ext, name_raw="x", rank_achieved="1ю")
    AthleteExternalLink.all_objects.create(organization=org, athlete=athlete, external_athlete=ext)

    hints = {h["kind"]: h for h in manager.get(_url("people-hints")).json()["hints"]}
    assert set(hints) == {"fed_year", "fed_rank", "fed_team"}
    assert hints["fed_year"]["can_accept"] is False
    year = hints["fed_year"]
    assert (
        _post(
            manager, "people-hint-action", "accept", data={k: year[k] for k in ("kind", "ref", "person_id")}
        ).status_code
        == 400
    )

    rank = hints["fed_rank"]
    assert (
        _post(
            manager, "people-hint-action", "accept", data={k: rank[k] for k in ("kind", "ref", "person_id")}
        ).status_code
        == 200
    )
    assert Athlete.all_objects.get(pk=athlete.pk).rank == "1ю"


# --- Кандидаты федерации -----------------------------------------------------------------------------------------


def test_federation_candidates_screen(world, manager):
    source = FedSource.objects.get(code="fgsspb")
    ext = ExternalAthlete.objects.create(
        source=source, external_id="fc", full_name="СпортсменKS Синтетик", birth_year=2014, team="Чужая"
    )
    ExternalAthlete.objects.create(source=source, external_id="fo", full_name="СпортсменOT Синтетик", birth_year=2014)
    rows = manager.get(_url("people-federation")).json()["rows"]
    assert [r["athlete_id"] for r in rows] == [world.data["KS"].athlete.pk]  # бывший и чужой клуб — нет
    assert rows[0]["candidates"][0]["external_athlete_id"] == ext.pk


# --- Дубли -------------------------------------------------------------------------------------------------------


def test_namesakes_merge_dry_run_and_real(world, manager):
    org = world.orgs["KS"]
    keep = world.data["KS"].athlete
    with organization_context(org):
        drop = _athlete("СпортсменKS", org, born=None)

    data = manager.get(_url("people-duplicates")).json()
    (group,) = data["namesakes"]
    assert {p["person_id"] for p in group["people"]} == {keep.person_id, drop.person_id}

    body = {"keep_person_id": keep.person_id, "drop_person_id": drop.person_id}
    dry = _post(manager, "people-merge", data={**body, "dry_run": True})
    assert dry.status_code == 200 and dry.json()["dry_run"] is True
    assert not PersonMergeRedirect.all_objects.filter(source_person_id=drop.person_id).exists()

    real = _post(manager, "people-merge", data={**body, "dry_run": False})
    assert real.status_code == 200
    assert PersonMergeRedirect.all_objects.filter(source_person_id=drop.person_id, is_active=True).exists()
    assert manager.get(_url("people-duplicates")).json()["namesakes"] == []


def test_namesakes_dismiss_and_isolation(world, manager):
    org = world.orgs["KS"]
    with organization_context(org):
        twin = _athlete("СпортсменKS", org, born=None)
    ids = [world.data["KS"].athlete.person_id, twin.person_id]
    assert _post(manager, "people-duplicates-dismiss", data={"person_ids": ids}).status_code == 200
    assert manager.get(_url("people-duplicates")).json()["namesakes"] == []
    foreign = [world.data["OT"].athlete.person_id, twin.person_id]
    assert _post(manager, "people-duplicates-dismiss", data={"person_ids": foreign}).status_code == 400
    merge_foreign = {"keep_person_id": twin.person_id, "drop_person_id": world.data["OT"].athlete.person_id}
    assert _post(manager, "people-merge", data={**merge_foreign, "dry_run": True}).status_code == 400


def test_clusters_list_merge_skip(world, manager):
    org = world.orgs["KS"]
    with organization_context(org):
        a = Person.objects.create(surname="Дубль", name="Синтетик", date_of_birth=dt.date(2015, 1, 1))
        b = Person.objects.create(surname="Дубль", name="Синтетик", date_of_birth=dt.date(2015, 1, 1))
        job = PersonDedupJob.objects.create()
        cluster = PersonDuplicateCluster.objects.create(job=job, confidence=90, reason_summary="ФИО и дата")
        PersonDuplicateItem.objects.create(cluster=cluster, person=a, is_suggested_master=True)
        PersonDuplicateItem.objects.create(cluster=cluster, person=b)
        other = PersonDuplicateCluster.objects.create(job=job, confidence=50)

    (row,) = manager.get(_url("people-duplicates")).json()["clusters"]
    assert row["id"] == cluster.pk and [p["suggested"] for p in row["people"]] == [True, False]

    body = {"keep_person_id": a.pk, "drop_person_id": b.pk, "cluster_id": cluster.pk, "dry_run": False}
    assert _post(manager, "people-merge", data=body).status_code == 200
    cluster.refresh_from_db()
    assert cluster.status == PersonDuplicateCluster.STATUS_MERGED
    assert _post(manager, "people-duplicates-dismiss", data={"cluster_id": other.pk}).status_code == 200
    other.refresh_from_db()
    assert other.status == PersonDuplicateCluster.STATUS_SKIPPED


# --- Права -------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "name,args",
    [
        ("people-ready", ()),
        ("people-hints", ()),
        ("people-federation", ()),
        ("people-duplicates", ()),
    ],
)
def test_parent_forbidden(world, name, args):
    parent = _client(_user("p@example.test", world.orgs["KS"]))
    assert parent.get(_url(name, *args)).status_code == 403
    assert _client(None).get(_url(name, *args)).status_code in (401, 403)
