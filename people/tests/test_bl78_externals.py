"""BL-78: «внешние» персоны не создаются; отчёт для решения владельца. Данные синтетические."""

import ast
import datetime as dt
import io

import pytest
from django.core.management import call_command

from federations.models import ExternalAthlete, FedSource
from organizations.context import organization_context
from organizations.models import Organization
from people.externals import NO_REFS, NO_REFS_FOUND, WITH_REFS, external_rows
from people.services import PeopleError, create_person
from people.tests.test_no_direct_create import ROOT
from school.models import Athlete, Group, Person

CREATION_CALLS = {"create", "get_or_create", "update_or_create", "create_person", "find_or_create_person", "Person"}
SKIP_DIRS = {"migrations", "tests", "node_modules", "frontend", ".venv", "venv", "staticfiles", "media"}


def _external_true_creations(source: str) -> list[int]:
    lines = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call):
            continue
        name = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
        if name not in CREATION_CALLS:
            continue
        for kw in node.keywords:
            if kw.arg == "is_external" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                lines.append(node.lineno)
    return lines


def test_detector_finds_creation():
    assert _external_true_creations("Person.objects.create(surname='x', is_external=True)") == [1]
    assert _external_true_creations("create_person(org, source='s', is_external=True)") == [1]
    assert _external_true_creations("qs.update(is_external=True)") == []  # пометка существующих (R2-5) — не создание


def test_no_code_path_creates_external_person():
    found = []
    for path in ROOT.rglob("*.py"):
        rel = path.relative_to(ROOT)
        if set(rel.parts) & SKIP_DIRS:
            continue
        found += [f"{rel}:{line}" for line in _external_true_creations(path.read_text(encoding="utf-8"))]
    assert found == []


@pytest.mark.django_db
def test_service_refuses_external():
    org = Organization.objects.get(slug="ksclub")
    with pytest.raises(PeopleError):
        create_person(org, source="test", surname="Внешняя", name="Синтетик", is_external=True)
    assert not Person.all_objects.filter(surname="Внешняя").exists()


@pytest.mark.django_db
def test_report_groups_and_federation_match():
    org = Organization.objects.get(slug="ksclub")
    source = FedSource.objects.get(code="fgsspb")
    with organization_context(org):
        found = Person.objects.create(
            surname="Внешнева", name="Синтетик", date_of_birth=dt.date(2012, 3, 1), is_external=True
        )
        lonely = Person.objects.create(
            surname="Одинокова", name="Синтетик", date_of_birth=dt.date(2012, 3, 1), is_external=True
        )
        used = Person.objects.create(surname="Занятова", name="Синтетик", is_external=True)
        athlete = Athlete.objects.create(person=used)
        group = Group.objects.create(name="Синтетическая группа")
        group.athletes.add(athlete)
        Person.all_objects.filter(pk=used.pk).update(is_external=True)  # группа снимает пометку (R2-5) — вернуть
        Person.objects.create(surname="Клубнова", name="Синтетик")  # не внешняя — не в отчёте
    fed = ExternalAthlete.objects.create(
        source=source, external_id="x1", full_name="ВНЕШНЕВА Синтетик", birth_year=2012
    )

    rows = {row.person_id: row for row in external_rows(org)}

    assert set(rows) == {found.pk, lonely.pk, used.pk}
    assert rows[found.pk].group == NO_REFS_FOUND and rows[found.pk].federation_ids == [fed.pk]
    assert rows[lonely.pk].group == NO_REFS
    assert rows[used.pk].group == WITH_REFS and "athlete:school.group.athletes" in rows[used.pk].refs

    out = io.StringIO()
    call_command("people_external_report", "--org", "ksclub", "--details", stdout=out)
    text = out.getvalue()
    assert "«Внешних» персон: 3" in text and f"person={found.pk}" in text
    assert "Внешнева" not in text and "Синтетик" not in text  # в выводе только номера
