"""BL-66: единый grant, create_representative с проверкой дублей, автопривязка только по Telegram ID, «Дать доступ»
в карточке /manage/, отчёт о членах семьи без человека. Данные синтетические."""

import io
import json
from types import SimpleNamespace

import pytest
from django.core.cache import cache
from django.core.management import CommandError, call_command
from django.test import Client
from django.urls import reverse

from access import representatives, services
from access.models import RepresentativeInvitation
from bot.models import TelegramChat, TelegramParticipant
from organizations.context import organization_context
from organizations.models import AuditLog, Membership, Organization, OrgDomain, OrgRole, RoleAssignment
from school.models import Athlete, Family, FamilyAthleteProfile, FamilyMember, Person
from tests.factories import make_member
from users.models import User, UserAthleteLink, UserPersonLink, UserPersonLinkStatus

pytestmark = pytest.mark.django_db
HOSTS = {"KS": "ksclub.ru", "OT": "other.example"}


def _family(tag):
    parent = Person.objects.create(surname=f"Тестова{tag}", name="Алёна", gender="female")
    child = Person.objects.create(surname=f"Тестов{tag}", name="Иван", gender="male")
    athlete = Athlete.objects.create(person=child)
    family = Family.objects.create(family_name=f"Тестовы{tag}", contact_person=parent)
    FamilyMember.objects.create(family=family, person=parent, relation="mother")
    FamilyMember.objects.create(family=family, person=child, relation="son")
    FamilyAthleteProfile.objects.create(family=family, athlete=athlete)
    return SimpleNamespace(parent=parent, child=child, athlete=athlete, family=family)


@pytest.fixture
def world(settings):
    settings.ALLOWED_HOSTS = ["*"]
    settings.ORGS_ENFORCE_SCOPING = True
    settings.ORGS_ROLES_SOURCE = "memberships"
    settings.SITE_STAFF_ONLY = True
    settings.BOT_NAME = "@test_bot"
    cache.clear()
    ks = Organization.objects.get(slug="ksclub")
    other = Organization.objects.create(slug="otherclub", name="Другой клуб")
    OrgDomain.objects.create(organization=other, host=HOSTS["OT"])
    data = {}
    for org, tag in ((ks, "KS"), (other, "OT")):
        with organization_context(org):
            data[tag] = _family(tag)
            make_member(data[tag].athlete, org)
    yield SimpleNamespace(orgs={"KS": ks, "OT": other}, data=data)
    cache.clear()


def _staff(email, org, role):
    user = User.objects.create(email=email, is_approved=True)
    membership, _ = Membership.objects.get_or_create(
        user=user, organization=org, defaults={"status": Membership.Status.ACTIVE}
    )
    if role:
        RoleAssignment.objects.get_or_create(membership=membership, role=OrgRole.objects.get(code=role))
    return user


def _client(user, host="KS"):
    client = Client(HTTP_HOST=HOSTS[host])
    if user is not None:
        client.force_login(user)
    return client


def _bot_user(tg_id, username=""):
    return User.objects.create(
        email=f"{tg_id}@autogen.local", tg_id=tg_id, tg_first_name="Алёна", tg_username=username
    )


def _start(tg_id, username=""):
    from users.services.linking import UserTelegramProfile, ensure_user_for_start

    profile = UserTelegramProfile(tg_id=tg_id, first_name="Алёна", last_name="", username=username, phone="")
    return ensure_user_for_start(profile, None)[0]


# --- grant ----------------------------------------------------------------------------------------------------


def test_grant_is_single_path_and_idempotent(world):
    d = world.data["KS"]
    user = _bot_user(7100001)
    assert services.grant(user, d.parent, actor=None, reason="card") is True
    assert services.grant(user, d.parent, actor=None, reason="card") is False  # повтор ничего не меняет
    membership = Membership.objects.get(user=user, organization=world.orgs["KS"])
    assert membership.status == Membership.Status.ACTIVE and membership.person == d.parent
    assert UserPersonLink.objects.get(user=user).status == UserPersonLinkStatus.APPROVED
    assert not UserAthleteLink.objects.filter(user=user).exists()
    assert AuditLog.objects.filter(action="access_granted", target_id=str(user.pk)).count() == 1


