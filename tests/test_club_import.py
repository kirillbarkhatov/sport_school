"""BL-41: импорт папки документов клуба. Файлы и ФИО синтетические, создаются во временной папке теста."""

import hashlib
from io import StringIO

import pytest
from django.core.management import call_command

from organizations.context import organization_context
from organizations.models import AuditLog, Organization
from school import club_import
from school.models import Athlete, AthleteDocument, Document, DocumentAIAnalysis, DocumentType, Person
from school.tasks import _needs_analysis, reconcile_athlete_certificate_validity

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize(
    "filename,expected",
    [
        ("Образцова_ОМС.jpg", DocumentType.OMS),
        ("полис ОМС Образцова.pdf", DocumentType.OMS),
        ("Свидетельство о рождении Синтетов.pdf", DocumentType.BIRTH_CERTIFICATE),
        ("св-во Синтетов.jpeg", DocumentType.BIRTH_CERTIFICATE),
        ("Справка Образцова 2026.pdf", DocumentType.MED_CERT),
        ("страховка Синтетов.pdf", DocumentType.INSURANCE),
        ("Паспорт.pdf", DocumentType.PASSPORT),
        ("разрядная книжка.pdf", DocumentType.RANK_BOOK),
        ("РУСАДА сертификат.pdf", DocumentType.RUSADA_CERTIFICATE),
        ("IMG_0001.jpg", None),
    ],
)
def test_detect_type(filename, expected):
    assert club_import.detect_type(filename) == expected


def test_match_athletes():
    candidates = [
        club_import.Candidate(1, "Синтетов", "Иван"),
        club_import.Candidate(2, "Синтетов", "Пётр"),
        club_import.Candidate(3, "Образцова", "Анна"),
    ]
    assert club_import.match_athletes("Образцова_ОМС.jpg", candidates) == [3]
    assert club_import.match_athletes("Синтетов Петр справка.pdf", candidates) == [2]  # ё = е
    assert sorted(club_import.match_athletes("Синтетов страховка.pdf", candidates)) == [1, 2]
    assert club_import.match_athletes("Неизвестнов справка.pdf", candidates) == []


@pytest.fixture
def club(tmp_path):
    org = Organization.objects.create(slug="importclub", name="Клуб импорта")
    with organization_context(org):
        athletes = {}
        for surname, name in (("Синтетов", "Иван"), ("Синтетов", "Пётр"), ("Образцова", "Анна")):
            person = Person.objects.create(surname=surname, name=name)
            athletes[(surname, name)] = Athlete.objects.create(person=person, first_season="unknown")
        known = b"%PDF-1.4 known"
        existing = Document.objects.create(
            file="documents/2026/01/known.pdf",
            original_name="known.pdf",
            content_hash=hashlib.sha256(known).hexdigest(),
        )
    source = tmp_path / "club"
    (source / "Архив").mkdir(parents=True)
    files = {
        "Образцова ОМС.pdf": b"%PDF-1.4 oms",
        "Образцова справка 2026.pdf": b"%PDF-1.4 med-2026",
        "Образцова справка 2025.pdf": b"%PDF-1.4 med-2025",
        "Синтетов Иван свидетельство.pdf": known,  # уже в хранилище
        "Синтетов страховка.pdf": b"%PDF-1.4 ins",  # однофамильцы — без привязки
        "Неизвестнов справка.pdf": b"%PDF-1.4 nobody",
        "копия Образцова ОМС.pdf": b"%PDF-1.4 oms",  # точный дубль
        "Архив/Образцова справка 2024.pdf": b"%PDF-1.4 med-2024",
        "заметки.txt": b"skip",
    }
    for name, content in files.items():
        (source / name).write_bytes(content)
    return org, source, athletes, existing


def _run(org, source, *extra):
    out = StringIO()
    call_command("import_club_documents", "--org", org.slug, "--source", str(source), *extra, stdout=out)
    return out.getvalue()


def test_dry_run_counts_only_and_writes_nothing(club):
    org, source, _, _ = club
    with organization_context(org):
        before = Document.objects.count()
    output = _run(org, source, "--dry-run")
    assert "files: 8" in output and "skipped_extensions: 1" in output
    assert "exact_duplicates: 1" in output and "already_stored: 1" in output and "new_files: 6" in output
    assert "athlete_one: 5" in output and "athlete_ambiguous: 1" in output and "athlete_not_found: 1" in output
    for secret in ("Образцова", "Синтетов", "Неизвестнов", ".pdf"):
        assert secret not in output  # отчёт без имён и путей
    with organization_context(org):
        assert Document.objects.count() == before
    assert not AuditLog.objects.filter(action="club_documents_import").exists()


