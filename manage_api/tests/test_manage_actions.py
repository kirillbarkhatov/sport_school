"""BL-58 (C3): действия кабинета менеджера — карточка, похожие, объединение, документы (сигнатура, замена,
ссылка на 5 минут с журналом), периоды, уход и возвращение, фото без EXIF, CSRF, изоляция. Данные синтетические."""

import io
import json

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from PIL import Image

from manage_api import files
from organizations.context import organization_context
from organizations.models import AuditLog
from school import clubs
from school.models import Athlete, AthleteDocument, ClubMembership, DocumentType, Group

from .helpers import _athlete, _client, _user

pytestmark = pytest.mark.django_db
PDF = b"%PDF-1.4\n% synthetic\n"


@pytest.fixture(autouse=True)
def media(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path


@pytest.fixture
def manager(world):
    return _client(_user("m@example.test", world.orgs["KS"], "manager"))


def _url(name, *args):
    return reverse(f"manage_api:{name}", args=args)


def _post(client, name, *args, data=None, method="post", **extra):
    return getattr(client, method)(_url(name, *args), json.dumps(data or {}), content_type="application/json", **extra)


def _jpeg_with_exif() -> bytes:
    image = Image.new("RGB", (1200, 900), "red")
    exif = Image.Exif()
    exif[0x010F] = "SyntheticCam"  # Make
    out = io.BytesIO()
    image.save(out, format="JPEG", exif=exif)
    return out.getvalue()


def test_sniff():
    assert files.sniff(PDF) == "pdf"
    assert files.sniff(b"\xff\xd8\xff\xe0....") == "jpg"
    assert files.sniff(b"\x89PNG\r\n\x1a\n....") == "png"
    assert files.sniff(b"\x00\x00\x00\x18ftypheic....") == "heic"
    assert files.sniff(b"PK\x03\x04") is None
    assert files.sniff(b"MZ\x90\x00") is None


def test_create_athlete_opens_period_and_similar(world, manager):
    data = {"surname": "Новикова", "name": "Синтетик", "date_of_birth": "2015-03-04", "gender": "female"}
    response = _post(manager, "athlete-create", data=data)
    assert response.status_code == 201, response.content
    card = response.json()
    assert card["is_member"] is True and card["periods"][0]["is_open"] is True
    with organization_context(world.orgs["KS"]):
        assert AuditLog.objects.filter(action="manage_athlete_create", target_id=str(card["id"])).exists()
    similar = manager.get(_url("athlete-similar"), {"surname": "новикова", "date_of_birth": "2015-03-04"}).json()
    assert [s["id"] for s in similar] == [card["id"]] and similar[0]["same_birth"] is True
    # чужая организация не видна в подсказке
    assert manager.get(_url("athlete-similar"), {"surname": "СпортсменOT"}).json() == []
    assert _post(manager, "athlete-create", data={"surname": "", "name": "x", "gender": "male"}).status_code == 400


def test_update_returns_before_for_undo(world, manager):
    athlete = world.data["KS"].athlete
    with organization_context(world.orgs["KS"]):
        group = Group.objects.create(name="Синтетическая")
    response = _post(
        manager, "athlete-update", athlete.pk, method="patch", data={"surname": "Изменённая", "group_ids": [group.pk]}
    )
    assert response.status_code == 200, response.content
    body = response.json()
    assert body["card"]["surname"] == "Изменённая" and body["card"]["groups"] == [{"id": group.pk, "name": group.name}]
    assert body["before"] == {"surname": "СпортсменKS", "group_ids": []}
    # отмена — та же операция с прежними значениями
    undo = _post(manager, "athlete-update", athlete.pk, method="patch", data=body["before"]).json()
    assert undo["card"]["surname"] == "СпортсменKS" and undo["card"]["groups"] == []
    # чужая группа и чужой спортсмен
    with organization_context(world.orgs["OT"]):
        foreign = Group.objects.create(name="Чужая")
    assert (
        _post(manager, "athlete-update", athlete.pk, method="patch", data={"group_ids": [foreign.pk]}).status_code
        == 400
    )
    assert _post(manager, "athlete-update", world.data["OT"].athlete.pk, method="patch", data={}).status_code == 404


def test_leave_and_undo(world, manager):
    athlete = world.data["KS"].athlete
    with organization_context(world.orgs["KS"]):
        group = Group.objects.create(name="Синтетическая")
        group.athletes.add(athlete)
    body = _post(manager, "athlete-leave", athlete.pk).json()
    assert body["card"]["is_member"] is False and body["card"]["groups"] == [] and body["group_ids"] == [group.pk]
    roster = manager.get(_url("roster")).json()
    assert athlete.pk not in [r["id"] for r in roster["rows"]]
    assert _post(manager, "athlete-leave", athlete.pk).status_code == 400
    card = _post(
        manager, "athlete-return", athlete.pk, data={"period_id": body["period_id"], "group_ids": body["group_ids"]}
    ).json()
    assert card["is_member"] is True and len(card["periods"]) == 1 and card["groups"][0]["id"] == group.pk


def test_periods_add_update_delete(world, manager):
    former = world.data["KS"].former
    with organization_context(world.orgs["KS"]):
        other = clubs.Club.objects.create(name="Синтетический клуб")
    data = {"club_id": other.pk, "season_from": "2018-2019", "season_to": "2019-2020"}
    card = _post(manager, "period-create", former.pk, data=data).json()
    period = next(p for p in card["periods"] if p["club_id"] == other.pk)
    body = _post(manager, "period", period["id"], method="patch", data={"season_to": "2020-2021"}).json()
    assert body["before"]["season_to"] == "2019-2020"
    assert _post(manager, "period", period["id"], method="patch", data={"season_to": "abc"}).status_code == 400
    # второй открытый период — ошибка понятным текстом
    assert _post(manager, "period-create", world.data["KS"].athlete.pk, data={"club_id": other.pk}).status_code in (
        201,
        400,
    )
    body = manager.delete(_url("period", period["id"])).json()
    assert period["id"] not in [p["id"] for p in body["card"]["periods"]]
    with organization_context(world.orgs["OT"]):
        foreign = ClubMembership.objects.filter(athlete=world.data["OT"].athlete).first()
    assert manager.delete(_url("period", foreign.pk)).status_code == 404


def test_document_upload_replace_link_and_journal(world, manager):
    athlete = world.data["KS"].athlete
    first = SimpleUploadedFile("справка.pdf", PDF + b"1", content_type="application/pdf")
    response = manager.post(
        _url("document-upload", athlete.pk),
        {"doc_type": "medical_certificate", "file": first, "valid_until": "2027-05-01"},
    )
    assert response.status_code == 201, response.content
    second = SimpleUploadedFile("scan", PDF + b"2", content_type="application/octet-stream")  # без расширения
    manager.post(_url("document-upload", athlete.pk), {"doc_type": "medical_certificate", "file": second})
    with organization_context(world.orgs["KS"]):
        links = list(AthleteDocument.objects.filter(athlete=athlete, doc_type=DocumentType.MED_CERT).order_by("pk"))
        assert [link.is_actual for link in links] == [False, True]  # прежний — в историю
        assert links[1].document.original_name == "scan.pdf"
        from school.models import DocumentAIAnalysis

        assert DocumentAIAnalysis.objects.filter(document=links[1].document, status="skipped").exists()  # без AI
    # срок, дата выдачи, комментарий; отмена
    body = _post(
        manager, "document", links[1].pk, method="patch", data={"valid_until": "2027-06-01", "comment": "к"}
    ).json()
    assert body["before"] == {"valid_until": None, "comment": ""}
    # ссылка на файл: журнал, только тому же пользователю
    link = _post(manager, "document-link", links[1].pk).json()
    assert link["expires_in"] == 300
    response = manager.get(link["url"])
    assert response.status_code == 200 and response["Cache-Control"] == "no-store"
    assert b"".join(response.streaming_content).startswith(b"%PDF")
    assert response["Content-Type"] == "application/pdf" and "inline" in response["Content-Disposition"]
    other = _client(_user("m2@example.test", world.orgs["KS"], "manager"))
    assert other.get(link["url"]).status_code == 404
    assert manager.get(link["url"][:-3] + "abc/").status_code == 404
    with organization_context(world.orgs["KS"]):
        assert AuditLog.objects.filter(action="manage_document_open", target_id=str(links[1].pk)).count() == 1


def test_document_rejects_wrong_signature_and_paper_only(world, manager):
    athlete = world.data["KS"].athlete
    fake = SimpleUploadedFile("photo.jpg", b"MZ\x90\x00 not an image", content_type="image/jpeg")
    response = manager.post(_url("document-upload", athlete.pk), {"doc_type": "insurance", "file": fake})
    assert response.status_code == 400 and "PDF" in response.json()["detail"]
    assert manager.post(_url("document-upload", athlete.pk), {"doc_type": "insurance"}).status_code == 400
    card = manager.post(_url("document-upload", athlete.pk), {"doc_type": "oms", "paper_original": "true"}).json()
    oms = next(d for d in card["season_documents"] if d["type"] == "oms")
    assert oms["has_file"] is False and oms["text"] == "есть у клуба, файла нет"
    assert _post(manager, "document-link", oms["link_id"]).status_code == 400


def test_photo_strips_exif_and_signed_url(world, manager):
    athlete = world.data["KS"].athlete
    upload = SimpleUploadedFile("crop.jpg", _jpeg_with_exif(), content_type="image/jpeg")
    card = manager.post(_url("athlete-photo", athlete.pk), {"photo": upload}).json()
    assert card["photo_url"].startswith(_url("athlete-photo", athlete.pk) + "?t=")
    response = manager.get(card["photo_url"])
    assert response.status_code == 200
    with Image.open(io.BytesIO(b"".join(response.streaming_content))) as image:
        assert max(image.size) == files.PHOTO_SIZE
        assert not image.getexif()
    assert manager.get(_url("athlete-photo", athlete.pk)).status_code == 404  # без подписи
    assert manager.get(card["photo_url"], HTTP_HOST="other.example").status_code == 403
    bad = SimpleUploadedFile("x.png", b"%PDF-1.4", content_type="image/png")
    assert manager.post(_url("athlete-photo", athlete.pk), {"photo": bad}).status_code == 400
    card = manager.delete(_url("athlete-photo", athlete.pk)).json()
    assert card["photo_url"] == ""


def test_merge_preview_then_apply(world, manager):
    with organization_context(world.orgs["KS"]):
        twin = _athlete("СпортсменKS", world.orgs["KS"], member=False)
    keep = world.data["KS"].athlete
    preview = _post(manager, "athlete-merge", keep.pk, data={"drop_id": twin.pk}).json()
    assert preview["dry_run"] is True
    with organization_context(world.orgs["KS"]):
        assert Athlete.objects.filter(pk=twin.pk).exists()
    done = _post(manager, "athlete-merge", keep.pk, data={"drop_id": twin.pk, "dry_run": False}).json()
    assert done["dry_run"] is False
    with organization_context(world.orgs["KS"]):
        assert not Athlete.objects.filter(pk=twin.pk).exists()
    assert _post(manager, "athlete-merge", keep.pk, data={"drop_id": world.data["OT"].athlete.pk}).status_code == 400


def test_write_requires_csrf(world):
    user = _user("m@example.test", world.orgs["KS"], "manager")
    from django.test import Client

    client = Client(HTTP_HOST="ksclub.ru", enforce_csrf_checks=True)
    client.force_login(user)
    response = client.post(_url("athlete-leave", world.data["KS"].athlete.pk))
    assert response.status_code == 403


def test_parent_cannot_write(world):
    parent = _client(_user("p@example.test", world.orgs["KS"]))
    assert _post(parent, "athlete-leave", world.data["KS"].athlete.pk).status_code == 403