def test_start_auto_approves_only_by_exact_telegram_id(world):
    d = world.data["KS"]
    with organization_context(world.orgs["KS"]):
        d.parent.telegram_id = 7100002
        d.parent.telegram = "https://t.me/samenick"
        d.parent.save()
    user = _start(7100002)
    assert Membership.objects.get(user=user, organization=world.orgs["KS"]).person == d.parent
    entry = AuditLog.objects.get(action="access_granted", target_id=str(user.pk))
    assert entry.payload["reason"] == "telegram_id_exact"
    # повторный /start не пишет журнал заново
    _start(7100002)
    assert AuditLog.objects.filter(action="access_granted", target_id=str(user.pk)).count() == 1

    # совпадение по нику — только подсказка, доступа нет
    other = _start(7100003, username="samenick")
    assert not Membership.objects.filter(user=other, status=Membership.Status.ACTIVE, person=d.parent).exists()
    assert UserPersonLink.objects.get(user=other).status == UserPersonLinkStatus.PENDING


# --- create_representative ----------------------------------------------------------------------------------


def test_create_representative_reuses_duplicates(world):
    with organization_context(world.orgs["KS"]):
        d = world.data["KS"]
        same_name = representatives.create_representative(
            d.family, surname="ТЕСТОВАKS", name="Алена", relation="mother"
        )  # регистр и «ё» не важны
        assert same_name.person == d.parent and not same_name.person_created and not same_name.member_created

        created = representatives.create_representative(
            d.family, surname="Тестов", name="Пётр", relation="father", tg_id=7100010
        )
        assert created.person_created and created.person.gender == "male" and created.person.telegram_id == 7100010

        # тот же Telegram ID в другой семье — тот же человек, новый член семьи
        family2 = Family.objects.create(family_name="Вторая")
        again = representatives.create_representative(
            family2, surname="Другой", name="Человек", relation="father", tg_id=7100010
        )
        assert again.person == created.person and again.member_created and not again.person_created

        with pytest.raises(services.AccessError):
            representatives.create_representative(d.family, surname="Х", name="У", relation="son")
        with pytest.raises(services.AccessError):
            representatives.create_representative(d.family, surname="", name="", relation="mother")
    assert AuditLog.objects.filter(action="access_representative_created").count() == 2


# --- resolve_telegram -----------------------------------------------------------------------------------------


def test_resolve_telegram_inputs(world):
    _bot_user(7100020, username="known_parent")
    chat = TelegramChat.objects.create(chat_id=-100555, title="Синтетический чат")
    TelegramParticipant.objects.create(chat=chat, user_id=7100021, username="chat_parent", first_name="Ч")

    by_id = representatives.resolve_telegram("7100020")
    assert by_id.kind == "id" and by_id.tg_id == 7100020 and by_id.candidates[0].has_account
    assert representatives.resolve_telegram("tg://user?id=7100099").tg_id == 7100099
    unknown = representatives.resolve_telegram("7100099")
    assert unknown.kind == "id" and unknown.candidates == []

    nick = representatives.resolve_telegram("https://t.me/Known_Parent")
    assert nick.kind == "username" and nick.tg_id is None  # ник не даёт ID без подтверждения
    assert [c.tg_id for c in nick.candidates] == [7100020]
    chat_nick = representatives.resolve_telegram("@chat_parent")
    assert chat_nick.candidates[0].tg_id == 7100021 and chat_nick.candidates[0].source == "chat"
    assert representatives.resolve_telegram("").kind == "invalid"


# --- API карточки --------------------------------------------------------------------------------------------


def _give(client, athlete_id, payload):
    return client.post(
        reverse("manage_api:athlete-access", args=[athlete_id]), json.dumps(payload), content_type="application/json"
    )


