"""BL-35, BL-36: страница «Доступ» и приглашение представителя. Данные синтетические."""

from datetime import timedelta
from types import SimpleNamespace

import pytest
from django.core.cache import cache
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from access import services
from access.models import RepresentativeInvitation
from access.views import bot_start_link
from organizations.context import organization_context
from organizations.models import AuditLog, Membership, Organization, OrgDomain
from school.models import Athlete, Family, FamilyAthleteProfile, FamilyMember, Person
from users.models import User, UserAthleteLink, UserPersonLink, UserPersonLinkStatus

pytestmark = pytest.mark.django_db

HOSTS = {"KS": "ksclub.ru", "OT": "other.example"}


def _family(tag):
    parent = Person.objects.create(surname=f"Тестова{tag}", name="Анна")
    child = Person.objects.create(surname=f"Тестов{tag}", name="Иван")
    athlete = Athlete.objects.create(person=child)
    family = Family.objects.create(family_name=f"Тестовы{tag}", contact_person=parent)
    FamilyMember.objects.create(family=family, person=parent, relation="mother")
    FamilyMember.objects.create(family=family, person=child, relation="son")
    FamilyAthleteProfile.objects.create(family=family, athlete=athlete)
    return SimpleNamespace(parent=parent, child=child, athlete=athlete, family=family)


@pytest.fixture
def orgs(settings):
    settings.ALLOWED_HOSTS = ["*"]
    settings.ORGS_ROLES_SOURCE = "legacy"
    settings.ORGS_ENFORCE_SCOPING = True
    settings.BOT_NAME = "@test_bot"
    cache.clear()
    ks = Organization.objects.get(slug="ksclub")
    other = Organization.objects.create(slug="otherclub", name="Другой клуб")
    OrgDomain.objects.create(organization=other, host=HOSTS["OT"])
    data = {}
    for org, tag in ((ks, "KS"), (other, "OT")):
        with organization_context(org):
            data[tag] = _family(tag)
    superuser = User.objects.create(email="su-access@example.com", is_staff=True, is_superuser=True, is_approved=True)
    yield SimpleNamespace(orgs={"KS": ks, "OT": other}, data=data, superuser=superuser)
    cache.clear()


def _client(user, tag="KS"):
    client = Client(HTTP_HOST=HOSTS[tag])
    if user is not None:
        client.force_login(user)
    return client


def _parent_user(tg_id=5550001):
    return User.objects.create(email=f"{tg_id}@autogen.local", tg_id=tg_id, tg_first_name="Анна")


# --- Страница: доступ ------------------------------------------------------------------------------------------


@pytest.mark.parametrize("role", ["anonymous", "approved", "admin_staff"])
def test_page_only_for_superuser(orgs, role):
    user = None
    if role == "approved":
        user = User.objects.create(email="p@example.com", is_approved=True)
    elif role == "admin_staff":
        user = User.objects.create(email="staff@example.com", is_approved=True, is_staff=True)
    response = _client(user).get(reverse("access:page"))
    assert response.status_code in (302, 403)
    post = _client(user).post(reverse("access:action", args=["invite"]), {"person_id": orgs.data["KS"].parent.pk})
    assert post.status_code in (302, 403)
    assert not RepresentativeInvitation.all_objects.exists()


def test_superuser_sees_own_org_families_only(orgs):
    response = _client(orgs.superuser, "KS").get(reverse("access:page"))
    assert response.status_code == 200
    assert response["Cache-Control"].startswith("max-age=0") or "no-cache" in response["Cache-Control"]
    html = response.content.decode()
    assert "ТестовыKS" in html and "ТестовыOT" not in html
    assert 'data-status="none"' in html


def test_other_org_person_cannot_be_invited(orgs):
    response = _client(orgs.superuser, "KS").post(
        reverse("access:action", args=["invite"]), {"person_id": orgs.data["OT"].parent.pk}
    )
    assert response.status_code == 404
    assert not RepresentativeInvitation.all_objects.exists()


# --- Приглашение -----------------------------------------------------------------------------------------------


