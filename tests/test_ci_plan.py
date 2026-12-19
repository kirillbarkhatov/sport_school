"""Режим выката в dev (scripts/ci_plan.py): метка в теме, принудительный full, цели pytest для fix."""

import importlib.util
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location(
    "ci_plan", Path(__file__).resolve().parent.parent / "scripts/ci_plan.py"
)
ci_plan = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ci_plan)


@pytest.mark.parametrize(
    ("message", "mode"),
    [
        ("Merge PR #9: BL-1 — фича", "full"),
        ("[quick] Merge PR #9: правка текста", "quick"),
        ("[fix] Merge PR #9: D1 — 500 в карточке\n\nтело", "fix"),
        ("Merge PR #9\n\n[fix] в теле не считается", "full"),
    ],
)
def test_requested_mode(message, mode):
    assert ci_plan.plan(message, ["manage_api/roster.py"])["mode"] == mode


@pytest.mark.parametrize(
    "path",
    [
        "school/migrations/0060_x.py",
        "poetry.lock",
        "pyproject.toml",
        "Dockerfile",
        "docker-compose.yml",
        "frontend/package-lock.json",
        "scripts/deploy_dev.sh",
        "config/settings.py",
        "config/wsgi.py",
    ],
)
def test_full_only_changes_force_full(path):
    for message in ("[fix] Merge", "[quick] Merge"):
        assert ci_plan.plan(message, ["manage_api/roster.py", path])["mode"] == "full"


def test_fix_targets_affected_apps_and_checks():
    result = ci_plan.plan(
        "[fix] Merge",
        [
            "manage_api/roster.py",
            "manage_api/tests/test_manage_staff.py",
            "docs/backlog/README.md",
            "tests/test_ci_plan.py",
        ],
    )
    targets = result["targets"].split()
    assert "manage_api" in targets and "tests/test_ci_plan.py" in targets
    assert {"tests/test_smoke.py", "tests/test_site_access.py", "tests/test_pd_files.py"} <= set(targets)
    assert "docs" not in targets and result["frontend"] == "false"


def test_frontend_flag_and_no_targets_outside_fix():
    result = ci_plan.plan("[quick] Merge", ["frontend/src/cabinet/App.tsx"])
    assert result == {"mode": "quick", "frontend": "true", "actionlint": "false", "targets": ""}


@pytest.mark.parametrize(
    "files",
    [
        [".github/workflows/ci.yml"],
        ["docs/backlog/README.md", "README.md", "CLAUDE.md"],
        ["tests/test_ci_plan.py", "manage_api/tests/test_manage_staff.py", "api/tests.py"],
        [".github/workflows/tests.yml", "docs/adr/0001-live-frontend-spa.md", "tests/conftest.py"],
    ],
)
def test_only_ci_docs_and_tests_skip_deploy(files):
    for message in ("Merge PR #9", "[fix] Merge", "[quick] Merge"):
        assert ci_plan.plan(message, files)["mode"] == "none"


def test_github_no_longer_forces_full_and_runs_actionlint():
    result = ci_plan.plan("[quick] Merge", [".github/workflows/ci.yml", "manage_api/roster.py"])
    assert result["mode"] == "quick" and result["actionlint"] == "true"
    assert ci_plan.plan("[quick] Merge", ["manage_api/roster.py"])["actionlint"] == "false"


def test_code_or_frontend_change_is_deployed():
    assert ci_plan.plan("Merge", ["docs/x.md", "school/models.py"])["mode"] == "full"
    assert ci_plan.plan("[quick] Merge", ["docs/x.md", "frontend/src/manage/App.tsx"])["mode"] == "quick"
    assert ci_plan.plan("Merge", ["scripts/check_pd_files.py"])["mode"] == "full"


def test_empty_diff_is_full():
    assert ci_plan.plan("Merge", [])["mode"] == "full"
