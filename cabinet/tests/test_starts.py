"""BL-39, BL-44: «Старты» в Кабинете — заявки, документы соревнований (только открытые участникам и только тех
соревнований, куда заявлен спортсмен), результаты трансляций школы с местом. Данные синтетические."""

import copy
import datetime as dt

import pytest
from django.core.files.base import ContentFile
from django.utils import timezone

from organizations.context import organization_context
from results import services
from results.models import ResultEntry, ResultsEvent
from results.tests.fixtures import protocols
from school.models import Competition, CompetitionDocument, CompetitionEntry, Document, DocumentType

from .test_cabinet_api import _api, world  # noqa: F401
from .test_documents import _ready

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def media(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path


def _doc(name):
    document = Document(original_name=name, mime_type="application/pdf", size=9)
    document.file.save(f"documents/{name}", ContentFile(b"%PDF-1.4\n"), save=False)
    document.save()
    return document


def _comp_doc(competition, doc_type, *, public=True, title=""):
    return CompetitionDocument.objects.create(
        competition=competition, document=_doc(f"{doc_type}.pdf"), doc_type=doc_type, is_public=public, title=title
    )


def _event(competition):
    event = ResultsEvent.objects.create(
        title="Кубок Синтетик", source_kind=ResultsEvent.SourceKind.MANUAL, competition=competition
    )
    services.ingest_snapshot(event.pk, copy.deepcopy(protocols.format_a_two_runs()), now=timezone.now())
    services.set_status(event.pk, ResultsEvent.Status.RUNNING)
    services.set_status(event.pk, ResultsEvent.Status.FINISHED)
    ResultsEvent.objects.filter(pk=event.pk).update(public_enabled=True)
    return event


def test_starts_entries_documents_and_results(world):  # noqa: F811
    d, client, token = _ready(world)
    org = world.orgs["KS"]
    today = timezone.localdate()
    with organization_context(org):
        upcoming = Competition.objects.create(name="Первенство Синтетик", date=today + dt.timedelta(days=10))
        past = Competition.objects.create(name="Кубок Синтетик", date=today - dt.timedelta(days=30))
        other = Competition.objects.create(name="Чужой старт", date=today + dt.timedelta(days=5))
        CompetitionEntry.objects.create(athlete=d.athlete, competition=upcoming)
        CompetitionEntry.objects.create(athlete=d.athlete, competition=past, result="3 место")
        regulation = _comp_doc(upcoming, DocumentType.REGULATION, title="Положение")
        hidden = _comp_doc(upcoming, DocumentType.START_LIST, public=False)
        personal = _comp_doc(upcoming, DocumentType.MED_CERT)
        foreign = _comp_doc(other, DocumentType.REGULATION)
        event = _event(past)
        entry = ResultEntry.objects.filter(event=event).order_by("pk").first()
        entry.athlete = d.athlete
        entry.save(update_fields=["athlete"])

    data = _api(client, token, "athlete-starts", d.athlete.pk).json()
    assert [s["name"] for s in data] == ["Первенство Синтетик", "Кубок Синтетик"]
    first, second = data
    assert first["upcoming"] is True and first["entered"] is True
    assert [doc["id"] for doc in first["documents"]] == [regulation.pk]
    assert first["documents"][0]["label"] == "Положение"
    assert second["result_note"] == "3 место" and second["upcoming"] is False
    (result,) = second["results"]
    assert result["group"] == entry.group.name and result["live_url"] == f"/live/{event.public_token}"
    assert result["of"] and (result["place"] is None or 1 <= result["place"] <= result["of"])

    # ссылка на открытый документ — файл отдаётся; скрытый, личный и чужой — 404
    response = _api(client, token, "start-document-link", d.athlete.pk, regulation.pk, method="post")
    assert response.status_code == 200
    file_response = client.get(response.json()["url"])
    assert file_response.status_code == 200 and file_response["Cache-Control"] == "no-store"
    for item in (hidden, personal, foreign):
        assert _api(client, token, "start-document-link", d.athlete.pk, item.pk, method="post").status_code == 404
    # чужой спортсмен
    assert _api(client, token, "athlete-starts", d.stranger.pk).status_code == 404


def test_start_file_link_rechecks_entry(world):  # noqa: F811
    d, client, token = _ready(world)
    with organization_context(world.orgs["KS"]):
        competition = Competition.objects.create(name="Старт Синтетик", date=timezone.localdate())
        entry = CompetitionEntry.objects.create(athlete=d.athlete, competition=competition)
        doc = _comp_doc(competition, DocumentType.SCHEDULE)
    url = _api(client, token, "start-document-link", d.athlete.pk, doc.pk, method="post").json()["url"]
    with organization_context(world.orgs["KS"]):
        entry.delete()
    assert client.get(url).status_code == 404


def test_draft_and_hidden_broadcasts_not_shown(world):  # noqa: F811
    d, client, token = _ready(world)
    with organization_context(world.orgs["KS"]):
        event = ResultsEvent.objects.create(title="Черновик", source_kind=ResultsEvent.SourceKind.MANUAL)
        services.ingest_snapshot(event.pk, copy.deepcopy(protocols.format_a_two_runs()), now=timezone.now())
        ResultEntry.objects.filter(event=event).update(athlete=d.athlete)
    assert _api(client, token, "athlete-starts", d.athlete.pk).json() == []
