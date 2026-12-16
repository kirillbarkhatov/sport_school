"""BL-47: документы, выгрузки и изображения не попадают в репозиторий вне разрешённых каталогов."""

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("check_pd_files", ROOT / "scripts" / "check_pd_files.py")
check = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(check)


@pytest.mark.parametrize(
    "path",
    [
        "scan.pdf",
        "docs/Справка.PDF",
        "school/fixtures/athletes.xlsx",
        "tests/data/passport.jpg",
        "photo.HEIC",
        "export.csv",
        "frontend/src/screens/omc.png",
        "documents/archive.zip",
        "Согласие.docx",
    ],
)
def test_documents_and_images_outside_allowlist_are_rejected(path):
    assert check.violations([path]) == [path]


@pytest.mark.parametrize(
    "path",
    [
        "static/img/favicon.ico",
        "static/img/logo.png",
        "media/logo.jpg",
        "frontend/public/cabinet-640x360.png",
        "tests/fixtures/synthetic/protocol.xlsx",
        "federations/tests/fixtures/synthetic/scan.pdf",
        "school/models.py",
        "docs/backlog/README.md",
        "federations/tests/fixtures/fgsspb_card.html",
    ],
)
def test_code_static_and_synthetic_samples_pass(path):
    assert check.violations([path]) == []


def test_media_other_than_logo_is_rejected():
    assert check.violations(["media/documents/1.pdf"]) == ["media/documents/1.pdf"]


def test_repository_has_no_forbidden_files():
    """Весь репозиторий (или образ для тестов, где нет .git) проходит проверку."""
    assert check.violations(check.repo_files(ROOT)) == []


def test_cli_exit_codes(capsys):
    assert check.main(["static/a.png"]) == 0
    assert check.main(["a.pdf"]) == 1
    assert "a.pdf" in capsys.readouterr().err
