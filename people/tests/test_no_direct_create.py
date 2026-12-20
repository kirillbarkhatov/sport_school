"""BL-70: `Person` создаётся только сервисом `people` — прямое создание в коде приложений роняет тест.

Проверка по AST (как `tests/test_pd_files.py` для файлов): `Person.objects.create`, `Person.all_objects.create`,
`get_or_create` / `update_or_create` / `bulk_create` у менеджеров `Person`, вызов `Person(...)`."""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SKIP_DIRS = {"people", "migrations", "tests", "node_modules", "frontend", ".venv", "venv", "staticfiles", "media"}
SKIP_FILES = {"organizations/management/commands/orgs_create_demo.py"}  # демо-данные, своя организация
CREATE_METHODS = {"create", "get_or_create", "update_or_create", "bulk_create"}


def _is_person(node) -> bool:
    return (
        isinstance(node, ast.Name)
        and node.id == "Person"
        or (isinstance(node, ast.Attribute) and node.attr == "Person")
    )


def violations(source: str) -> list[int]:
    lines = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if _is_person(func):
            lines.append(node.lineno)
        elif (
            isinstance(func, ast.Attribute)
            and func.attr in CREATE_METHODS
            and isinstance(func.value, ast.Attribute)
            and func.value.attr in {"objects", "all_objects", "_base_manager", "_default_manager"}
            and _is_person(func.value.value)
        ):
            lines.append(node.lineno)
    return lines


def _python_files():
    for path in ROOT.rglob("*.py"):
        rel = path.relative_to(ROOT)
        if SKIP_DIRS & set(rel.parts[:-1]) or rel.as_posix() in SKIP_FILES:
            continue
        if rel.name.startswith("test") or rel.name == "conftest.py":
            continue
        yield rel, path


def test_detector_finds_direct_creation():
    sample = "Person.objects.create(name='x')\nPerson(name='y').save()\nPerson.all_objects.get_or_create(a=1)\n"
    assert sorted(violations(sample)) == [1, 2, 3]
    assert violations("people.create_person(source='x')\nPersonForm(data)\n") == []


def test_person_is_created_only_by_people_service():
    found = []
    for rel, path in _python_files():
        found += [f"{rel}:{line}" for line in violations(path.read_text(encoding="utf-8"))]
    assert not found, "Person создаётся мимо сервиса people (people.services): " + ", ".join(found)