def test_invite_shows_link_once_and_stores_only_hash(orgs):
    d = orgs.data["KS"]
    client = _client(orgs.superuser)
    client.post(reverse("access:action", args=["invite"]), {"person_id": d.parent.pk, "family_id": d.family.pk})
    invitation = RepresentativeInvitation.all_objects.get()
    page = client.get(reverse("access:page")).content.decode()
    assert "https://t.me/test_bot?start=inv_" in page and "data:image/svg+xml;base64," in page
    token = page.split("?start=inv_")[1].split("<")[0].strip()
    assert len(f"inv_{token}") <= 64
    assert invitation.token_hash == services.token_hash(token) and token not in invitation.token_hash
    assert invitation.expires_at - timezone.now() > timedelta(days=6, hours=23)
    again = client.get(reverse("access:page")).content.decode()
    assert "?start=inv_" not in again  # показывается один раз
    assert 'data-status="invited"' in again
    assert AuditLog.objects.filter(action="access_invitation_created", actor=orgs.superuser).exists()


def test_accept_grants_access_to_family_children(orgs):
    d = orgs.data["KS"]
    with organization_context(orgs.orgs["KS"]):
        invitation, token = services.create_invitation(d.parent, family=d.family, actor=orgs.superuser)
    preview = services.preview(invitation)
    assert preview.representative == "Анна ТестоваKS" and preview.relation == "мама" and preview.children == ["Иван"]
    user = _parent_user()
    services.accept_invitation(token, user)
    user.refresh_from_db()
    assert user.person == d.parent
    membership = Membership.objects.get(user=user, organization=orgs.orgs["KS"])
    assert membership.status == Membership.Status.ACTIVE and membership.person == d.parent
    with organization_context(orgs.orgs["KS"]):
        assert UserPersonLink.objects.get(user=user).status == UserPersonLinkStatus.APPROVED
        # BL-66: доступ Кабинета идёт от семьи; UserAthleteLink в новых путях не пишется
        assert not UserAthleteLink.objects.filter(user=user).exists()
        assert AuditLog.objects.filter(action="access_granted", target_id=str(user.pk)).exists()
    assert d.family.pk in user.get_accessible_family_ids()
    assert AuditLog.objects.filter(action="access_invitation_accepted", actor=user).exists()


