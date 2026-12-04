#!/usr/bin/env python3
"""Validate .env files against templates and safely diff environment configs."""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass, field
import json
from pathlib import Path
import re
import sys
from typing import Any
from urllib.parse import urlparse

KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
SECRET_NAME_RE = re.compile(r"(SECRET|PASSWORD|PASSWD|TOKEN|API_KEY|PRIVATE_KEY|CREDENTIAL|AUTH)", re.IGNORECASE)
BOOL_VALUES = {"true", "false", "1", "0", "yes", "no", "on", "off"}
VALID_TYPES = {"str", "int", "float", "bool", "port", "url", "email"}


@dataclass
class SchemaRule:
    optional: bool = False
    value_type: str | None = None
    enum_values: list[str] | None = None
    regex: str | None = None
    secret: bool = False


@dataclass
class EnvEntry:
    key: str
    value: str
    line: int
    quoted: str | None = None
    rule: SchemaRule = field(default_factory=SchemaRule)


@dataclass
class Issue:
    level: str  # "error" | "warning"
    code: str
    key: str | None
    line: int | None
    message: str


def _is_secret_key(key: str, rule: SchemaRule | None = None) -> bool:
    if rule and rule.secret:
        return True
    return bool(SECRET_NAME_RE.search(key))


def _mask_value(key: str, value: str, rule: SchemaRule | None = None, reveal: bool = False) -> str:
    if not reveal and _is_secret_key(key, rule):
        return "***"
    return value


def _parse_directive(line: str, rule: SchemaRule, line_no: int, issues: list[Issue]) -> None:
    body = line.lstrip()[1:].strip()
    if not body.startswith("@"):
        return
    directive = body[1:].strip()
    lower = directive.lower()
    if lower == "optional":
        rule.optional = True
    elif lower == "required":
        rule.optional = False
    elif lower == "secret":
        rule.secret = True
    elif lower.startswith("type:"):
        val = directive.split(":", 1)[1].strip().lower()
        if val not in VALID_TYPES:
            issues.append(Issue("warning", "invalid_directive", None, line_no, f"Unknown @type '{val}'"))
        else:
            rule.value_type = val
    elif lower.startswith("enum:"):
        raw_items = directive.split(":", 1)[1]
        items = [item.strip() for item in raw_items.split(",") if item.strip()]
        if not items:
            issues.append(Issue("warning", "invalid_directive", None, line_no, "Empty @enum directive"))
        else:
            rule.enum_values = items
    elif lower.startswith("regex:"):
        pattern = directive.split(":", 1)[1].strip()
        try:
            re.compile(pattern)
            rule.regex = pattern
        except re.error as exc:
            issues.append(Issue("warning", "invalid_directive", None, line_no, f"Invalid @regex '{pattern}': {exc}"))
    else:
        issues.append(Issue("warning", "unknown_directive", None, line_no, f"Unknown directive '@{directive}'"))


def _parse_value(raw: str, line_no: int) -> tuple[str, str | None, str | None]:
    """Return (parsed_value, quote_type, error_message)."""
    stripped = raw.lstrip()
    if not stripped:
        return "", None, None

    quote = stripped[0]
    if quote in ('"', "'"):
        chars: list[str] = []
        escaped = False
        idx = 1
        while idx < len(stripped):
            ch = stripped[idx]
            if quote == '"' and escaped:
                escape_map = {"n": "\n", "r": "\r", "t": "\t", '"': '"', "\\": "\\"}
                chars.append(escape_map.get(ch, ch))
                escaped = False
            elif quote == '"' and ch == "\\":
                escaped = True
            elif ch == quote:
                trailing = stripped[idx + 1 :].strip()
                if trailing and not trailing.startswith("#"):
                    return "", quote, f"Unexpected trailing characters after closing quote on line {line_no}"
                return "".join(chars), quote, None
            else:
                chars.append(ch)
            idx += 1
        return "", quote, f"Unclosed {quote} quote on line {line_no}"

    comment_match = re.search(r"\s+#", stripped)
    if comment_match:
        stripped = stripped[: comment_match.start()]
    return stripped.strip(), None, None


