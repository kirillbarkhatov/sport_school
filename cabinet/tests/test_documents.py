# ruff: noqa: F811 — фикстура world импортируется из test_cabinet_api
"""BL-38: документы в Кабинете — загрузка на проверку, согласие на сведения о здоровье, только свои загрузки,
ссылка на файл на 5 минут с журналом, проверка сотрудником, уведомление без содержимого. Данные синтетические."""

import datetime as dt
from unittest import mock

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from cabinet import submissions
from cabinet.models import DocumentSubmission
from cabinet.tasks import notify_submission_decision
from consents import services as consents
from organizations.context import organization_context
from organizations.models import AuditLog
from school.models import AthleteDocument, DocumentAIAnalysis, DocumentType
from users.models import User

from .test_cabinet_api import HOSTS, _api, _login, _publish, world  # noqa: F401

pytestmark = pytest.mark.django_db


def _ready(world, *, health=False, tag="KS"):
    from access import services as access_services

    d = world.data[tag]
    access_services.accept_invitation(d.token, d.user)
    text = consents.current_text(world.orgs[tag]) or _publish(world.orgs[tag])
    consents.give_consent(
        d.user, world.orgs[tag], text_id=text.pk, text_sha256=text.sha256, personal_data=True, health=health
    )
    client, response = _login(d.user.tg_id, tag)
    return d, client, response.json()["token"]


def _pdf(name="scan.pdf", body=b"%PDF-1.4 synthetic"):
    return SimpleUploadedFile(name, body, content_type="application/pdf")


def _upload(client, token, athlete_id, doc_type, file=None):
    return client.post(
        reverse("cabinet_api:athlete-documents", args=[athlete_id]),
        {"doc_type": doc_type, "file": file or _pdf()},
        HTTP_AUTHORIZATION=f"Cabinet {token}",
    )


def test_upload_goes_to_review_without_ai(world):
    d, client, token = _ready(world)
    response = _upload(client, token, d.athlete.pk, DocumentType.INSURANCE)
    assert response.status_code == 201, response.content
    assert response.json()["status"] == "pending" and response["Cache-Control"] == "no-store"
    with organization_context(world.orgs["KS"]):
        item = DocumentSubmission.objects.get(pk=response.json()["id"])
        assert item.submitted_by == d.user and item.athlete == d.athlete
        assert DocumentAIAnalysis.objects.get(document=item.document).status == DocumentAIAnalysis.Status.SKIPPED
        assert not AthleteDocument.objects.filter(document=item.document).exists()  # до проверки — не документ
    assert AuditLog.objects.filter(action="cabinet_document_submit", target_id=str(item.pk)).exists()
    listing = _api(client, token, "athlete-documents", d.athlete.pk).json()
    assert [s["id"] for s in listing["submissions"]] == [item.pk]
    assert {t["type"] for t in listing["upload_types"]} >= {DocumentType.OMS, DocumentType.MED_CERT}


def test_med_certificate_needs_health_consent(world):
    d, client, token = _ready(world, health=False)
    assert _upload(client, token, d.athlete.pk, DocumentType.MED_CERT).status_code == 403
    assert _api(client, token, "athlete-documents", d.athlete.pk).json()["health_allowed"] is False


def test_bad_files_and_types(world):
    d, client, token = _ready(world)
    exe = SimpleUploadedFile("a.exe", b"MZ", content_type="application/octet-stream")
    assert _upload(client, token, d.athlete.pk, DocumentType.INSURANCE, exe).status_code == 400
    assert _upload(client, token, d.athlete.pk, DocumentType.PASSPORT).status_code == 400  # не тип сезона


def test_foreign_athletes_are_404(world):
    d, client, token = _ready(world)
    assert _upload(client, token, d.stranger.pk, DocumentType.INSURANCE).status_code == 404
    other = world.data["OT"].athlete
    assert _upload(client, token, other.pk, DocumentType.INSURANCE).status_code == 404
    assert _api(client, token, "athlete-documents", other.pk).status_code == 404


def test_only_own_submissions_are_listed(world):
    d, client, token = _ready(world)
    with organization_context(world.orgs["KS"]):
        stranger_user = User.objects.create(email="other-parent@example.com", tg_id=7999)
        from school.models import Document

        DocumentSubmission.objects.create(
            athlete=d.athlete,
            document=Document.objects.create(file="documents/o.pdf", original_name="o.pdf"),
            doc_type=DocumentType.OMS,
            submitted_by=stranger_user,
        )
    assert _api(client, token, "athlete-documents", d.athlete.pk).json()["submissions"] == []


def test_file_link_is_short_lived_logged_and_rechecked(world):
    d, client, token = _ready(world, health=True)
    item_id = _upload(client, token, d.athlete.pk, DocumentType.MED_CERT).json()["id"]
    link = _api(client, token, "submission-link", item_id, method="post")
    assert link.status_code == 200 and link.json()["expires_in"] == 300
    assert AuditLog.objects.filter(action="cabinet_document_view", target_id=str(item_id)).exists()
    url = link.json()["url"]
    browser = Client(HTTP_HOST=HOSTS["KS"])  # без заголовка сессии, как браузер Telegram
    response = browser.get(url)
    assert response.status_code == 200 and response["Cache-Control"] == "no-store"
    assert b"".join(response.streaming_content) == b"%PDF-1.4 synthetic"
    assert Client(HTTP_HOST=HOSTS["OT"]).get(url).status_code == 404  # другой адрес — другая организация
    assert browser.get(url[:-3] + "xyz/").status_code == 404
    with mock.patch("django.core.signing.time.time", return_value=timezone.now().timestamp() + 301):
        assert browser.get(url).status_code == 404  # 5 минут
    consents.revoke_consent(d.user, world.orgs["KS"])
    assert browser.get(url).status_code == 404  # отзыв согласия закрывает файл сразу