def test_reuse_expiry_and_revocation(orgs):
    d = orgs.data["KS"]
    with organization_context(orgs.orgs["KS"]):
        _, token = services.create_invitation(d.parent, actor=orgs.superuser)
    services.accept_invitation(token, _parent_user(1))
    with pytest.raises(services.AccessError, match="уже использована"):
        services.accept_invitation(token, _parent_user(2))

    with organization_context(orgs.orgs["KS"]):
        expired, token = services.create_invitation(d.parent, actor=orgs.superuser)
    RepresentativeInvitation.all_objects.filter(pk=expired.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
    with pytest.raises(services.AccessError, match="истёк"):
        services.accept_invitation(token, _parent_user(3))

    with organization_context(orgs.orgs["KS"]):
        first, first_token = services.create_invitation(d.parent, actor=orgs.superuser)
        _, second_token = services.create_invitation(d.parent, actor=orgs.superuser)  # новая ссылка отменяет прежнюю
    with pytest.raises(services.AccessError, match="отменена"):
        services.accept_invitation(first_token, _parent_user(4))
    with organization_context(orgs.orgs["KS"]):
        services.revoke_invitation(
            RepresentativeInvitation.objects.get(token_hash=services.token_hash(second_token)), orgs.superuser
        )
    with pytest.raises(services.AccessError, match="отменена"):
        services.accept_invitation(second_token, _parent_user(5))
    with pytest.raises(services.AccessError, match="не найдена"):
        services.accept_invitation("bogus", _parent_user(6))


def test_decline_revokes_link(orgs):
    d = orgs.data["KS"]
    with organization_context(orgs.orgs["KS"]):
        _, token = services.create_invitation(d.parent, actor=orgs.superuser)
    services.decline_invitation(token, _parent_user())
    with pytest.raises(services.AccessError):
        services.accept_invitation(token, _parent_user(7))


def test_user_linked_to_other_person_is_refused(orgs):
    d = orgs.data["KS"]
    user = _parent_user()
    with organization_context(orgs.orgs["KS"]):
        other = Person.objects.create(surname="Другая", name="Ольга")
        user.person = other
        user.save()
        _, token = services.create_invitation(d.parent, actor=orgs.superuser)
    with pytest.raises(services.AccessError, match="другим человеком"):
        services.accept_invitation(token, user)


def test_revoke_access_is_immediate(orgs):
    d = orgs.data["KS"]
    with organization_context(orgs.orgs["KS"]):
        _, token = services.create_invitation(d.parent, actor=orgs.superuser)
    user = _parent_user()
    services.accept_invitation(token, user)
    response = _client(orgs.superuser).post(reverse("access:action", args=["revoke_access"]), {"user_id": user.pk})
    assert response.status_code == 302
    user.refresh_from_db()
    assert user.person is None
    assert Membership.objects.get(user=user, organization=orgs.orgs["KS"]).status == Membership.Status.SUSPENDED
    with organization_context(orgs.orgs["KS"]):
        assert not UserAthleteLink.objects.filter(user=user).exists()
    assert user.get_accessible_family_ids() == [] or d.family.pk not in user.get_accessible_family_ids()
    assert AuditLog.objects.filter(action="access_revoked", target_id=str(user.pk)).exists()


def test_staff_access_not_revoked_here(orgs):
    staff = User.objects.create(email="staff2@example.com", is_staff=True, is_approved=True)
    Membership.objects.update_or_create(
        user=staff, organization=orgs.orgs["KS"], defaults={"status": Membership.Status.ACTIVE}
    )
    _client(orgs.superuser).post(reverse("access:action", args=["revoke_access"]), {"user_id": staff.pk})
    assert Membership.objects.get(user=staff).status == Membership.Status.ACTIVE


def test_revoke_in_one_org_keeps_other_org_access(orgs):
    user = _parent_user()
    Membership.objects.update_or_create(
        user=user, organization=orgs.orgs["OT"], defaults={"status": Membership.Status.ACTIVE}
    )
    _client(orgs.superuser, "KS").post(reverse("access:action", args=["revoke_access"]), {"user_id": user.pk})
    assert Membership.objects.get(user=user, organization=orgs.orgs["OT"]).status == Membership.Status.ACTIVE


def test_other_org_invitation_cannot_be_revoked(orgs):
    with organization_context(orgs.orgs["OT"]):
        invitation, _ = services.create_invitation(orgs.data["OT"].parent, actor=orgs.superuser)
    response = _client(orgs.superuser, "KS").post(
        reverse("access:action", args=["revoke_invitation"]), {"invitation_id": invitation.pk}
    )
    assert response.status_code == 404
    invitation.refresh_from_db()
    assert invitation.is_open


# --- Заявки ----------------------------------------------------------------------------------------------------


def test_request_hint_link_reject_postpone(orgs):
    d = orgs.data["KS"]
    user = _parent_user()
    user.last_name = "ТестоваKS"
    user.save()
    with organization_context(orgs.orgs["KS"]):
        link, _ = UserPersonLink.objects.get_or_create(user=user)
        link.status = UserPersonLinkStatus.PENDING
        link.suggested_person = None
        link.save()
    client = _client(orgs.superuser)
    page = client.get(reverse("access:page")).content.decode()
    assert f'value="{d.parent.pk}"' in page  # подсказка по фамилии
    user.refresh_from_db()
    assert user.person is None  # подсказка сама доступ не выдаёт

    client.post(reverse("access:action", args=["postpone"]), {"user_id": user.pk})
    assert "отложена" in client.get(reverse("access:page")).content.decode()

    client.post(reverse("access:action", args=["link"]), {"user_id": user.pk, "person_id": d.parent.pk})
    user.refresh_from_db()
    assert user.person == d.parent
    assert AuditLog.objects.filter(action="access_request_linked").exists()

    other = _parent_user(5550002)
    with organization_context(orgs.orgs["KS"]):
        UserPersonLink.objects.get_or_create(user=other)
    client.post(reverse("access:action", args=["reject"]), {"user_id": other.pk})
    with organization_context(orgs.orgs["KS"]):
        assert UserPersonLink.objects.get(user=other).status == UserPersonLinkStatus.REJECTED
    assert AuditLog.objects.filter(action="access_request_rejected").exists()


def test_status_filter_and_search(orgs):
    client = _client(orgs.superuser)
    assert "ТестовыKS" in client.get(reverse("access:page"), {"status": "none"}).content.decode()
    assert "ТестовыKS" not in client.get(reverse("access:page"), {"status": "active"}).content.decode()
    assert "ТестовыKS" in client.get(reverse("access:page"), {"q": "ТестоваKS"}).content.decode()
    assert "ТестовыKS" not in client.get(reverse("access:page"), {"q": "Нетакой"}).content.decode()


def test_bot_start_link_format(settings):
    settings.BOT_NAME = "@club_bot"
    assert bot_start_link("abc") == "https://t.me/club_bot?start=inv_abc"
    settings.BOT_NAME = ""
    assert bot_start_link("abc") == ""
