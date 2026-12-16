#!/usr/bin/env python3
"""Не пускает в git документы, выгрузки и фотографии вне разрешённых каталогов (BL-47).

Репозиторий публичный. Реальные документы спортсменов, выгрузки и фото лежат только в `.local/`
(в `.gitignore`). Здесь — защита от случайного `git add`: файл с расширением документа или изображения
проходит, только если его путь в явном списке разрешённых (статика, иконки, синтетические образцы тестов).

Запуск: `scripts/check_pd_files.py <файлы…>` (так его вызывает pre-commit) или `--all` — все файлы из
`git ls-files`. Код выхода 1, если есть нарушения.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

# Документы, таблицы, архивы и изображения: в них обычно и оказываются персональные данные.
CHECKED = re.compile(
    r"\.(pdf|docx?|odt|rtf|xlsx?|xlsm|ods|csv|heic|heif|jpe?g|png|webp|gif|tiff?|bmp|zip|rar|7z)$",
    re.IGNORECASE,
)

# Разрешённые места. Новый каталог добавляется сюда явно, с пояснением.
ALLOWED = [
    re.compile(p)
    for p in (
        r"^static/",  # статика сайта: иконки, фавикон, заглушки
        r"^media/logo\.jpg$",  # логотип клуба
        r"^frontend/public/",  # статика фронтенда (иконки Mini App)
        r"^frontend/src/assets/",
        r"(^|/)tests?/fixtures/synthetic/",  # синтетические образцы для тестов, без реальных людей
        r"^docs/img/",  # схемы и скриншоты документации без персональных данных
    )
]


def is_allowed(path: str) -> bool:
    path = path.replace("\\", "/").removeprefix("./")
    if not CHECKED.search(path):
        return True
    return any(p.search(path) for p in ALLOWED)


def violations(paths: list[str]) -> list[str]:
    return [p for p in paths if not is_allowed(p)]


# Каталоги, которые не попадают в git и в образ: при обходе без git их не смотрим.
SKIP_DIRS = {".git", ".local", ".venv", "node_modules", "staticfiles", "media", "backups", "dist", "coverage"}


def repo_files(root: Path) -> list[str]:
    """Файлы репозитория: из `git ls-files`, а без git (образ для тестов) — обходом каталога."""
    if (root / ".git").exists():
        out = subprocess.run(["git", "ls-files"], cwd=root, capture_output=True, text=True, check=True).stdout
        return out.splitlines()
    files = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith((".pytest", ".ruff"))]
        rel = Path(dirpath).relative_to(root)
        files += [(rel / f).as_posix() for f in filenames]
    return files


def main(argv: list[str]) -> int:
    if argv == ["--all"]:
        paths = repo_files(Path(__file__).resolve().parent.parent)
    else:
        paths = argv
    bad = violations(paths)
    if not bad:
        return 0
    print("Документы, выгрузки и изображения вне разрешённых каталогов (BL-47):", file=sys.stderr)
    for p in bad:
        print(f"  {p}", file=sys.stderr)
    print(
        "Реальные данные — только в .local/. Синтетический образец для теста — в tests/fixtures/synthetic/.\n"
        "Новый разрешённый каталог — в ALLOWED в scripts/check_pd_files.py.",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
