"""BL-62 (дефект D25): действующий документ при привязке, команда для данных, «Сделать действующим».
Данные синтетические."""

import datetime as dt
import io
import json
from unittest import mock

import pytest
from django.core.management import call_command
from django.urls import reverse

from organizations.context import organization_context
from organizations.models import AuditLog
from school.document_actual import ensure_actual, fix_actual_documents, pick_actual
from school.document_binding import auto_bind_document_by_analysis, bind_document_to_athlete
from school.models import AthleteDocument, Document, DocumentAIAnalysis, DocumentType

from .helpers import _client, _user

pytestmark = pytest.mark.django_db
TODAY = dt.date(2026, 12, 19)


def _file(name="synthetic.pdf"):
    return Document.objects.create(file=f"documents/{name}", original_name=name)


def _link(athlete, doc_type, *, actual=False, valid_until=None, issued_at=None, name="synthetic.pdf"):
    return AthleteDocument.objects.create(
        athlete=athlete,
        document=_file(name),
        doc_type=doc_type,
        is_actual=actual,
        valid_until=valid_until,
        issued_at=issued_at,
    )


@pytest.mark.parametrize("doc_type", [DocumentType.BIRTH_CERTIFICATE, DocumentType.OMS, DocumentType.PASSPORT])
def test_bind_makes_undated_document_actual(world, doc_type):
    """Воспроизведение D25: привязка на старом сайте оставляла свидетельство, ОМС и паспорт архивными."""
    with organization_context(world.orgs["KS"]):
        athlete = world.data["KS"].athlete
        link = bind_document_to_athlete(document=_file(), athlete=athlete, doc_type=doc_type)
        assert link.is_actual is True
        # второй файл того же типа не отнимает статус у действующего
        second = bind_document_to_athlete(document=_file("b.pdf"), athlete=athlete, doc_type=doc_type)
        assert second.is_actual is False
        assert AthleteDocument.objects.filter(athlete=athlete, doc_type=doc_type, is_actual=True).count() == 1


def test_bind_other_type_never_actual(world):
    with organization_context(world.orgs["KS"]):
        link = bind_document_to_athlete(
            document=_file(), athlete=world.data["KS"].athlete, doc_type=DocumentType.OTHER
        )
        assert link.is_actual is False


def test_auto_bind_by_ai_makes_actual(world):
    with organization_context(world.orgs["KS"]):
        athlete = world.data["KS"].athlete
        document = _file()
        DocumentAIAnalysis.objects.create(
            document=document,
            status=DocumentAIAnalysis.Status.OK,
            is_analyzed_successfully=True,
            doc_type=DocumentAIAnalysis.DocType.ATHLETE_SPECIFIC,
        )
        with (
            mock.patch("school.document_binding.find_athlete_auto_bind_match", return_value=athlete),
            mock.patch("school.document_binding.infer_athlete_doc_type", return_value=DocumentType.OMS),
        ):
            result = auto_bind_document_by_analysis(document)
        assert result.bound
        assert AthleteDocument.objects.get(document=document).is_actual is True


def test_pick_actual_rules(world):
    with organization_context(world.orgs["KS"]):
        athlete = world.data["KS"].athlete
        old = _link(athlete, DocumentType.BIRTH_CERTIFICATE, issued_at=dt.date(2015, 1, 1))
        new = _link(athlete, DocumentType.BIRTH_CERTIFICATE, issued_at=dt.date(2016, 1, 1))
        assert pick_actual(DocumentType.BIRTH_CERTIFICATE, [old, new], TODAY) == new
        expired = _link(athlete, DocumentType.INSURANCE, valid_until=dt.date(2026, 1, 1))
        assert pick_actual(DocumentType.INSURANCE, [expired], TODAY) is None
        no_date = _link(athlete, DocumentType.INSURANCE)
        assert pick_actual(DocumentType.INSURANCE, [expired, no_date], TODAY) == no_date
        valid = _link(athlete, DocumentType.INSURANCE, valid_until=dt.date(2027, 6, 1))
        assert pick_actual(DocumentType.INSURANCE, [expired, no_date, valid], TODAY) == valid