def parse_env_text(text: str) -> tuple[dict[str, EnvEntry], list[Issue]]:
    entries: dict[str, EnvEntry] = {}
    issues: list[Issue] = []
    pending_rule = SchemaRule()

    for line_no, raw_line in enumerate(text.splitlines(), start=1):
        stripped = raw_line.strip()
        if not stripped:
            pending_rule = SchemaRule()
            continue
        if stripped.startswith("#"):
            _parse_directive(stripped, pending_rule, line_no, issues)
            continue

        line_body = stripped
        if line_body.startswith("export "):
            line_body = line_body[len("export ") :].lstrip()

        if "=" not in line_body:
            issues.append(Issue("error", "syntax_error", None, line_no, f"Missing '=' on line {line_no}"))
            pending_rule = SchemaRule()
            continue

        raw_key, raw_val = line_body.split("=", 1)
        key = raw_key.strip()
        if raw_key != key or (raw_val.startswith(" ") and not raw_val.strip().startswith(('"', "'"))):
            if raw_key.endswith(" "):
                issues.append(
                    Issue("warning", "whitespace_around_equals", key or None, line_no, f"Whitespace before '=' for '{key}'")
                )

        if not KEY_RE.match(key):
            issues.append(Issue("error", "invalid_key", key or None, line_no, f"Invalid variable name '{key}'"))
            pending_rule = SchemaRule()
            continue

        value, quoted, err = _parse_value(raw_val, line_no)
        if err:
            issues.append(Issue("error", "syntax_error", key, line_no, err))
            pending_rule = SchemaRule()
            continue

        if key in entries:
            issues.append(
                Issue("warning", "duplicate_key", key, line_no, f"Duplicate key '{key}' overrides line {entries[key].line}")
            )

        entries[key] = EnvEntry(key=key, value=value, line=line_no, quoted=quoted, rule=pending_rule)
        pending_rule = SchemaRule()

    return entries, issues


def _validate_type(value: str, expected_type: str) -> str | None:
    if expected_type == "str":
        return None
    if expected_type == "int":
        try:
            int(value)
            return None
        except ValueError:
            return f"Expected integer, got '{value}'"
    if expected_type == "float":
        try:
            float(value)
            return None
        except ValueError:
            return f"Expected float, got '{value}'"
    if expected_type == "bool":
        if value.lower() not in BOOL_VALUES:
            return f"Expected boolean ({', '.join(sorted(BOOL_VALUES))}), got '{value}'"
        return None
    if expected_type == "port":
        try:
            port = int(value)
        except ValueError:
            return f"Expected port integer (1-65535), got '{value}'"
        if not (1 <= port <= 65535):
            return f"Port {port} out of range (1-65535)"
        return None
    if expected_type == "url":
        parsed = urlparse(value)
        if not parsed.scheme or not parsed.netloc:
            return f"Expected valid URL with scheme and host, got '{value}'"
        return None
    if expected_type == "email":
        if not EMAIL_RE.match(value):
            return f"Expected valid email address, got '{value}'"
        return None
    return None


def validate_env(
    schema_entries: dict[str, EnvEntry],
    target_entries: dict[str, EnvEntry],
    allow_extra: bool = True,
    strict: bool = False,
) -> list[Issue]:
    issues: list[Issue] = []

    for key, schema_entry in schema_entries.items():
        rule = schema_entry.rule
        target = target_entries.get(key)
        if target is None:
            if not rule.optional:
                issues.append(Issue("error", "missing_key", key, None, f"Missing required variable '{key}'"))
            continue

        if target.value == "":
            if not rule.optional:
                issues.append(Issue("error", "empty_value", key, target.line, f"Required variable '{key}' is empty"))
            continue

        if rule.value_type:
            err = _validate_type(target.value, rule.value_type)
            if err:
                masked_msg = err if not _is_secret_key(key, rule) else f"Invalid {rule.value_type} value for secret '{key}'"
                issues.append(Issue("error", "type_mismatch", key, target.line, masked_msg))

        if rule.enum_values is not None and target.value not in rule.enum_values:
            shown = "***" if _is_secret_key(key, rule) else target.value
            issues.append(
                Issue(
                    "error",
                    "enum_mismatch",
                    key,
                    target.line,
                    f"Value '{shown}' for '{key}' not in allowed values: {', '.join(rule.enum_values)}",
                )
            )

        if rule.regex is not None and not re.match(rule.regex, target.value):
            issues.append(
                Issue("error", "regex_mismatch", key, target.line, f"Value for '{key}' does not match /{rule.regex}/")
            )

    for key, target in target_entries.items():
        if key not in schema_entries:
            level = "error" if (not allow_extra or strict) else "warning"
            issues.append(Issue(level, "extra_key", key, target.line, f"Undocumented variable '{key}' not in template"))

    return issues


def diff_envs(
    left_entries: dict[str, EnvEntry],
    right_entries: dict[str, EnvEntry],
    show_values: bool = False,
) -> dict[str, Any]:
    left_keys = set(left_entries)
    right_keys = set(right_entries)

    only_left = sorted(left_keys - right_keys)
    only_right = sorted(right_keys - left_keys)
    changed: list[dict[str, str]] = []
    unchanged_count = 0

    for key in sorted(left_keys & right_keys):
        lv = left_entries[key]
        rv = right_entries[key]
        if lv.value != rv.value:
            changed.append(
                {
                    "key": key,
                    "left": _mask_value(key, lv.value, lv.rule, reveal=show_values),
                    "right": _mask_value(key, rv.value, rv.rule, reveal=show_values),
                }
            )
        else:
            unchanged_count += 1

    return {
        "only_left": [
            {"key": k, "value": _mask_value(k, left_entries[k].value, left_entries[k].rule, reveal=show_values)}
            for k in only_left
        ],
        "only_right": [
            {"key": k, "value": _mask_value(k, right_entries[k].value, right_entries[k].rule, reveal=show_values)}
            for k in only_right
        ],
        "changed": changed,
        "unchanged_count": unchanged_count,
    }


