"""BL-19: тот же файл (по `Document.content_hash`) повторно в AI не уходит. Данные синтетические, AI не вызывается."""

import datetime as dt

import pytest
from django.utils import timezone

from organizations.context import organization_context
from organizations.models import Organization
from school.models import Document, DocumentAIAnalysis, DocumentAIJobItem
from school.tasks import _needs_analysis, _select_for_analysis, create_documents_ai_job

pytestmark = pytest.mark.django_db

HASH = "a" * 64


@pytest.fixture
def org():
    organization = Organization.objects.create(slug="hashclub", name="Клуб хешей")
    with organization_context(organization):
        yield organization


def _doc(name, content_hash=HASH):
    return Document.objects.create(
        file=f"documents/{name}", original_name=name, mime_type="application/pdf", content_hash=content_hash
    )


def _ok(document, **extra):
    return DocumentAIAnalysis.objects.create(
        document=document,
        status=DocumentAIAnalysis.Status.OK,
        doc_type=DocumentAIAnalysis.DocType.ATHLETE_SPECIFIC,
        confidence=0.9,
        title="Справка синтетическая",
        extracted={"valid_until": "2027-01-01"},
        issues=[],
        is_analyzed_successfully=True,
        document_updated_at_snapshot=document.updated_at,
        analyzed_at=timezone.now(),
        **extra,
    )


def _touch(document):
    Document.objects.filter(pk=document.pk).update(updated_at=timezone.now() + dt.timedelta(minutes=5))
    document.refresh_from_db()
    return Document.objects.select_related("ai_analysis").get(pk=document.pk)


def test_same_hash_not_reanalysed_after_card_edit(org):
    document = _doc("a.pdf")
    _ok(document, content_hash_snapshot=HASH)
    document = _touch(document)
    assert _needs_analysis(document) is False
    # содержимое сменилось — анализ нужен
    Document.objects.filter(pk=document.pk).update(content_hash="b" * 64)
    assert _needs_analysis(Document.objects.select_related("ai_analysis").get(pk=document.pk)) is True


def test_legacy_analysis_without_hash_uses_updated_at(org):
    document = _doc("legacy.pdf")
    _ok(document)  # анализ до BL-19: хеша в снимке нет
    assert _needs_analysis(Document.objects.select_related("ai_analysis").get(pk=document.pk)) is False
    assert _needs_analysis(_touch(document)) is True


def test_copy_of_analysed_file_reuses_result(org):
    source = _doc("first.pdf")
    _ok(source, content_hash_snapshot=HASH, auto_bound=True, bound_entity_type="athlete", bound_entity_id=1)
    copy = _doc("copy.pdf")
    other = _doc("other.pdf", content_hash="c" * 64)
    job = create_documents_ai_job(document_ids=[copy.pk, other.pk])
    assert list(DocumentAIJobItem.objects.filter(job=job).values_list("document_id", flat=True)) == [other.pk]
    reused = DocumentAIAnalysis.objects.get(document=copy)
    assert reused.is_analyzed_successfully and reused.extracted == {"valid_until": "2027-01-01"}
    assert reused.content_hash_snapshot == HASH and reused.request_id == f"reused:{source.pk}"
    assert reused.auto_bound is False and reused.bound_entity_id is None  # привязку решает обычный поток


def test_force_and_other_org_are_not_reused(org):
    _ok(_doc("first.pdf"), content_hash_snapshot=HASH)
    copy = _doc("copy.pdf")
    assert _select_for_analysis([copy], force=True) == [copy]
    assert not DocumentAIAnalysis.objects.filter(document=copy).exists()
    foreign = Organization.objects.create(slug="foreignhash", name="Чужой клуб")
    with organization_context(foreign):
        lonely = _doc("same-bytes.pdf")
        assert _select_for_analysis([lonely], force=False) == [lonely]


def test_skipped_document_stays_skipped(org):
    _ok(_doc("first.pdf"), content_hash_snapshot=HASH)
    imported = _doc("imported.pdf")
    DocumentAIAnalysis.objects.create(document=imported, status=DocumentAIAnalysis.Status.SKIPPED)
    imported = Document.objects.select_related("ai_analysis").get(pk=imported.pk)
    assert _select_for_analysis([imported], force=False) == []
    assert DocumentAIAnalysis.objects.get(document=imported).status == DocumentAIAnalysis.Status.SKIPPED
