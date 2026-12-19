#!/usr/bin/env python3
"""Режим выката в dev для CI (.github/workflows/ci.yml): full / quick / fix / none.

Метка в теме merge-коммита: `[fix]` или `[quick]`, без метки — full. Изменения, которые требуют полного выката
(миграции, зависимости, образ, compose, деплой, настройки), переводят в full независимо от метки.
Если меняются только CI, документы и тесты — режим none: actionlint и тесты, деплоя нет (BL-61).

Печатает строки для $GITHUB_OUTPUT: mode, frontend (true/false), actionlint (true/false), targets (пути pytest
для fix).
Запуск локально: MESSAGE="[fix] …" python3 scripts/ci_plan.py [base] [head]
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Любое из этого в диффе — только полный выкат
FULL_ONLY = (
    re.compile(r"(^|/)migrations/[^/]+\.py$"),
    re.compile(r"^(pyproject\.toml|poetry\.lock|Dockerfile|\.dockerignore)$"),
    re.compile(r"^docker-compose[^/]*\.ya?ml$"),
    re.compile(r"^frontend/package(-lock)?\.json$"),
    re.compile(r"^scripts/(deploy_dev\.sh|ci_plan\.py)$"),
    re.compile(r"^config/"),  # настройки затрагивают всё приложение
)
# Только это в диффе — выкатывать нечего: тесты (и actionlint, если менялся CI), без деплоя
NO_DEPLOY = (
    re.compile(r"^\.github/"),
    re.compile(r"^docs/"),
    re.compile(r"\.md$"),
    re.compile(r"^tests/"),
    re.compile(r"^[a-z_]+/tests/"),
    re.compile(r"^[a-z_]+/tests\.py$"),
)
# Всегда в режиме fix: смоук страниц, доступы, запрещённые файлы
FIX_ALWAYS = ("tests/test_smoke.py", "tests/test_site_access.py", "tests/test_pd_files.py")


def changed_files(base: str, head: str) -> list[str]:
    out = subprocess.run(
        ["git", "diff", "--name-only", base, head], cwd=ROOT, check=True, capture_output=True, text=True
    ).stdout
    return [line for line in out.splitlines() if line]


def requested_mode(message: str) -> str:
    subject = (message or "").splitlines()[0] if message else ""
    if "[fix]" in subject:
        return "fix"
    if "[quick]" in subject:
        return "quick"
    return "full"


def fix_targets(files: list[str]) -> list[str]:
    """Каталоги затронутых приложений Django и изменённые тесты из tests/."""
    targets: set[str] = set(FIX_ALWAYS)
    for name in files:
        if not name.endswith(".py") and not name.endswith(".html"):
            continue
        top = name.split("/", 1)[0]
        if top == "tests":
            if (ROOT / name).exists() and Path(name).name.startswith("test_"):
                targets.add(name)
            continue
        if "/" in name and (ROOT / top / "__init__.py").exists():
            targets.add(top)
    return sorted(t for t in targets if (ROOT / t).exists())


def plan(message: str, files: list[str]) -> dict[str, str]:
    if files and all(any(p.search(f) for p in NO_DEPLOY) for f in files):
        mode = "none"
    else:
        mode = requested_mode(message)
        if mode != "full" and any(p.search(f) for f in files for p in FULL_ONLY):
            mode = "full"
    frontend = any(f.startswith("frontend/") for f in files)
    actionlint = any(f.startswith(".github/") for f in files)
    targets = " ".join(fix_targets(files)) if mode == "fix" else ""
    return {
        "mode": mode,
        "frontend": "true" if frontend else "false",
        "actionlint": "true" if actionlint else "false",
        "targets": targets,
    }


def main() -> int:
    base = sys.argv[1] if len(sys.argv) > 1 else "HEAD^1"
    head = sys.argv[2] if len(sys.argv) > 2 else "HEAD"
    try:
        files = changed_files(base, head)
    except subprocess.CalledProcessError:
        files = []
        result = {"mode": "full", "frontend": "true", "actionlint": "true", "targets": ""}  # нет истории
    else:
        result = plan(os.environ.get("MESSAGE", ""), files)
    for key, value in result.items():
        print(f"{key}={value}")
    print(f"ci_plan: {result['mode']}, файлов {len(files)}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