def _read_input(path_str: str) -> str:
    if path_str == "-":
        return sys.stdin.read()
    return Path(path_str).read_text(encoding="utf-8")


def _format_check_text(issues: list[Issue], target_path: str, schema_path: str) -> str:
    if not issues:
        return f"OK: {target_path} matches {schema_path} (0 issues)"
    lines = [f"Checked {target_path} against {schema_path}:"]
    for issue in issues:
        loc = f"line {issue.line}" if issue.line is not None else "missing"
        lines.append(f"  [{issue.level.upper()}] ({issue.code}, {loc}) {issue.message}")
    errors = sum(1 for i in issues if i.level == "error")
    warnings = sum(1 for i in issues if i.level == "warning")
    lines.append(f"Summary: {errors} error(s), {warnings} warning(s)")
    return "\n".join(lines)


def _format_diff_text(result: dict[str, Any], left_path: str, right_path: str) -> str:
    lines = [f"Diff {left_path} -> {right_path}:"]
    for item in result["only_left"]:
        lines.append(f"  - {item['key']}={item['value']} (only in {left_path})")
    for item in result["only_right"]:
        lines.append(f"  + {item['key']}={item['value']} (only in {right_path})")
    for item in result["changed"]:
        lines.append(f"  ~ {item['key']}: {item['left']!r} -> {item['right']!r}")
    if not result["only_left"] and not result["only_right"] and not result["changed"]:
        lines.append("  No differences found.")
    lines.append(f"Unchanged keys: {result['unchanged_count']}")
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="env-schema-diff",
        description="Validate .env files against annotated templates and diff environment files.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    check_p = subparsers.add_parser("check", help="Validate an .env file against a schema/template")
    check_p.add_argument("target", nargs="?", default=".env", help="Target .env file (or '-' for stdin)")
    check_p.add_argument("-s", "--schema", default=".env.example", help="Template/schema file (default: .env.example)")
    check_p.add_argument("--no-extra", action="store_true", help="Fail if target contains keys missing from schema")
    check_p.add_argument("--strict", action="store_true", help="Treat all warnings as errors")
    check_p.add_argument("--format", choices=["text", "json"], default="text", help="Output format")

    diff_p = subparsers.add_parser("diff", help="Compare two .env files")
    diff_p.add_argument("left", help="Left .env file (or '-')")
    diff_p.add_argument("right", help="Right .env file (or '-')")
    diff_p.add_argument("--show-values", action="store_true", help="Reveal secret-looking values in diff output")
    diff_p.add_argument("--fail-on-diff", action="store_true", help="Exit with code 1 if any differences exist")
    diff_p.add_argument("--format", choices=["text", "json"], default="text", help="Output format")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        if args.command == "check":
            schema_text = _read_input(args.schema)
            target_text = _read_input(args.target)
            schema_entries, schema_issues = parse_env_text(schema_text)
            target_entries, target_issues = parse_env_text(target_text)
            val_issues = validate_env(
                schema_entries,
                target_entries,
                allow_extra=not args.no_extra,
                strict=args.strict,
            )
            all_issues = schema_issues + target_issues + val_issues
            if args.strict:
                for issue in all_issues:
                    issue.level = "error"
            has_errors = any(i.level == "error" for i in all_issues)

            if args.format == "json":
                payload = {
                    "ok": not has_errors,
                    "target": args.target,
                    "schema": args.schema,
                    "issues": [asdict(i) for i in all_issues],
                }
                print(json.dumps(payload, indent=2))
            else:
                print(_format_check_text(all_issues, args.target, args.schema))
            return 1 if has_errors else 0

        if args.command == "diff":
            left_text = _read_input(args.left)
            right_text = _read_input(args.right)
            left_entries, left_issues = parse_env_text(left_text)
            right_entries, right_issues = parse_env_text(right_text)
            result = diff_envs(left_entries, right_entries, show_values=args.show_values)
            result["parse_issues"] = {
                "left": [asdict(i) for i in left_issues],
                "right": [asdict(i) for i in right_issues],
            }
            has_diff = bool(result["only_left"] or result["only_right"] or result["changed"])
            if args.format == "json":
                print(json.dumps(result, indent=2))
            else:
                print(_format_diff_text(result, args.left, args.right))
            if args.fail_on_diff and has_diff:
                return 1
            return 0
    except OSError as exc:
        print(f"Error reading file: {exc}", file=sys.stderr)
        return 2

    return 2


if __name__ == "__main__":
    sys.exit(main())
