"""BL-18: тесты AI-анализа документов — разбор ответа анализатора (контракт), запись результата в анализ,
сопоставление ответа с документами и автопривязка. Анализатор подменён: наружу ничего не уходит. Данные синтетические."""

import copy
from unittest import mock

import pytest

from organizations.context import organization_context
from organizations.models import Organization
from school.document_ai import AnalyzerContractError, validate_analyzer_response
from school.document_binding import AutoBindResult
from school.models import Document, DocumentAIAnalysis, DocumentAIJobItem
from school.tasks import analyze_documents_batch_task, create_documents_ai_job

ATHLETE_DOC = {
    "doc_type": "athlete_specific",
    "confidence": 0.93,
    "title": "Медицинская справка",
    "extracted": {
        "person": {"last_name": "Синтетов", "first_name": "Иван", "middle_name": None, "birth_date": "2015-03-01"},
        "document_name": "Справка",
        "document_number": None,
        "issue_date": "2026-10-01",
        "valid_until": "2027-10-01",
        "organization": None,
        "sport": "горные лыжи",
        "admission": "allowed",
        "notes": [],
    },
    "issues": [],
}
COMPETITION_DOC = {
    "doc_type": "competition_general",
    "confidence": 1,
    "title": "Положение",
    "extracted": {
        "competition_name": "Первенство Синтетик",
        "event_dates": {"from": "2026-12-29", "to": None},
        "requirements": {"medical": ["справка"], "insurance": [], "age_categories": ["U10"], "documents_list": []},
    },
    "issues": ["нет даты окончания"],
}


def _response(results=(), errors=(), status="ok"):
    return {"request_id": "req-1", "status": status, "results": list(results), "errors": list(errors)}


def _ok(url, doc):
    return {"source_url": url, "ok": True, "doc": copy.deepcopy(doc)}


# --- Контракт ответа ---------------------------------------------------------------------------------------------


def test_valid_response_is_normalized():
    result = validate_analyzer_response(
        _response(
            [_ok("u1", ATHLETE_DOC), _ok("u2", COMPETITION_DOC), _ok("u3", {**ATHLETE_DOC, "doc_type": "other"})],
            [{"source_url": "u4", "stage": "download", "message": "404"}],
            status="partial",
        )
    )
    assert (result.request_id, result.status) == ("req-1", "partial")
    athlete, competition, other = (item["doc"] for item in result.results)
    assert athlete["extracted"]["person"]["full_name"] == "Синтетов Иван"
    assert athlete["extracted"]["valid_until"] == "2027-10-01"
    assert competition["confidence"] == 1.0 and isinstance(competition["confidence"], float)
    assert competition["extracted"]["event_dates"] == {"from": "2026-12-29", "to": None}
    assert other["extracted"] == {"summary": None, "guessed_category": None}
    assert result.errors == [{"source_url": "u4", "stage": "download", "message": "404"}]


def test_legacy_full_name_kept():
    doc = copy.deepcopy(ATHLETE_DOC)
    doc["extracted"]["person"] = {"full_name": "Образцова Анна", "birth_date": None}
    result = validate_analyzer_response(_response([_ok("u1", doc)]))
    assert result.results[0]["doc"]["extracted"]["person"]["full_name"] == "Образцова Анна"


def _broken(path, value):
    data = _response([_ok("u1", ATHLETE_DOC)], [{"source_url": "u2", "stage": "openai", "message": "x"}])
    target = data
    *head, last = path
    for key in head:
        target = target[key]
    target[last] = value
    return data


@pytest.mark.parametrize(
    ("path", "value", "message"),
    [
        (("request_id",), "", "request_id"),
        (("status",), "done", "status"),
        (("results",), {}, "results must be array"),
        (("results", 0, "ok"), False, "results[].ok"),
        (("results", 0, "source_url"), "", "results[].source_url"),
        (("results", 0, "doc", "doc_type"), "passport", "doc.doc_type"),
        (("results", 0, "doc", "confidence"), 1.5, "0..1"),
        (("results", 0, "doc", "confidence"), "high", "must be number"),
        (("results", 0, "doc", "issues"), [1], "doc.issues"),
        (("results", 0, "doc", "extracted", "valid_until"), "01.10.2027", "valid_until"),
        (("results", 0, "doc", "extracted", "admission"), "yes", "admission"),
        (("results", 0, "doc", "extracted", "person"), "Синтетов", "person must be object"),
        (("errors", 0, "stage"), "network", "errors[].stage"),
        (("errors", 0, "message"), "", "errors[].message"),
    ],
)
def test_contract_violations_rejected(path, value, message):
    with pytest.raises(AnalyzerContractError, match=message.replace("[", r"\[").replace("]", r"\]")):
        validate_analyzer_response(_broken(path, value))


def test_competition_requirements_must_be_string_lists():
    doc = copy.deepcopy(COMPETITION_DOC)
    doc["extracted"]["requirements"]["medical"] = "справка"
    with pytest.raises(AnalyzerContractError, match="requirements.medical"):
        validate_analyzer_response(_response([_ok("u1", doc)]))