def test_import_links_marks_no_ai_and_is_idempotent(club):
    org, source, athletes, existing = club
    output = _run(org, source)
    assert "Образцова" not in output
    anna = athletes[("Образцова", "Анна")]
    ivan = athletes[("Синтетов", "Иван")]
    with organization_context(org):
        imported = Document.objects.exclude(pk=existing.pk)
        assert imported.count() == 6
        assert all(d.file.name.startswith("club-import/") for d in imported)  # не documents/: синхронизация не трогает
        for document in Document.objects.select_related("ai_analysis"):
            assert _needs_analysis(document) is False, "импорт не уходит на AI (BL-20)"
            assert _needs_analysis(document, force=True) is True
        assert DocumentAIAnalysis.objects.filter(status=DocumentAIAnalysis.Status.SKIPPED).count() == 7

        med = AthleteDocument.objects.filter(athlete=anna, doc_type=DocumentType.MED_CERT)
        assert med.count() == 3
        actual = med.get(is_actual=True)
        assert actual.document.original_name == "Образцова справка 2026.pdf"  # последняя версия из корня
        assert AthleteDocument.objects.get(athlete=anna, doc_type=DocumentType.OMS).is_actual
        assert AthleteDocument.objects.get(athlete=ivan, document=existing).doc_type == DocumentType.BIRTH_CERTIFICATE
        assert not AthleteDocument.objects.filter(doc_type=DocumentType.INSURANCE).exists()  # однофамильцы
        links = AthleteDocument.objects.count()
        documents = Document.objects.count()

    _run(org, source)  # повтор ничего не дублирует
    with organization_context(org):
        assert AthleteDocument.objects.count() == links
        assert Document.objects.count() == documents
    log = AuditLog.objects.filter(action="club_documents_import").first()
    assert log.organization == org and "Образцова" not in str(log.payload)


def test_existing_actual_document_is_not_replaced(club):
    org, source, athletes, _ = club
    anna = athletes[("Образцова", "Анна")]
    with organization_context(org):
        current = AthleteDocument.objects.create(
            athlete=anna,
            document=Document.objects.create(file="documents/2026/02/cur.pdf", original_name="cur.pdf"),
            doc_type=DocumentType.MED_CERT,
            is_actual=True,
        )
    _run(org, source)
    with organization_context(org):
        assert AthleteDocument.objects.get(athlete=anna, doc_type=DocumentType.MED_CERT, is_actual=True) == current


def test_certificate_reconcile_keeps_import_choice(club):
    """Сверка справок без срока выбирает самую новую по created_at — это должна быть версия, выбранная импортом."""
    org, source, athletes, _ = club
    _run(org, source)
    anna = athletes[("Образцова", "Анна")]
    with organization_context(org):
        reconcile_athlete_certificate_validity()
        actual = AthleteDocument.objects.get(athlete=anna, doc_type=DocumentType.MED_CERT, is_actual=True)
    assert actual.document.original_name == "Образцова справка 2026.pdf"


def test_already_linked_file_becomes_actual(club):
    """Файл уже был привязан к спортсмену недействующим, действующего этого типа нет — импорт делает его действующим."""
    org, source, athletes, existing = club
    ivan = athletes[("Синтетов", "Иван")]
    with organization_context(org):
        link = AthleteDocument.objects.create(
            athlete=ivan, document=existing, doc_type=DocumentType.BIRTH_CERTIFICATE, is_actual=False
        )
    _run(org, source)
    link.refresh_from_db()
    assert link.is_actual


def test_oms_file_linked_as_certificate_is_retyped(club):
    """До BL-40 полис ОМС привязывали справкой: импорт по имени файла переводит связь в «ОМС» и снимает «действующую справку»."""
    org, source, athletes, _ = club
    anna = athletes[("Образцова", "Анна")]
    content = (source / "Образцова ОМС.pdf").read_bytes()
    with organization_context(org):
        document = Document.objects.create(
            file="documents/2026/03/o.pdf", original_name="o.pdf", content_hash=hashlib.sha256(content).hexdigest()
        )
        link = AthleteDocument.objects.create(
            athlete=anna, document=document, doc_type=DocumentType.MED_CERT, is_actual=True
        )
    assert "will_retype_oms: 1" in _run(org, source, "--dry-run")
    _run(org, source)
    link.refresh_from_db()
    assert link.doc_type == DocumentType.OMS and link.is_actual
    with organization_context(org):
        actual_med = AthleteDocument.objects.get(athlete=anna, doc_type=DocumentType.MED_CERT, is_actual=True)
    assert actual_med.document.original_name == "Образцова справка 2026.pdf"


def test_file_without_extension_is_recognized_by_content(club):
    org, source, _, _ = club
    (source / "Архив" / "Образцова справка 2023").write_bytes(b"\xff\xd8\xff\xe0 synthetic jpeg")
    (source / "без расширения").write_bytes(b"plain text")
    output = _run(org, source, "--dry-run")
    assert "files: 9" in output and "skipped_extensions: 2" in output
    _run(org, source)
    with organization_context(org):
        document = Document.objects.get(original_name="Образцова справка 2023")
    assert document.file.name.endswith(".jpg") and document.mime_type == "image/jpeg"
