"""BL-58 (C4): «Файлы без спортсмена» (подсказка, привязка, открыть, удаление — 403 при выключенном флаге),
«Бывшие», «Перенос состава», выгрузки с записью в журнал. Данные синтетические."""

import datetime as dt
import io
import json
import zipfile
from unittest import mock

import pytest
from django.core.files.base import ContentFile
from django.urls import reverse

from manage_api import sections
from organizations.context import organization_context
from organizations.models import AuditLog
from school import clubs
from school.models import AthleteDocument, Competition, CompetitionEntry, Document, DocumentType, Group

from .helpers import _client, _user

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


def _post(client, name, *args, data=None):
    return client.post(_url(name, *args), json.dumps(data or {}), content_type="application/json")


def _file(org, name="Спортсменks_справка.pdf", path="club-import"):
    with organization_context(org):
        document = Document(original_name=name, mime_type="application/pdf", size=len(PDF))
        document.file.save(f"{path}/{name}", ContentFile(PDF), save=False)
        document.save()
    return document


def test_unbound_list_hint_bind(world, manager):
    document = _file(world.orgs["KS"])
    data = manager.get(_url("files")).json()
    item = next(i for i in data["items"] if i["id"] == document.pk)
    assert item["hint"] == {
        "athlete_id": world.data["KS"].athlete.pk,
        "athlete": "СпортсменKS Синтетик",
        "doc_type": "medical_certificate",
    }
    link = _post(manager, "file-link", document.pk).json()
    assert manager.get(link["url"]).status_code == 200
    card = _post(
        manager,
        "file-bind",
        document.pk,
        data={
            "athlete_id": world.data["KS"].athlete.pk,
            "doc_type": "medical_certificate",
            "valid_until": "2027-05-01",
        },
    ).json()
    med = next(d for d in card["season_documents"] if d["type"] == "medical_certificate")
    assert med["has_file"] and med["valid_until"] == "2027-05-01"
    assert document.pk not in [i["id"] for i in manager.get(_url("files")).json()["items"]]
    with organization_context(world.orgs["KS"]):
        assert AuditLog.objects.filter(action="manage_file_bind").count() == 1
        assert AuditLog.objects.filter(action="manage_file_open").count() == 1


def test_bind_rejects_foreign_athlete(world, manager):
    document = _file(world.orgs["KS"])
    response = _post(
        manager, "file-bind", document.pk, data={"athlete_id": world.data["OT"].athlete.pk, "doc_type": "oms"}
    )
    assert response.status_code == 404


def test_delete_is_403_until_owner_enables(world, manager):
    document = _file(world.orgs["KS"])
    response = manager.delete(_url("file", document.pk))
    assert response.status_code == 403 and "владелец" in response.json()["detail"]
    with organization_context(world.orgs["KS"]):
        assert Document.objects.filter(pk=document.pk).exists()
    org = world.orgs["KS"]
    org.settings = {**(org.settings or {}), "manage_file_delete_enabled": True}
    org.save(update_fields=["settings"])
    assert manager.get(_url("me")).json()["features"]["file_delete"] is True
    assert manager.delete(_url("file", document.pk)).status_code == 204
    with organization_context(world.orgs["KS"]):
        assert not Document.objects.filter(pk=document.pk).exists()


def test_former_list_and_close(world, manager):
    former = world.data["KS"].former
    with organization_context(world.orgs["KS"]):
        group = Group.objects.create(name="Синтетическая")
        group.athletes.add(former)
        person = former.person
        person.club = clubs.organization_clubs(world.orgs["KS"])[0]
        person.save(update_fields=["club"])
    rows = manager.get(_url("former")).json()
    row = next(r for r in rows if r["id"] == former.pk)
    assert row["needs_close"] and row["club_mark"] and row["groups"] == ["Синтетическая"]
    assert world.data["KS"].athlete.pk not in [r["id"] for r in rows]  # в составе
    assert world.data["OT"].former.pk not in [r["id"] for r in rows]  # чужой клуб
    assert _post(manager, "former-close", data={"athlete_ids": [former.pk, world.data["OT"].former.pk]}).json() == {
        "count": 1
    }
    row = next(r for r in manager.get(_url("former")).json() if r["id"] == former.pk)
    assert row["needs_close"] is False
    # «вернуть в состав» — действие карточки (C3)
    assert _post(manager, "athlete-return", former.pk).json()["is_member"] is True


def test_transfer_window(world, manager):
    athlete = world.data["KS"].athlete
    with mock.patch.object(sections, "transfer_open", return_value=False):
        assert manager.get(_url("transfer")).json()["open"] is False
        assert _post(manager, "transfer", data={"athlete_ids": [athlete.pk]}).status_code == 400
    october = dt.date(2027, 10, 5)
    assert sections.ending_season(october) == "2026-2027"
    assert sections.ending_season(dt.date(2027, 9, 5)) == "2026-2027"
    with mock.patch.object(sections, "transfer_open", return_value=True):
        assert _post(manager, "transfer", data={"athlete_ids": [athlete.pk]}).json() == {"count": 1}
    with organization_context(world.orgs["KS"]):
        assert clubs.open_membership(athlete) is None


def test_exports_are_logged(world, manager):
    from openpyxl import load_workbook

    response = manager.get(_url("export", "roster"))
    assert response.status_code == 200 and response["Content-Disposition"].endswith('.xlsx"')
    sheet = load_workbook(io.BytesIO(response.content)).active
    assert sheet.cell(2, 2).value == "СпортсменKS Синтетик"
    assert sheet.cell(1, 6).value == "Медицинская справка"
    assert manager.get(_url("export", "groups")).status_code == 200
    docx = manager.get(_url("export", "application"))
    assert docx.status_code == 200 and docx.content[:2] == b"PK"
    assert manager.get(_url("export", "unknown")).status_code == 404
    with organization_context(world.orgs["KS"]):
        kinds = sorted(AuditLog.objects.filter(action="manage_export").values_list("payload__kind", flat=True))
    assert kinds == ["application", "groups", "roster"]


def test_competition_zip(world, manager):
    athlete = world.data["KS"].athlete
    document = _file(world.orgs["KS"], "x.pdf", "documents")
    with organization_context(world.orgs["KS"]):
        AthleteDocument.objects.create(
            athlete=athlete, document=document, doc_type=DocumentType.MED_CERT, is_actual=True
        )
        competition = Competition.objects.create(name="Синтетический старт", date=dt.date(2027, 1, 10))
        CompetitionEntry.objects.create(athlete=athlete, competition=competition)
    with organization_context(world.orgs["OT"]):
        foreign = Competition.objects.create(name="Чужой старт", date=dt.date(2027, 1, 10))
    listed = manager.get(_url("export-competitions")).json()
    assert [c["id"] for c in listed] == [competition.pk]
    response = manager.get(_url("export-competition-zip", competition.pk))
    assert response.status_code == 200
    names = zipfile.ZipFile(io.BytesIO(response.content)).namelist()
    assert "СпортсменKS Синтетик/Медицинская справка.pdf" in names and "нет файла.txt" in names
    assert manager.get(_url("export-competition-zip", foreign.pk)).status_code == 404
    with organization_context(world.orgs["KS"]):
        entry = AuditLog.objects.get(action="manage_export", payload__kind="competition_documents")
    assert entry.payload["files"] == 1 and entry.payload["athletes"] == 1