# --- Пакетная задача: ответ → анализ документов --------------------------------------------------------------------


@pytest.fixture
def org(db, settings):
    settings.SITE_BASE_URL = "https://example.test"
    settings.STAGING_MODE = False
    organization = Organization.objects.create(slug="aiclub", name="Клуб анализа")
    with organization_context(organization):
        yield organization


def _docs(n):
    return [
        Document.objects.create(
            file=f"documents/d{i}.pdf",
            original_name=f"d{i}.pdf",
            mime_type="application/pdf",
            content_hash=f"{i}" * 64,
        )
        for i in range(1, n + 1)
    ]


def _run(documents, analyzer, *, bind=None):
    job = create_documents_ai_job(document_ids=[d.pk for d in documents])
    with (
        mock.patch("school.tasks._try_reserve_docs_analyzer_budget", return_value=True),
        mock.patch("school.tasks.call_docs_analyzer", side_effect=analyzer) as call,
        mock.patch(
            "school.tasks.auto_bind_document_by_analysis", return_value=bind or AutoBindResult(bound=False)
        ) as auto_bind,
        mock.patch("school.tasks.sync_athlete_document_from_analysis") as sync,
    ):
        summary = analyze_documents_batch_task(
            document_ids=[d.pk for d in documents], request_id="req-1", job_id=str(job.pk)
        )
    return job, summary, call, auto_bind, sync


def test_batch_maps_results_errors_and_missing_to_documents(org):
    ok_doc, failed_doc, missing_doc = _docs(3)

    def analyzer(*, payload):
        urls = payload["urls"]
        assert len(urls) == 3 and all(u.startswith("https://example.test/") for u in urls)
        return validate_analyzer_response(
            _response(
                [_ok(urls[0], ATHLETE_DOC)],
                [{"source_url": urls[1], "stage": "download", "message": "файл недоступен"}],
                status="partial",
            )
        )

    job, summary, call, auto_bind, sync = _run([ok_doc, failed_doc, missing_doc], analyzer)
    assert call.call_count == 1
    assert summary == {"request_id": "req-1", "status": "partial", "processed": 3, "results": 1, "errors": 1}

    ok = DocumentAIAnalysis.objects.get(document=ok_doc)
    assert ok.status == DocumentAIAnalysis.Status.OK and ok.is_analyzed_successfully
    assert ok.extracted["valid_until"] == "2027-10-01" and ok.confidence == pytest.approx(0.93)
    assert ok.content_hash_snapshot == ok_doc.content_hash and ok.auto_bound is False
    failed = DocumentAIAnalysis.objects.get(document=failed_doc)
    assert (failed.status, failed.error_stage, failed.error_message) == (
        DocumentAIAnalysis.Status.FAILED_DOWNLOAD,
        "download",
        "файл недоступен",
    )
    missing = DocumentAIAnalysis.objects.get(document=missing_doc)
    assert missing.status == DocumentAIAnalysis.Status.ERROR and not missing.is_analyzed_successfully
    # привязка и синхронизация — только для разобранного документа
    assert [c.args[0].pk for c in auto_bind.call_args_list] == [ok_doc.pk]
    assert [c.args[0].pk for c in sync.call_args_list] == [ok_doc.pk]
    items = dict(DocumentAIJobItem.objects.filter(job=job).values_list("document_id", "status"))
    assert items == {
        ok_doc.pk: DocumentAIJobItem.Status.COMPLETED,
        failed_doc.pk: DocumentAIJobItem.Status.FAILED,
        missing_doc.pk: DocumentAIJobItem.Status.FAILED,
    }


def test_auto_bind_result_recorded(org):
    (document,) = _docs(1)

    def analyzer(*, payload):
        return validate_analyzer_response(_response([_ok(payload["urls"][0], ATHLETE_DOC)]))

    _run([document], analyzer, bind=AutoBindResult(bound=True, entity_type="athlete", entity_id=42))
    analysis = DocumentAIAnalysis.objects.get(document=document)
    assert (analysis.auto_bound, analysis.bound_entity_type, analysis.bound_entity_id) == (True, "athlete", 42)
    assert analysis.bound_at is not None


def test_contract_error_marks_all_failed_validation(org):
    documents = _docs(2)

    def analyzer(*, payload):
        raise AnalyzerContractError("status must be ok|partial|error")

    job, summary, *_ = _run(documents, analyzer)
    assert summary["status"] == "failed_validation"
    statuses = set(DocumentAIAnalysis.objects.filter(document__in=documents).values_list("status", flat=True))
    assert statuses == {DocumentAIAnalysis.Status.FAILED_VALIDATION}
    assert set(DocumentAIJobItem.objects.filter(job=job).values_list("status", flat=True)) == {
        DocumentAIJobItem.Status.FAILED
    }


def test_analysed_document_not_sent_again(org):
    (document,) = _docs(1)

    def analyzer(*, payload):
        return validate_analyzer_response(_response([_ok(payload["urls"][0], ATHLETE_DOC)]))

    _run([document], analyzer)
    _, summary, call, *_ = _run([document], analyzer)
    assert call.call_count == 0 and summary["processed"] == 0
