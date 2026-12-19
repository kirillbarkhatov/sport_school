"""D26: скрипт деплоя подаётся в `bash -s` через stdin — команда, читающая stdin, не должна обрывать его."""

import subprocess
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "deploy_dev.sh"


def _body() -> list[str]:
    return [line for line in SCRIPT.read_text().splitlines() if line.strip() and not line.startswith("#")]


def test_script_body_is_one_compound_command():
    lines = _body()
    assert lines[0] == "{" and lines[-1] == "}", "тело скрипта — в фигурных скобках: bash читает его целиком"
    assert lines[-2] == "exit 0"


def test_compose_run_does_not_read_stdin():
    for line in SCRIPT.read_text().splitlines():
        if "docker compose run" in line:
            assert line.rstrip().endswith("</dev/null"), line


def test_static_is_compared_with_last_deployed_commit():
    text = SCRIPT.read_text()
    assert 'git diff --name-only "$deployed" "$target"' in text
    assert "git diff --name-only HEAD" not in text


def test_braced_script_survives_stdin_reader(tmp_path):
    script = tmp_path / "s.sh"
    script.write_text("{\necho one\ncat >/dev/null\necho two\nexit 0\n}\n")
    with script.open() as stdin:
        out = subprocess.run(["bash", "-s"], stdin=stdin, capture_output=True, text=True, check=True).stdout
    assert out.split() == ["one", "two"]
