"""BL-40: реестр документов сезона — статусы по сроку, фильтры, выгрузка XLSX с журналом, изоляция организаций.
Данные синтетические."""

from datetime import date, timedelta
from io import BytesIO

import pytest
from django.core.cache import cache
from django.test import Client
from django.urls import reverse
from openpyxl import load_workbook

from organizations.context import organization_context
from organizations.models import AuditLog, Organization, OrgDomain
from school import document_status as ds
from school import registry
from school.models import Athlete, AthleteDocument, Document, DocumentType, Group, Person
from users.models import User

pytestmark = pytest.mark.django_db

TODAY = date(2026, 12, 16)


def _doc(athlete, doc_type, valid_until=None, *, actual=True):
    document = Document.objects.create(file="documents/x.pdf", original_name="x.pdf")
    return AthleteDocument.objects.create(
        athlete=athlete, document=document, doc_type=doc_type, valid_until=valid_until, is_actual=actual
    )


def _athlete(surname, group=None):
    athlete = Athlete.objects.create(
        person=Person.objects.create(surname=surname, name="Тест", date_of_birth=date(2015, 3, 1)),
        first_season="unknown",
    )
    if group:
        group.athletes.add(athlete)
    return athlete


@pytest.fixture
def season(settings):
    settings.ALLOWED_HOSTS = ["*"]
    settings.ORGS_ENFORCE_SCOPING = True
    cache.clear()  # хост → организация кэшируется, а организации создаются заново в каждом тесте
    ks = Organization.objects.create(slug="registryclub", name="Клуб реестра")
    OrgDomain.objects.create(organization=ks, host="registry.example")
    other = Organization.objects.create(slug="otherclub", name="Другой клуб")
    OrgDomain.objects.create(organization=other, host="other.example")
    with organization_context(ks):
        boys = Group.objects.create(name="Мальчики")
        full = _athlete("Полнов", boys)
        _doc(full, DocumentType.MED_CERT, TODAY + timedelta(days=200))
        _doc(full, DocumentType.INSURANCE, TODAY + timedelta(days=100))
        _doc(full, DocumentType.INSURANCE, None)
        _doc(full, DocumentType.BIRTH_CERTIFICATE)
        _doc(full, DocumentType.OMS)
        expiring = _athlete("Срочнов", boys)
        _doc(expiring, DocumentType.MED_CERT, TODAY + timedelta(days=10))
        empty = _athlete("Пустов")
    with organization_context(other):
        _athlete("Чужаков")
    return {"ks": ks, "other": other, "boys": boys, "full": full, "expiring": expiring, "empty": empty}


def test_status_rules():
    doc = AthleteDocument(valid_until=TODAY + timedelta(days=31))
    assert ds.status_for(DocumentType.MED_CERT, doc, TODAY) == ds.OK
    doc.valid_until = TODAY + timedelta(days=30)
    assert ds.status_for(DocumentType.MED_CERT, doc, TODAY) == ds.EXPIRING
    doc.valid_until = TODAY - timedelta(days=1)
    assert ds.status_for(DocumentType.INSURANCE, doc, TODAY) == ds.EXPIRED
    doc.valid_until = None
    assert ds.status_for(DocumentType.INSURANCE, doc, TODAY) == ds.NO_DATE
    assert ds.status_for(DocumentType.OMS, doc, TODAY) == ds.OK  # бессрочный: важно наличие
    assert ds.status_for(DocumentType.OMS, None, TODAY) == ds.MISSING


def test_dated_document_wins_over_undated(season):
    """В PostgreSQL DESC ставит NULL первыми — документ без срока не должен закрывать действующий со сроком."""
    with organization_context(season["ks"]):
        docs = ds.actual_documents([season["full"].pk])
    assert docs[(season["full"].pk, DocumentType.INSURANCE)].valid_until == TODAY + timedelta(days=100)


def _surnames(criteria, org):
    with organization_context(org):
        return [row["surname"] for row in registry.rows(criteria, today=TODAY)]


def test_rows_and_filters(season):
    ks = season["ks"]
    assert _surnames(registry.Criteria(), ks) == ["Полнов", "Пустов", "Срочнов"]
    assert _surnames(registry.Criteria(group=season["boys"].pk), ks) == ["Полнов", "Срочнов"]
    assert _surnames(registry.Criteria(status="attention"), ks) == ["Пустов", "Срочнов"]
    assert _surnames(registry.Criteria(status=ds.EXPIRING), ks) == ["Срочнов"]
    assert _surnames(registry.Criteria(doc_type=DocumentType.MED_CERT, status=ds.MISSING), ks) == ["Пустов"]
    assert _surnames(registry.Criteria(q="пол"), ks) == ["Полнов"]
    with organization_context(ks):
        row = registry.rows(registry.Criteria(q="Полнов"), today=TODAY)[0]
    assert [c["type"] for c in row["documents"]] == list(ds.SEASON_DOCUMENTS)
    assert {c["status"] for c in row["documents"]} == {ds.OK}


def test_bad_query_values_are_ignored():
    criteria = registry.Criteria.from_query({"group": "1;drop", "doc": "passport", "status": "x", "q": " а " * 100})
    assert criteria.group is None and criteria.doc_type == "" and criteria.status == ""
    assert len(criteria.q) <= 100


def test_organizations_are_isolated(season):
    assert "Чужаков" not in _surnames(registry.Criteria(), season["ks"])
    assert _surnames(registry.Criteria(), season["other"]) == ["Чужаков"]


@pytest.fixture
def staff_client(season):
    user = User.objects.create(email="registry-admin@example.com", is_approved=True, is_staff=True, is_superuser=True)
    client = Client(HTTP_HOST="registry.example")
    client.force_login(user)
    return client, user


def test_page_shows_only_own_organization(staff_client):
    client, _ = staff_client
    response = client.get(reverse("school:season_registry"), {"status": "attention"})
    assert response.status_code == 200
    content = response.content.decode()
    assert "Срочнов" in content and "Пустов" in content
    assert "Полнов" not in content and "Чужаков" not in content


def test_export_xlsx_and_audit(staff_client, season):
    client, user = staff_client
    response = client.get(reverse("school:season_registry_export"), {"group": season["boys"].pk})
    assert response.status_code == 200
    assert response["Cache-Control"] == "no-store"
    assert "season_documents_" in response["Content-Disposition"]
    sheet = load_workbook(BytesIO(response.content)).active
    values = list(sheet.values)
    assert values[0][:5] == ("Фамилия", "Имя", "Отчество", "Дата рождения", "Группы")
    assert values[0][5:] == tuple(DocumentType(t).label for t in ds.SEASON_DOCUMENTS)
    assert [v[0] for v in values[1:]] == ["Полнов", "Срочнов"]
    assert values[2][6] == "нет"  # у Срочнова нет страховки
    log = AuditLog.objects.get(action="registry_export")
    assert log.actor == user and log.organization == season["ks"]
    assert log.payload["rows"] == 2
    assert "Полнов" not in str(log.payload)  # в журнале только числа и фильтры
