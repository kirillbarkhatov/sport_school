"""BL-58 (C4): «Проверка загрузок» и «Доступ» в кабинете менеджера — список, файл по ссылке на 5 минут с журналом,
принять/отклонить, заявки и приглашения, изоляция организаций. Данные синтетические."""

import datetime as dt
import json
from unittest import mock

import pytest
from django.core.files.base import ContentFile
from django.urls import reverse
from django.utils import timezone

from cabinet.models import DocumentSubmission
from organizations.context import organization_context
from organizations.models import AuditLog
from school.models import AthleteDocument, Document, DocumentType, Family, FamilyAthleteProfile, FamilyMember, Person
from users.models import User, UserPersonLink, UserPersonLinkStatus

from .helpers import _client, _user

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def media(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    settings.BOT_NAME = "test_bot"


@pytest.fixture
def manager(world):
    return _client(_user("m@example.test", world.orgs["KS"], "manager"))


def _url(name, *args):
    return reverse(f"manage_api:{name}", args=args)


def _post(client, name, *args, data=None):
    return client.post(_url(name, *args), json.dumps(data or {}), content_type="application/json")


def _submission(world, tag="KS", doc_type=DocumentType.MED_CERT):
    org = world.orgs[tag]
    with organization_context(org):
        parent = User.objects.create(email=f"parent-{tag}@example.test", tg_id={"KS": 7101, "OT": 7102}[tag])
        document = Document(original_name="scan.pdf", mime_type="application/pdf", size=9)
        document.file.save("documents/scan.pdf", ContentFile(b"%PDF-1.4\n"), save=False)
        document.save()
        return DocumentSubmission.objects.create(
            athlete=world.data[tag].athlete, document=document, doc_type=doc_type, submitted_by=parent
        )


def test_review_list_file_accept(world, manager, django_capture_on_commit_callbacks):
    item = _submission(world)
    foreign = _submission(world, "OT")
    data = manager.get(_url("review")).json()
    assert [p["id"] for p in data["pending"]] == [item.pk]
    assert data["pending"][0]["dated"] is True and data["pending"][0]["current"] == "нет документа"
    link = _post(manager, "review-link", item.pk).json()
    assert manager.get(link["url"]).status_code == 200
    assert _post(manager, "review-link", foreign.pk).status_code == 404
    # справку без срока не принять
    response = _post(manager, "review-accept", item.pk, data={"doc_type": "medical_certificate"})
    assert response.status_code == 400
    until = (timezone.localdate() + dt.timedelta(days=200)).isoformat()
    with mock.patch("cabinet.tasks.notify_submission_decision.delay"):
        with django_capture_on_commit_callbacks(execute=True):
            ok = _post(
                manager, "review-accept", item.pk, data={"doc_type": "medical_certificate", "valid_until": until}
            )
    assert ok.status_code == 200
    with organization_context(world.orgs["KS"]):
        assert AthleteDocument.objects.filter(document=item.document, is_actual=True).exists()
        assert AuditLog.objects.filter(action="document_submission_view", target_id=str(item.pk)).exists()
    assert manager.get(_url("review")).json()["decided"][0]["status"] == "accepted"


def test_review_reject(world, manager):
    item = _submission(world, doc_type=DocumentType.INSURANCE)
    with mock.patch("cabinet.tasks.notify_submission_decision.delay"):
        assert _post(manager, "review-reject", item.pk, data={"reason": "unreadable"}).status_code == 200
    item.refresh_from_db()
    assert item.status == DocumentSubmission.Status.REJECTED and item.reject_reason == "Не читается"


def _family(world, tag="KS"):
    with organization_context(world.orgs[tag]):
        parent = Person.objects.create(surname=f"Родитель{tag}", name="Анна")
        family = Family.objects.create(family_name=f"Семья{tag}", contact_person=parent)
        FamilyMember.objects.create(family=family, person=parent, relation="mother")
        FamilyMember.objects.create(family=family, person=world.data[tag].athlete.person, relation="daughter")
        FamilyAthleteProfile.objects.create(family=family, athlete=world.data[tag].athlete)
    return parent, family


def test_access_list_invite_revoke(world, manager):
    parent, family = _family(world)
    other_parent, _ = _family(world, "OT")
    data = manager.get(_url("access")).json()
    assert [f["name"] for f in data["families"]] == ["СемьяKS"]
    rep = data["families"][0]["representatives"][0]
    assert rep["status"] == "none" and rep["person_id"] == parent.pk
    invite = _post(manager, "access-action", "invite", data={"person_id": parent.pk, "family_id": family.pk})
    assert invite.status_code == 201
    body = invite.json()
    assert body["link"].startswith("https://t.me/test_bot?start=") and body["qr"].startswith("data:image/")
    rep = manager.get(_url("access")).json()["families"][0]["representatives"][0]
    assert rep["status"] == "invited"
    assert (
        _post(manager, "access-action", "revoke-invitation", data={"invitation_id": rep["invitation_id"]}).status_code
        == 200
    )
    journal = [j["action"] for j in manager.get(_url("access")).json()["journal"]]
    assert "access_invitation_created" in journal and "access_invitation_revoked" in journal
    # человек чужой организации — 404
    assert _post(manager, "access-action", "invite", data={"person_id": other_parent.pk}).status_code == 404


def test_access_request_link(world, manager):
    parent, _ = _family(world)
    user = User.objects.create(email="req@example.test", tg_id=5550001, tg_first_name="Анна", last_name="РодительKS")
    with organization_context(world.orgs["KS"]):
        link, _ = UserPersonLink.objects.get_or_create(user=user)
        link.status = UserPersonLinkStatus.PENDING
        link.save()

    def mine():
        return next(r for r in manager.get(_url("access")).json()["requests"] if r["user_id"] == user.pk)

    assert mine()["hints"][0]["person_id"] == parent.pk
    assert _post(manager, "access-action", "postpone", data={"user_id": user.pk}).status_code == 200
    assert mine()["postponed"] is True
    assert (
        _post(manager, "access-action", "link", data={"user_id": user.pk, "person_id": parent.pk}).status_code == 200
    )
    user.refresh_from_db()
    assert user.person_id == parent.pk
    assert _post(manager, "access-action", "unknown", data={}).status_code == 404


def test_parent_and_coach_cannot_review(world):
    for role in (None, "coach"):
        client = _client(_user(f"x-{role}@example.test", world.orgs["KS"], role))
        assert client.get(_url("review")).status_code == 403
        assert client.get(_url("access")).status_code == 403


def test_athlete_card_skips_family_member_without_person(world, manager):
    """Дефект 19.12: член семьи без человека (человек удалён или объединён, SET_NULL) ронял карточку спортсмена 500."""
    parent, family = _family(world)
    with organization_context(world.orgs["KS"]):
        FamilyMember.objects.create(family=family, person=None, relation="father")
    response = manager.get(reverse("manage_api:athlete", args=[world.data["KS"].athlete.pk]))
    assert response.status_code == 200
    assert [r["name"] for r in response.json()["representatives"]] == ["РодительKS Анна"]
