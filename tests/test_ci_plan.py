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
        ".github/workflows/ci.yml",
        "config/settings.py",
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
    assert result == {"mode": "quick", "frontend": "true", "targets": ""}
