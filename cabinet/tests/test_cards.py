# ruff: noqa: F811 — фикстура world импортируется из test_cabinet_api
"""BL-53, BL-54: карточки документов в Кабинете (статус словами, история, «есть у клуба»), «Открыть» действующий
документ (5 минут, журнал, справка — с согласием на здоровье), срок от представителя, фото на проверку и в карточку.
Данные синтетические."""

import datetime as dt
import io
from unittest import mock

import pytest
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from PIL import Image

from cabinet import builders, submissions
from cabinet.models import PHOTO, DocumentSubmission
from organizations.context import organization_context
from organizations.models import AuditLog
from school.models import AthleteDocument, Document, DocumentType

from .test_cabinet_api import _api, world  # noqa: F401
from .test_documents import _ready, _upload

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def media(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path


def _file_doc(org, name="ins.pdf"):
    with organization_context(org):
        document = Document(original_name=name, mime_type="application/pdf", size=9)
        document.file.save(f"documents/{name}", ContentFile(b"%PDF-1.4\n"), save=False)
        document.save()
    return document


def test_status_words():
    today = dt.date(2026, 12, 19)
    link = AthleteDocument(doc_type=DocumentType.MED_CERT, valid_until=None, document_id=1)
    assert builders.status_words("no_date", link, today) == "срок не указан — уточняем у клуба"
    assert builders.status_words("missing", None, today) == "нет документа — загрузите"
    paper = AthleteDocument(doc_type=DocumentType.OMS, document_id=None, paper_original=True)
    assert builders.status_words("ok", paper, today) == "есть у клуба (бумажный оригинал)"


def test_cards_history_and_open(world):
    d, client, token = _ready(world)
    org = world.orgs["KS"]
    old, new = _file_doc(org, "old.pdf"), _file_doc(org, "new.pdf")
    with organization_context(org):
        AthleteDocument.objects.create(athlete=d.athlete, document=old, doc_type=DocumentType.INSURANCE)
        current = AthleteDocument.objects.create(
            athlete=d.athlete,
            document=new,
            doc_type=DocumentType.INSURANCE,
            is_actual=True,
            valid_until=timezone.localdate() + dt.timedelta(days=200),
        )
        AthleteDocument.objects.create(
            athlete=d.athlete, doc_type=DocumentType.OMS, is_actual=True, paper_original=True
        )
    cards = {c["type"]: c for c in _api(client, token, "athlete-documents", d.athlete.pk).json()["cards"]}
    insurance = cards["insurance"]
    assert insurance["text"].startswith("действует до") and insurance["can_open"] is True
    assert len(insurance["history"]) == 1 and insurance["history"][0]["has_file"]
    assert cards["oms"]["text"] == "есть у клуба (бумажный оригинал)" and cards["oms"]["can_open"] is False
    # справка без согласия на здоровье: срок виден (BL-48), файл — нет
    assert cards["medical_certificate"]["can_open"] is False
    response = _api(client, token, "athlete-document-link", d.athlete.pk, current.pk, method="post")
    assert response.status_code == 200
    file_response = client.get(response.json()["url"])
    assert file_response.status_code == 200 and file_response["Cache-Control"] == "no-store"
    with organization_context(org):
        assert AuditLog.objects.filter(action="cabinet_athlete_document_view", target_id=str(current.pk)).exists()
        med = AthleteDocument.objects.get(athlete=d.athlete, doc_type=DocumentType.MED_CERT)
    assert _api(client, token, "athlete-document-link", d.athlete.pk, med.pk, method="post").status_code == 403
    # чужой спортсмен и чужой документ
    assert _api(client, token, "athlete-document-link", d.stranger.pk, current.pk, method="post").status_code == 404
    other = world.data["OT"]
    with organization_context(world.orgs["OT"]):
        foreign = AthleteDocument.objects.filter(athlete=other.athlete).first()
    assert _api(client, token, "athlete-document-link", d.athlete.pk, foreign.pk, method="post").status_code == 404


def test_upload_with_proposed_date_and_pending_flag(world):
    d, client, token = _ready(world)
    from django.urls import reverse

    response = client.post(
        reverse("cabinet_api:athlete-documents", args=[d.athlete.pk]),
        {
            "doc_type": "insurance",
            "file": SimpleUploadedFile("i.pdf", b"%PDF-1.4 x", "application/pdf"),
            "valid_until": "2027-08-01",
        },
        HTTP_AUTHORIZATION=f"Cabinet {token}",
    )
    assert response.status_code == 201
    with organization_context(world.orgs["KS"]):
        assert DocumentSubmission.objects.get(pk=response.json()["id"]).proposed_valid_until == dt.date(2027, 8, 1)
    cards = {c["type"]: c for c in _api(client, token, "athlete-documents", d.athlete.pk).json()["cards"]}
    assert cards["insurance"]["pending"] is True


def _jpeg() -> bytes:
    image = Image.new("RGB", (1000, 700), "blue")
    exif = Image.Exif()
    exif[0x010F] = "SyntheticCam"
    out = io.BytesIO()
    image.save(out, format="JPEG", exif=exif)
    return out.getvalue()


def test_photo_submission_accept_shows_in_card(world):
    d, client, token = _ready(world)
    response = _upload(client, token, d.athlete.pk, PHOTO, SimpleUploadedFile("me.jpg", _jpeg(), "image/jpeg"))
    assert response.status_code == 201, response.content
    assert response.json()["label"] == "Фото спортсмена"
    bad = _upload(client, token, d.athlete.pk, PHOTO, SimpleUploadedFile("x.pdf", b"%PDF-1.4", "application/pdf"))
    assert bad.status_code == 400 and "JPG" in bad.json()["detail"]
    assert _api(client, token, "athlete", d.athlete.pk).json()["photo_url"] == ""
    with organization_context(world.orgs["KS"]):
        item = DocumentSubmission.objects.get(pk=response.json()["id"])
        with mock.patch("cabinet.tasks.notify_submission_decision.delay"):
            submissions.accept(item, reviewer=None, doc_type=PHOTO, valid_until=None, organization=world.orgs["KS"])
        item.refresh_from_db()
        assert item.status == "accepted" and item.athlete_document_id is None
        assert submissions.decision_text(item).startswith("✅ Фото")
    url = _api(client, token, "athlete", d.athlete.pk).json()["photo_url"]
    assert url.startswith("/api/cabinet/v1/files/photo/")
    photo = client.get(url)
    assert photo.status_code == 200
    with Image.open(io.BytesIO(b"".join(photo.streaming_content))) as image:
        assert not image.getexif() and max(image.size) == 800
    assert client.get(url[:-4] + "xxx/").status_code == 404
