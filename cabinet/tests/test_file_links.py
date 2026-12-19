# ruff: noqa: F811 — фикстура world импортируется из test_cabinet_api
"""BL-63: прямые подписанные ссылки на хранилище (одна ссылка на пятиминутное окно, inline и тип), запасная ссылка
через сервер, HEIC → JPEG при загрузке в Кабинете и в /manage/. Данные синтетические, HEIC создаётся в тесте."""

import io
import json
from unittest import mock

import pytest
from django.core.files.base import ContentFile
from django.core.files.storage import InMemoryStorage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from PIL import Image

from cabinet.models import DocumentSubmission
from organizations.context import organization_context
from school import file_links
from school.models import AthleteDocument, Document, DocumentType

from .test_cabinet_api import _api, world  # noqa: F401
from .test_documents import _ready, _upload

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def media(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path


def _heic_bytes() -> bytes:
    import pillow_heif

    image = Image.new("RGB", (64, 48), "blue")
    out = io.BytesIO()
    pillow_heif.from_pillow(image).save(out, format="HEIF")
    return out.getvalue()


class _FakeS3:
    """Подмена S3: url() запоминает параметры подписи."""

    calls: list = []

    def __call__(self, name, parameters=None, expire=None):
        self.calls.append((name, parameters, expire))
        return f"https://storage.example/{name}?sig={len(self.calls)}"


@pytest.fixture
def fake_s3():
    fake = _FakeS3()
    fake.calls = []
    with (
        mock.patch("school.file_links._is_s3", return_value=True),
        mock.patch.object(InMemoryStorage, "url", side_effect=fake, autospec=False),
    ):
        yield fake


def _doc(org, name="scan.pdf", mime="application/pdf"):
    with organization_context(org):
        document = Document(original_name=name, mime_type=mime, size=9)
        document.file.save(f"documents/{name}", ContentFile(b"%PDF-1.4\n"), save=False)
        document.save()
    return document


def test_direct_url_window_cache_and_params(world, fake_s3):
    document = _doc(world.orgs["KS"], "справка.pdf")
    first = file_links.direct_url(document.file, name="справка.pdf", content_type="application/pdf", now=600.0)
    same = file_links.direct_url(document.file, name="справка.pdf", content_type="application/pdf", now=899.0)
    later = file_links.direct_url(document.file, name="справка.pdf", content_type="application/pdf", now=900.0)
    assert first == same != later  # одна ссылка на окно — браузер кэширует
    _name, params, expire = fake_s3.calls[0]
    assert expire == 600  # подпись живёт ≥ 5 минут после окна
    assert params["ResponseContentDisposition"].startswith("inline; filename*=UTF-8''")
    assert params["ResponseContentType"] == "application/pdf"
    heic = file_links.direct_url(document.file, name="x.heic", content_type="image/heic", now=600.0)
    assert heic and fake_s3.calls[-1][1]["ResponseContentDisposition"].startswith("attachment")


def test_local_storage_keeps_token_link(world):
    document = _doc(world.orgs["KS"])
    assert file_links.direct_url(document.file, name="scan.pdf") is None
    payload = file_links.link_payload(document, "/token/", 300)
    assert payload == {
        "url": "/token/",
        "expires_in": 300,
        "content_type": "application/pdf",
        "file_name": "scan.pdf",
        "direct": False,
        "fallback_url": "/token/",
    }


def test_cabinet_link_goes_direct_to_storage_and_is_logged(world, fake_s3):
    from organizations.models import AuditLog

    d, client, token = _ready(world)
    org = world.orgs["KS"]
    document = _doc(org, "ins.pdf")
    with organization_context(org):
        current = AthleteDocument.objects.create(
            athlete=d.athlete, document=document, doc_type=DocumentType.INSURANCE, is_actual=True
        )
    body = _api(client, token, "athlete-document-link", d.athlete.pk, current.pk, method="post").json()
    assert body["direct"] is True and body["url"].startswith("https://storage.example/")
    assert body["content_type"] == "application/pdf" and body["fallback_url"].startswith("/api/cabinet/v1/")
    with organization_context(org):
        assert AuditLog.objects.filter(action="cabinet_athlete_document_view", target_id=str(current.pk)).exists()
    # запасная ссылка через сервер работает и разрешает фрейм на своей странице
    response = client.get(body["fallback_url"])
    assert response.status_code == 200 and response["X-Frame-Options"] == "SAMEORIGIN"


def test_cabinet_heic_upload_becomes_jpeg(world):
    d, client, token = _ready(world)
    heic = SimpleUploadedFile("IMG_0001.HEIC", _heic_bytes(), content_type="image/heic")
    response = _upload(client, token, d.athlete.pk, DocumentType.INSURANCE, heic)
    assert response.status_code == 201, response.content
    with organization_context(world.orgs["KS"]):
        document = DocumentSubmission.objects.get(pk=response.json()["id"]).document
    assert document.original_name == "IMG_0001.jpg" and document.mime_type == "image/jpeg"
    with document.file.open("rb") as fh:
        assert fh.read(3) == b"\xff\xd8\xff"


def test_broken_heic_is_kept_as_is():
    fake = SimpleUploadedFile("x.heic", b"\x00\x00\x00\x18ftypheic" + b"\x00" * 32)
    assert file_links.heic_to_jpeg(fake) is None
    assert file_links.heic_to_jpeg(SimpleUploadedFile("a.pdf", b"%PDF-1.4")) is None


def test_manage_upload_heic_becomes_jpeg_and_link_has_type(world, settings):
    from manage_api.tests.helpers import _client, _user

    settings.ORGS_ROLES_SOURCE = "memberships"
    settings.SITE_STAFF_ONLY = True
    org = world.orgs["KS"]
    athlete = world.data["KS"].athlete
    manager = _client(_user("m-heic@example.test", org, "manager"))
    response = manager.post(
        reverse("manage_api:document-upload", args=[athlete.pk]),
        {"doc_type": DocumentType.OMS, "file": SimpleUploadedFile("polis.heic", _heic_bytes())},
    )
    assert response.status_code == 201, response.content
    with organization_context(org):
        link = AthleteDocument.objects.get(athlete=athlete, doc_type=DocumentType.OMS, is_actual=True)
    assert link.document.mime_type == "image/jpeg" and link.document.original_name == "polis.jpg"
    url = reverse("manage_api:document-link", args=[link.pk])
    body = manager.post(url, json.dumps({}), content_type="application/json").json()
    assert body["content_type"] == "image/jpeg" and body["file_name"] == "polis.jpg" and body["direct"] is False