def test_card_give_access_existing_user_and_invitation(world):
    d = world.data["KS"]
    manager = _client(_staff("m@example.test", world.orgs["KS"], "manager"))
    card = manager.get(reverse("manage_api:athlete", args=[d.athlete.pk])).json()
    rep = card["representatives"][0]
    assert rep["person_id"] == d.parent.pk and rep["status"] == "none" and rep["status_label"]

    resolved = manager.get(reverse("manage_api:athlete-access-resolve", args=[d.athlete.pk]), {"q": "7100030"})
    assert resolved.json()["kind"] == "id"

    # пользователь бота есть → доступ сразу
    user = _bot_user(7100030)
    response = _give(manager, d.athlete.pk, {"tg_id": 7100030, "person_id": d.parent.pk})
    assert response.status_code == 200, response.content
    body = response.json()
    assert body["status"] == "granted" and body["link"] == ""
    assert body["card"]["representatives"][0]["status"] == "active"
    assert Membership.objects.get(user=user, organization=world.orgs["KS"]).person == d.parent
    d.parent.refresh_from_db()
    assert d.parent.telegram_id == 7100030

    # новый представитель, боту не писал → приглашение; «Старт» с этим ID → доступ автоматически
    response = _give(
        manager, d.athlete.pk, {"tg_id": 7100031, "surname": "Тестов", "name": "Пётр", "relation": "father"}
    )
    body = response.json()
    assert body["status"] == "invited" and body["link"].startswith("https://t.me/test_bot?start=inv_")
    assert body["qr"].startswith("data:image/svg+xml")
    father = Person.all_objects.get(telegram_id=7100031)
    assert RepresentativeInvitation.all_objects.filter(person=father).exists()
    started = _start(7100031)
    assert Membership.objects.get(user=started, organization=world.orgs["KS"]).person == father


def test_card_give_access_errors_and_isolation(world):
    d, foreign = world.data["KS"], world.data["OT"]
    manager = _client(_staff("m@example.test", world.orgs["KS"], "manager"))
    with organization_context(world.orgs["KS"]):
        stranger = Person.objects.create(surname="Чужой", name="Взрослый", gender="male", telegram_id=7100040)
    # не представитель этого спортсмена
    assert _give(manager, d.athlete.pk, {"tg_id": 7100041, "person_id": stranger.pk}).status_code == 400
    # ID уже записан у другого человека
    assert _give(manager, d.athlete.pk, {"tg_id": 7100040, "person_id": d.parent.pk}).status_code == 400
    # спортсмен другой организации
    assert _give(manager, foreign.athlete.pk, {"tg_id": 7100042, "person_id": foreign.parent.pk}).status_code == 404
    url = reverse("manage_api:athlete-access-resolve", args=[foreign.athlete.pk])
    assert manager.get(url, {"q": "1"}).status_code == 404
    # без роли и без входа
    parent = _client(_staff("p@example.test", world.orgs["KS"], None))
    assert _give(parent, d.athlete.pk, {"tg_id": 7100043, "person_id": d.parent.pk}).status_code == 403
    assert _give(_client(None), d.athlete.pk, {"tg_id": 7100043, "person_id": d.parent.pk}).status_code in (401, 403)
    assert not Person.all_objects.filter(telegram_id=7100043).exists()


def test_options_have_relations(world):
    manager = _client(_staff("m@example.test", world.orgs["KS"], "manager"))
    relations = {r["value"] for r in manager.get(reverse("manage_api:options")).json()["relations"]}
    assert relations == set(services.REPRESENTATIVE_RELATIONS)


# --- Отчёт о членах семьи без человека ----------------------------------------------------------------------------


def test_orphan_family_members_report_only(world):
    with organization_context(world.orgs["KS"]):
        orphan = FamilyMember.objects.create(family=world.data["KS"].family, person=None, relation="father")
    with organization_context(world.orgs["OT"]):
        FamilyMember.objects.create(family=world.data["OT"].family, person=None, relation="mother")
    out = io.StringIO()
    call_command("orphan_family_members", "--org", "ksclub", "--dry-run", stdout=out)
    text = out.getvalue()
    assert "без человека: 1" in text and f"pk={orphan.pk}" in text and "father: 1" in text
    with pytest.raises(CommandError):
        call_command("orphan_family_members", "--org", "ksclub")
    assert FamilyMember.all_objects.filter(pk=orphan.pk).exists()
