import json
from pathlib import Path

import pytest

from main import diff_envs, main, parse_env_text, validate_env


def test_parse_env_handles_quotes_exports_and_comments():
    content = (
        "# Comment line\n"
        "export APP_NAME=\"my # app\"\n"
        "SINGLE='literal\\nvalue'\n"
        "PLAIN=hello # trailing comment\n"
        "EMPTY=\n"
    )
    entries, issues = parse_env_text(content)
    assert not issues
    assert entries["APP_NAME"].value == "my # app"
    assert entries["SINGLE"].value == "literal\\nvalue"
    assert entries["PLAIN"].value == "hello"
    assert entries["EMPTY"].value == ""


def test_parse_env_reports_syntax_errors():
    content = "GOOD=1\nBAD_LINE_NO_EQUALS\n123BAD=2\nUNCLOSED=\"abc\n"
    entries, issues = parse_env_text(content)
    assert "GOOD" in entries
    codes = {i.code for i in issues}
    assert "syntax_error" in codes
    assert "invalid_key" in codes


def test_schema_directives_and_validation():
    schema_text = (
        "# @type: port\n"
        "PORT=8080\n"
        "# @type: url\n"
        "API_URL=https://example.com\n"
        "# @enum: dev, staging, prod\n"
        "APP_ENV=dev\n"
        "# @optional\n"
        "# @type: email\n"
        "ADMIN_EMAIL=\n"
        "# @regex: ^v\\d+\\.\\d+$\n"
        "API_VERSION=v1.0\n"
    )
    target_text = (
        "PORT=99999\n"
        "API_URL=not-a-url\n"
        "APP_ENV=local\n"
        "ADMIN_EMAIL=\n"
        "API_VERSION=bad\n"
        "EXTRA_VAR=1\n"
    )
    schema_entries, s_issues = parse_env_text(schema_text)
    target_entries, t_issues = parse_env_text(target_text)
    assert not s_issues
    assert not t_issues

    issues = validate_env(schema_entries, target_entries, allow_extra=True)
    by_key = {i.key: i for i in issues}
    assert by_key["PORT"].code == "type_mismatch"
    assert by_key["API_URL"].code == "type_mismatch"
    assert by_key["APP_ENV"].code == "enum_mismatch"
    assert by_key["API_VERSION"].code == "regex_mismatch"
    assert "ADMIN_EMAIL" not in by_key
    assert by_key["EXTRA_VAR"].level == "warning"


def test_missing_and_empty_required_keys():
    schema, _ = parse_env_text("DB_HOST=localhost\nDB_NAME=app\n")
    target, _ = parse_env_text("DB_HOST=\n")
    issues = validate_env(schema, target)
    codes = {(i.key, i.code) for i in issues}
    assert ("DB_HOST", "empty_value") in codes
    assert ("DB_NAME", "missing_key") in codes


def test_diff_masks_secrets_by_default():
    left, _ = parse_env_text("API_SECRET=oldsecret\nAPP_PORT=3000\nLEFT_ONLY=1\n")
    right, _ = parse_env_text("API_SECRET=newsecret\nAPP_PORT=4000\nRIGHT_ONLY=2\n")

    masked = diff_envs(left, right, show_values=False)
    assert masked["only_left"] == [{"key": "LEFT_ONLY", "value": "1"}]
    assert masked["only_right"] == [{"key": "RIGHT_ONLY", "value": "2"}]
    changed = {c["key"]: c for c in masked["changed"]}
    assert changed["API_SECRET"] == {"key": "API_SECRET", "left": "***", "right": "***"}
    assert changed["APP_PORT"] == {"key": "APP_PORT", "left": "3000", "right": "4000"}

    revealed = diff_envs(left, right, show_values=True)
    changed_rev = {c["key"]: c for c in revealed["changed"]}
    assert changed_rev["API_SECRET"]["left"] == "oldsecret"


def test_cli_check_and_diff_json(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    schema = tmp_path / ".env.example"
    env = tmp_path / ".env"
    prod = tmp_path / ".env.prod"

    schema.write_text("# @type: bool\nDEBUG=false\n# @type: int\nWORKERS=4\n", encoding="utf-8")
    env.write_text("DEBUG=true\nWORKERS=4\n", encoding="utf-8")
    prod.write_text("DEBUG=false\nWORKERS=8\n", encoding="utf-8")

    rc = main(["check", str(env), "-s", str(schema), "--format", "json"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is True

    rc_diff = main(["diff", str(env), str(prod), "--fail-on-diff", "--format", "json"])
    assert rc_diff == 1
    diff_out = json.loads(capsys.readouterr().out)
    assert len(diff_out["changed"]) == 2


def test_cli_missing_file_returns_2(tmp_path: Path):
    rc = main(["check", str(tmp_path / "missing.env"), "-s", str(tmp_path / "missing.example")])
    assert rc == 2