def test_med_file_link_needs_health_consent(world):
    d, client, token = _ready(world, health=True)
    item_id = _upload(client, token, d.athlete.pk, DocumentType.MED_CERT).json()["id"]
    with organization_context(world.orgs["KS"]):
        consent = consents.active_consent(d.user, world.orgs["KS"])
        consent.health = False
        consent.save(update_fields=["health"])
    assert _api(client, token, "submission-link", item_id, method="post").status_code == 403


def _pending(world, doc_type=DocumentType.INSURANCE):
    d, client, token = _ready(world, health=True)
    item_id = _upload(client, token, d.athlete.pk, doc_type).json()["id"]
    with organization_context(world.orgs["KS"]):
        return d, DocumentSubmission.objects.get(pk=item_id)


@pytest.fixture
def superuser(world):
    user = User.objects.create(email="reviewer@example.com", is_approved=True, is_staff=True, is_superuser=True)
    client = Client(HTTP_HOST=HOSTS["KS"])
    client.force_login(user)
    return user, client


def test_accept_requires_date_and_replaces_actual(world, superuser, django_capture_on_commit_callbacks):
    reviewer, staff = superuser
    d, item = _pending(world, DocumentType.MED_CERT)
    action = reverse("document_review:action", args=[item.pk])
    staff.post(action, {"action": "accept", "doc_type": DocumentType.MED_CERT})
    item.refresh_from_db()
    assert item.status == DocumentSubmission.Status.PENDING  # без срока справку не принять
    until = timezone.localdate() + dt.timedelta(days=200)
    with mock.patch("cabinet.tasks.notify_submission_decision.delay") as delay:
        with django_capture_on_commit_callbacks(execute=True):
            staff.post(
                action, {"action": "accept", "doc_type": DocumentType.MED_CERT, "valid_until": until.isoformat()}
            )
    item.refresh_from_db()
    assert item.status == DocumentSubmission.Status.ACCEPTED and item.reviewed_by == reviewer
    delay.assert_called_once_with(item.pk, organization_id=world.orgs["KS"].pk)
    with organization_context(world.orgs["KS"]):
        actual = AthleteDocument.objects.get(athlete=d.athlete, doc_type=DocumentType.MED_CERT, is_actual=True)
    assert actual.document_id == item.document_id and actual.valid_until == until  # прежняя справка — история
    assert AuditLog.objects.filter(action="document_submission_accept", target_id=str(item.pk)).exists()


def test_reject_with_reason(world, superuser):
    _, staff = superuser
    _, item = _pending(world)
    staff.post(reverse("document_review:action", args=[item.pk]), {"action": "reject", "reason": "unreadable"})
    item.refresh_from_db()
    assert item.status == DocumentSubmission.Status.REJECTED and item.reject_reason == "Не читается"


def test_review_is_superuser_only(world):
    _, item = _pending(world)
    coach = User.objects.create(email="coach-x@example.com", is_approved=True, is_staff=True)
    client = Client(HTTP_HOST=HOSTS["KS"])
    client.force_login(coach)
    assert client.get(reverse("document_review:list")).status_code == 403
    assert client.get(reverse("document_review:file", args=[item.pk])).status_code == 403
    assert client.post(reverse("document_review:action", args=[item.pk]), {"action": "reject"}).status_code == 403


def test_review_page_lists_pending_and_opens_file(world, superuser):
    _, staff = superuser
    _, item = _pending(world)
    page = staff.get(reverse("document_review:list"))
    assert page.status_code == 200 and f'data-testid="pending-{item.pk}"' in page.content.decode()
    response = staff.get(reverse("document_review:file", args=[item.pk]))
    assert response.status_code == 200 and response["Cache-Control"] == "no-store"
    assert AuditLog.objects.filter(action="document_submission_view", target_id=str(item.pk)).exists()


def test_notification_once_and_without_content(world, settings):
    settings.STAGING_MODE = False
    d, item = _pending(world)
    with organization_context(world.orgs["KS"]):
        submissions.reject(item, reviewer=None, reason="expired", organization=world.orgs["KS"])
    with mock.patch("cabinet.tasks.Bot") as bot:
        bot.return_value.send_message = mock.AsyncMock()
        assert notify_submission_decision(item.pk, organization_id=world.orgs["KS"].pk) is True
        assert notify_submission_decision(item.pk, organization_id=world.orgs["KS"].pk) is False  # повтор — без
        kwargs = bot.return_value.send_message.call_args.kwargs
    assert kwargs["chat_id"] == d.user.tg_id
    assert "Страховка" in kwargs["text"] and "Срок истёк" in kwargs["text"]
    assert d.child.surname not in kwargs["text"]  # только имя ребёнка


def test_no_notification_in_staging(world, settings):
    settings.STAGING_MODE = True
    _, item = _pending(world)
    with organization_context(world.orgs["KS"]):
        submissions.reject(item, reviewer=None, reason="expired", organization=world.orgs["KS"])
    with mock.patch("cabinet.tasks.Bot") as bot:
        assert notify_submission_decision(item.pk, organization_id=world.orgs["KS"].pk) is False
        bot.assert_not_called()
