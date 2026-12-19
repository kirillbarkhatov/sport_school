"""BL-51: сверка документов с таблицей клуба. Таблица синтетическая, создаётся в тесте."""

import datetime as dt

import openpyxl
import pytest
from django.core.management import call_command

from organizations.context import organization_context
from organizations.models import Organization
from school import document_status as ds
from school.document_sync import cell_value
from school.models import AthleteDocument, ClubMembership, Document, DocumentAIAnalysis, DocumentType, Person
from tests.factories import AthleteFactory, make_member, org_club

pytestmark = pytest.mark.django_db
MED_UNTIL = dt.date(2027, 5, 1)


@pytest.fixture
def world():
    org = Organization.objects.get(slug="ksclub")
    with organization_context(org):
        club = org_club(org)
        Person.objects.filter(club=club).update(club=None)
        ClubMembership.objects.all().delete()
        a = AthleteFactory(person__surname="Сверкина", person__name="Ая", person__date_of_birth=dt.date(2014, 1, 2))
        b = AthleteFactory(person__surname="Файлов", person__name="Йод", person__date_of_birth=dt.date(2013, 3, 4))
        make_member(a, org)
        make_member(b, org)
        med = AthleteDocument.objects.create(
            athlete=a,
            document=Document.objects.create(file="club-import/m.pdf", original_name="m.pdf"),
            doc_type=DocumentType.MED_CERT,
            is_actual=True,
        )
        # непривязанный файл: имя в NFD, как из macOS
        nfd = "Файлов Йод страховка.pdf".replace("Файлов", "Файлов")
        loose = Document.objects.create(file="club-import/x/ins.pdf", original_name=nfd)
        Document.objects.create(file="documents/other.pdf", original_name="Протокол кубка.pdf")
    return {"org": org, "a": a, "b": b, "med": med, "loose": loose}


def _xlsx(path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append([None] * 7)
    ws.append([None, "ФИО", "ДР", "Справка", "Страховка", "Свидетельство", "ОМС"])
    ws.append([1, "Сверкина Ая", dt.datetime(2014, 1, 2), dt.datetime(2027, 5, 1), "б/о", "да", None])
    ws.append([2, "Файлов Йод", dt.datetime(2013, 3, 4), None, dt.datetime(2027, 2, 1), None, "да"])
    wb.save(path)
    return path


def _run(tmp_path, *extra):
    path = _xlsx(tmp_path / "t.xlsx")
    call_command("sync_club_documents", "--org", "ksclub", "--source", str(path), "--rows", "3-4", *extra)


def test_cell_values():
    assert cell_value(dt.datetime(2027, 1, 2)) == (True, dt.date(2027, 1, 2), False)
    assert cell_value(" Да ") == (True, None, False)
    assert cell_value("б/о") == (False, None, True)
    assert cell_value(None) == (False, None, False)


def test_dry_run_then_apply_then_noop(world, tmp_path, capsys):
    _run(tmp_path, "--dry-run")
    out = capsys.readouterr().out
    assert "med_valid_until_set: 1" in out and "insurance_not_date: 1" in out and "insurance_bound: 1" in out
    assert "birth_certificate_paper: 1" in out and "oms_paper: 1" in out and "Сверкина" not in out
    world["med"].refresh_from_db()
    assert world["med"].valid_until is None  # dry-run ничего не записал

    _run(tmp_path)
    capsys.readouterr()
    org = world["org"]
    with organization_context(org):
        world["med"].refresh_from_db()
        assert world["med"].valid_until == MED_UNTIL
        ins = AthleteDocument.objects.get(athlete=world["b"], doc_type=DocumentType.INSURANCE)
        assert ins.document == world["loose"] and ins.is_actual and ins.valid_until == dt.date(2027, 2, 1)
        assert DocumentAIAnalysis.objects.get(document=world["loose"]).status == DocumentAIAnalysis.Status.SKIPPED
        paper = AthleteDocument.objects.get(athlete=world["a"], doc_type=DocumentType.BIRTH_CERTIFICATE)
        assert paper.document is None and paper.paper_original and paper.is_actual
        docs = ds.actual_documents([world["a"].pk])
        assert (
            ds.status_for(
                DocumentType.BIRTH_CERTIFICATE,
                docs[(world["a"].pk, DocumentType.BIRTH_CERTIFICATE)],
                dt.date(2026, 12, 19),
            )
            == ds.OK
        )

    _run(tmp_path)
    out = capsys.readouterr().out
    assert "_bound:" not in out and "bound_total" not in out and "paper" not in out and "valid_until_set" not in out