def test_ensure_actual_keeps_existing(world):
    with organization_context(world.orgs["KS"]):
        athlete = world.data["KS"].athlete
        current = _link(athlete, DocumentType.OMS, actual=True, issued_at=dt.date(2010, 1, 1))
        _link(athlete, DocumentType.OMS, issued_at=dt.date(2020, 1, 1))
        assert ensure_actual(athlete, DocumentType.OMS) is None
        current.refresh_from_db()
        assert current.is_actual


def test_fix_command_dry_run_then_apply(world):
    ks = world.orgs["KS"]
    with organization_context(ks):
        athlete = world.data["KS"].athlete
        former = world.data["KS"].former
        birth = _link(athlete, DocumentType.BIRTH_CERTIFICATE)
        _link(former, DocumentType.OMS)
        _link(former, DocumentType.MED_CERT, valid_until=dt.date(2020, 1, 1))  # только истёкшая
        _link(athlete, DocumentType.OTHER)
    with organization_context(world.orgs["OT"]):
        foreign = _link(world.data["OT"].athlete, DocumentType.BIRTH_CERTIFICATE)

    out = io.StringIO()
    call_command("fix_actual_documents", "--org", ks.slug, "--dry-run", stdout=out)
    text = out.getvalue()
    assert "birth_certificate.made_actual: 1" in text and "oms.made_actual: 1" in text
    assert "medical_certificate.only_expired: 1" in text and "other" not in text
    birth.refresh_from_db()
    assert birth.is_actual is False  # dry-run ничего не пишет

    call_command("fix_actual_documents", "--org", ks.slug, stdout=io.StringIO())
    birth.refresh_from_db()
    foreign.refresh_from_db()
    assert birth.is_actual is True
    assert foreign.is_actual is False  # чужая организация не затронута

    with organization_context(ks):
        again = fix_actual_documents(dry_run=True)
    assert again.counts.get("birth_certificate.no_actual", 0) == 0


def _make_current(client, link_id):
    return client.post(reverse("manage_api:document-make-current", args=[link_id]))


def test_make_current_button(world):
    with organization_context(world.orgs["KS"]):
        athlete = world.data["KS"].athlete
        current = _link(athlete, DocumentType.OMS, actual=True)
        old = _link(athlete, DocumentType.OMS, issued_at=dt.date(2019, 5, 1))
        other = _link(athlete, DocumentType.OTHER)
        expired = _link(athlete, DocumentType.INSURANCE, valid_until=dt.date(2020, 1, 1))
    manager = _client(_user("m@example.test", world.orgs["KS"], "manager"))

    response = _make_current(manager, old.pk)
    assert response.status_code == 200, response.content
    body = response.json()
    assert body["previous_id"] == current.pk
    old.refresh_from_db()
    current.refresh_from_db()
    assert old.is_actual and not current.is_actual
    assert old.issued_at == dt.date(2019, 5, 1)  # поля не теряются
    assert AuditLog.objects.filter(action="manage_document_make_current", target_id=str(old.pk)).exists()
    assert any(j["action"] == "manage_document_make_current" for j in body["card"]["journal"])

    # «Отменить» — тем же действием для прежнего
    assert _make_current(manager, current.pk).status_code == 200
    current.refresh_from_db()
    assert current.is_actual

    assert _make_current(manager, current.pk).status_code == 400  # уже действующий
    assert _make_current(manager, other.pk).status_code == 400  # «Прочее»
    assert _make_current(manager, expired.pk).status_code == 400  # истёк


def test_make_current_access_and_isolation(world):
    with organization_context(world.orgs["OT"]):
        foreign = _link(world.data["OT"].athlete, DocumentType.OMS)
    with organization_context(world.orgs["KS"]):
        own = _link(world.data["KS"].athlete, DocumentType.OMS)
    manager = _client(_user("m@example.test", world.orgs["KS"], "manager"))
    assert _make_current(manager, foreign.pk).status_code == 404
    parent = _client(_user("p@example.test", world.orgs["KS"]))
    assert _make_current(parent, own.pk).status_code == 403
    assert _make_current(_client(None), own.pk).status_code in (401, 403)
    own.refresh_from_db()
    assert own.is_actual is False
    # без CSRF-токена — отказ
    csrf_client = _client(_user("m2@example.test", world.orgs["KS"], "manager"))
    csrf_client.handler.enforce_csrf_checks = True
    url = reverse("manage_api:document-make-current", args=[own.pk])
    assert csrf_client.post(url, json.dumps({}), content_type="application/json").status_code == 403
