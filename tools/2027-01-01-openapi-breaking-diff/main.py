#!/usr/bin/env python3
"""Zero-dependency OpenAPI 3.x JSON breaking-change detector."""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys
from pathlib import Path
from typing import Any

HTTP_METHODS = ("get", "post", "put", "patch", "delete", "options", "head", "trace")


@dataclasses.dataclass(frozen=True)
class Change:
    severity: str  # "breaking" | "warning" | "non-breaking"
    category: str
    location: str
    message: str

    def to_dict(self) -> dict[str, str]:
        return {
            "severity": self.severity,
            "category": self.category,
            "location": self.location,
            "message": self.message,
        }


def load_json(path: str | Path) -> dict[str, Any]:
    p = Path(path)
    with p.open("r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError(f"Expected JSON object in {path}")
    return data


def resolve_pointer(root: dict[str, Any], ref: str) -> Any:
    if not ref.startswith("#/"):
        return None
    parts = ref[2:].split("/")
    current: Any = root
    for raw_part in parts:
        part = raw_part.replace("~1", "/").replace("~0", "~")
        if isinstance(current, dict) and part in current:
            current = current[part]
        else:
            return None
    return current


def resolve_obj(root: dict[str, Any], obj: Any, seen: frozenset[str] | None = None) -> Any:
    if seen is None:
        seen = frozenset()
    if not isinstance(obj, dict):
        return obj
    ref = obj.get("$ref")
    if isinstance(ref, str):
        if ref in seen:
            return {"$cyclic_ref": ref}
        target = resolve_pointer(root, ref)
        if target is None:
            return obj
        merged = dict(resolve_obj(root, target, seen | {ref})) if isinstance(target, dict) else target
        if isinstance(merged, dict):
            for k, v in obj.items():
                if k != "$ref" and k not in merged:
                    merged[k] = v
        return merged
    return obj


def _normalize_type(schema: dict[str, Any]) -> str:
    if "$cyclic_ref" in schema:
        return f"ref({schema['$cyclic_ref']})"
    t = schema.get("type")
    if isinstance(t, list):
        return "|".join(sorted(str(x) for x in t))
    if isinstance(t, str):
        if t == "array" and "items" in schema:
            return "array" + (f"<{schema['items'].get('type', 'any')}>" if isinstance(schema["items"], dict) else "")
        return t
    if "properties" in schema:
        return "object"
    if "allOf" in schema:
        return "allOf"
    if "oneOf" in schema:
        return "oneOf"
    if "anyOf" in schema:
        return "anyOf"
    return "any"


def _merge_all_of(root: dict[str, Any], schema: dict[str, Any], seen: frozenset[str] | None = None) -> dict[str, Any]:
    if seen is None:
        seen = frozenset()
    resolved = resolve_obj(root, schema, seen)
    if not isinstance(resolved, dict):
        return {}
    if "allOf" not in resolved or not isinstance(resolved["allOf"], list):
        return resolved
    merged: dict[str, Any] = {k: v for k, v in resolved.items() if k != "allOf"}
    props: dict[str, Any] = dict(merged.get("properties", {}))
    req: list[str] = list(merged.get("required", []))
    for sub in resolved["allOf"]:
        sub_res = _merge_all_of(root, sub, seen)
        if "properties" in sub_res and isinstance(sub_res["properties"], dict):
            props.update(sub_res["properties"])
        if "required" in sub_res and isinstance(sub_res["required"], list):
            for r in sub_res["required"]:
                if r not in req:
                    req.append(r)
        if "type" not in merged and "type" in sub_res:
            merged["type"] = sub_res["type"]
    if props:
        merged["properties"] = props
    if req:
        merged["required"] = req
    return merged


def _compare_schemas(
    old_root: dict[str, Any],
    new_root: dict[str, Any],
    old_schema_raw: Any,
    new_schema_raw: Any,
    location: str,
    direction: str,  # "request" | "response"
    seen_pairs: frozenset[tuple[str, str]] | None = None,
) -> list[Change]:
    changes: list[Change] = []
    if seen_pairs is None:
        seen_pairs = frozenset()

    old_ref = old_schema_raw.get("$ref") if isinstance(old_schema_raw, dict) else None
    new_ref = new_schema_raw.get("$ref") if isinstance(new_schema_raw, dict) else None
    if old_ref and new_ref:
        pair = (old_ref, new_ref)
        if pair in seen_pairs:
            return changes
        seen_pairs = seen_pairs | {pair}

    old_s = _merge_all_of(old_root, old_schema_raw)
    new_s = _merge_all_of(new_root, new_schema_raw)
    if not old_s or not new_s:
        return changes

    old_type = _normalize_type(old_s)
    new_type = _normalize_type(new_s)
    if old_type != new_type:
        changes.append(
            Change(
                severity="breaking",
                category="schema-type-changed",
                location=location,
                message=f"{direction.capitalize()} type changed from '{old_type}' to '{new_type}'.",
            )
        )
        return changes

    if old_s.get("nullable", False) != new_s.get("nullable", False):
        if direction == "response" and new_s.get("nullable", False):
            changes.append(
                Change(
                    severity="breaking",
                    category="response-became-nullable",
                    location=location,
                    message="Response field became nullable.",
                )
            )
        elif direction == "request" and not new_s.get("nullable", False):
            changes.append(
                Change(
                    severity="breaking",
                    category="request-no-longer-nullable",
                    location=location,
                    message="Request field is no longer nullable.",
                )
            )

    old_enum = old_s.get("enum")
    new_enum = new_s.get("enum")
    if isinstance(old_enum, list) and isinstance(new_enum, list):
        removed_vals = [v for v in old_enum if v not in new_enum]
        added_vals = [v for v in new_enum if v not in old_enum]
        if direction == "request" and removed_vals:
            changes.append(
                Change(
                    severity="breaking",
                    category="request-enum-narrowed",
                    location=location,
                    message=f"Request enum values removed: {removed_vals}.",
                )
            )
        if direction == "response" and added_vals:
            changes.append(
                Change(
                    severity="warning",
                    category="response-enum-expanded",
                    location=location,
                    message=f"Response enum values added (strict clients may reject): {added_vals}.",
                )
            )

    if old_type.startswith("array") and "items" in old_s and "items" in new_s:
        changes.extend(
            _compare_schemas(
                old_root,
                new_root,
                old_s["items"],
                new_s["items"],
                f"{location}[]",
                direction,
                seen_pairs,
            )
        )

    old_props = old_s.get("properties", {})
    new_props = new_s.get("properties", {})
    if isinstance(old_props, dict) and isinstance(new_props, dict) and (old_props or new_props):
        old_req = set(old_s.get("required", []) if isinstance(old_s.get("required"), list) else [])
        new_req = set(new_s.get("required", []) if isinstance(new_s.get("required"), list) else [])

        for prop_name, old_prop_schema in old_props.items():
            prop_loc = f"{location}.{prop_name}"
            if prop_name not in new_props:
                if direction == "response":
                    changes.append(
                        Change(
                            severity="breaking",
                            category="response-property-removed",
                            location=prop_loc,
                            message=f"Response property '{prop_name}' was removed.",
                        )
                    )
                else:
                    changes.append(
                        Change(
                            severity="warning",
                            category="request-property-removed",
                            location=prop_loc,
                            message=f"Request property '{prop_name}' was removed.",
                        )
                    )
                continue

            if direction == "request" and prop_name not in old_req and prop_name in new_req:
                changes.append(
                    Change(
                        severity="breaking",
                        category="request-property-became-required",
                        location=prop_loc,
                        message=f"Optional request property '{prop_name}' became required.",
                    )
                )
            if direction == "response" and prop_name in old_req and prop_name not in new_req:
                changes.append(
                    Change(
                        severity="breaking",
                        category="response-property-became-optional",
                        location=prop_loc,
                        message=f"Required response property '{prop_name}' became optional.",
                    )
                )

            changes.extend(
                _compare_schemas(
                    old_root,
                    new_root,
                    old_prop_schema,
                    new_props[prop_name],
                    prop_loc,
                    direction,
                    seen_pairs,
                )
            )

        for prop_name in new_props:
            if prop_name not in old_props:
                prop_loc = f"{location}.{prop_name}"
                if direction == "request" and prop_name in new_req:
                    changes.append(
                        Change(
                            severity="breaking",
                            category="request-required-property-added",
                            location=prop_loc,
                            message=f"New required request property '{prop_name}' was added.",
                        )
                    )
                else:
                    changes.append(
                        Change(
                            severity="non-breaking",
                            category=f"{direction}-property-added",
                            location=prop_loc,
                            message=f"New optional {direction} property '{prop_name}' was added.",
                        )
                    )

    return changes


def _collect_params(
    root: dict[str, Any], path_item: dict[str, Any], operation: dict[str, Any]
) -> dict[tuple[str, str], dict[str, Any]]:
    params: dict[tuple[str, str], dict[str, Any]] = {}
    for source in (path_item.get("parameters", []), operation.get("parameters", [])):
        if not isinstance(source, list):
            continue
        for raw_p in source:
            p = resolve_obj(root, raw_p)
            if isinstance(p, dict) and "name" in p and "in" in p:
                params[(str(p["in"]), str(p["name"]))] = p
    return params


def _extract_json_schema(root: dict[str, Any], content_container: dict[str, Any]) -> dict[str, Any] | None:
    content = content_container.get("content")
    if not isinstance(content, dict):
        return None
    for media_type in ("application/json", "application/problem+json"):
        if media_type in content and isinstance(content[media_type], dict):
            schema = content[media_type].get("schema")
            if isinstance(schema, dict):
                return schema
    for media_type, media_obj in content.items():
        if "json" in media_type and isinstance(media_obj, dict) and isinstance(media_obj.get("schema"), dict):
            return media_obj["schema"]
    return None


def compare_specs(old_spec: dict[str, Any], new_spec: dict[str, Any]) -> list[Change]:
    changes: list[Change] = []
    old_paths = old_spec.get("paths", {}) if isinstance(old_spec.get("paths"), dict) else {}
    new_paths = new_spec.get("paths", {}) if isinstance(new_spec.get("paths"), dict) else {}

    for path, old_path_raw in old_paths.items():
        old_path_item = resolve_obj(old_spec, old_path_raw)
        if not isinstance(old_path_item, dict):
            continue
        if path not in new_paths:
            changes.append(
                Change(
                    severity="breaking",
                    category="path-removed",
                    location=path,
                    message=f"Endpoint path '{path}' was removed.",
                )
            )
            continue

        new_path_item = resolve_obj(new_spec, new_paths[path])
        if not isinstance(new_path_item, dict):
            continue

        for method in HTTP_METHODS:
            if method not in old_path_item:
                continue
            op_loc = f"{method.upper()} {path}"
            if method not in new_path_item:
                changes.append(
                    Change(
                        severity="breaking",
                        category="operation-removed",
                        location=op_loc,
                        message=f"HTTP method '{method.upper()}' on '{path}' was removed.",
                    )
                )
                continue

            old_op = resolve_obj(old_spec, old_path_item[method])
            new_op = resolve_obj(new_spec, new_path_item[method])
            if not isinstance(old_op, dict) or not isinstance(new_op, dict):
                continue

            if not old_op.get("deprecated", False) and new_op.get("deprecated", False):
                changes.append(
                    Change(
                        severity="warning",
                        category="operation-deprecated",
                        location=op_loc,
                        message=f"Operation '{op_loc}' was marked deprecated.",
                    )
                )

            # Compare parameters
            old_params = _collect_params(old_spec, old_path_item, old_op)
            new_params = _collect_params(new_spec, new_path_item, new_op)

            for key, old_p in old_params.items():
                p_in, p_name = key
                p_loc = f"{op_loc} [param:{p_in}.{p_name}]"
                if key not in new_params:
                    changes.append(
                        Change(
                            severity="breaking",
                            category="parameter-removed",
                            location=p_loc,
                            message=f"{p_in} parameter '{p_name}' was removed.",
                        )
                    )
                    continue
                new_p = new_params[key]
                old_req = bool(old_p.get("required", p_in == "path"))
                new_req = bool(new_p.get("required", p_in == "path"))
                if not old_req and new_req:
                    changes.append(
                        Change(
                            severity="breaking",
                            category="parameter-became-required",
                            location=p_loc,
                            message=f"Optional {p_in} parameter '{p_name}' became required.",
                        )
                    )
                if isinstance(old_p.get("schema"), dict) and isinstance(new_p.get("schema"), dict):
                    changes.extend(
                        _compare_schemas(
                            old_spec,
                            new_spec,
                            old_p["schema"],
                            new_p["schema"],
                            p_loc,
                            "request",
                        )
                    )

            for key, new_p in new_params.items():
                if key not in old_params:
                    p_in, p_name = key
                    p_loc = f"{op_loc} [param:{p_in}.{p_name}]"
                    if bool(new_p.get("required", p_in == "path")):
                        changes.append(
                            Change(
                                severity="breaking",
                                category="required-parameter-added",
                                location=p_loc,
                                message=f"New required {p_in} parameter '{p_name}' was added.",
                            )
                        )
                    else:
                        changes.append(
                            Change(
                                severity="non-breaking",
                                category="optional-parameter-added",
                                location=p_loc,
                                message=f"New optional {p_in} parameter '{p_name}' was added.",
                            )
                        )

            # Compare requestBody
            old_rb = resolve_obj(old_spec, old_op.get("requestBody"))
            new_rb = resolve_obj(new_spec, new_op.get("requestBody"))
            if isinstance(new_rb, dict):
                old_rb_req = bool(old_rb.get("required", False)) if isinstance(old_rb, dict) else False
                new_rb_req = bool(new_rb.get("required", False))
                if not isinstance(old_rb, dict) and new_rb_req:
                    changes.append(
                        Change(
                            severity="breaking",
                            category="required-request-body-added",
                            location=f"{op_loc} [requestBody]",
                            message="New required requestBody was added.",
                        )
                    )
                elif isinstance(old_rb, dict) and not old_rb_req and new_rb_req:
                    changes.append(
                        Change(
                            severity="breaking",
                            category="request-body-became-required",
                            location=f"{op_loc} [requestBody]",
                            message="Optional requestBody became required.",
                        )
                    )
                if isinstance(old_rb, dict):
                    old_rb_schema = _extract_json_schema(old_spec, old_rb)
                    new_rb_schema = _extract_json_schema(new_spec, new_rb)
                    if old_rb_schema and new_rb_schema:
                        changes.extend(
                            _compare_schemas(
                                old_spec,
                                new_spec,
                                old_rb_schema,
                                new_rb_schema,
                                f"{op_loc} [requestBody]",
                                "request",
                            )
                        )

            # Compare responses (focus on 2xx success contracts)
            old_resps = old_op.get("responses", {}) if isinstance(old_op.get("responses"), dict) else {}
            new_resps = new_op.get("responses", {}) if isinstance(new_op.get("responses"), dict) else {}
            for status, old_resp_raw in old_resps.items():
                status_str = str(status)
                if not status_str.startswith("2"):
                    continue
                resp_loc = f"{op_loc} [response:{status_str}]"
                if status_str not in new_resps:
                    changes.append(
                        Change(
                            severity="breaking",
                            category="success-response-removed",
                            location=resp_loc,
                            message=f"Success response '{status_str}' was removed.",
                        )
                    )
                    continue
                old_resp = resolve_obj(old_spec, old_resp_raw)
                new_resp = resolve_obj(new_spec, new_resps[status_str])
                if isinstance(old_resp, dict) and isinstance(new_resp, dict):
                    old_resp_schema = _extract_json_schema(old_spec, old_resp)
                    new_resp_schema = _extract_json_schema(new_spec, new_resp)
                    if old_resp_schema and new_resp_schema:
                        changes.extend(
                            _compare_schemas(
                                old_spec,
                                new_spec,
                                old_resp_schema,
                                new_resp_schema,
                                resp_loc,
                                "response",
                            )
                        )

        # Detect newly added methods on existing paths
        for method in HTTP_METHODS:
            if method in new_path_item and method not in old_path_item:
                changes.append(
                    Change(
                        severity="non-breaking",
                        category="operation-added",
                        location=f"{method.upper()} {path}",
                        message=f"New operation '{method.upper()} {path}' was added.",
                    )
                )

    # Detect newly added paths
    for path, new_path_raw in new_paths.items():
        if path not in old_paths:
            new_path_item = resolve_obj(new_spec, new_path_raw)
            if isinstance(new_path_item, dict):
                for method in HTTP_METHODS:
                    if method in new_path_item:
                        changes.append(
                            Change(
                                severity="non-breaking",
                                category="path-added",
                                location=f"{method.upper()} {path}",
                                message=f"New endpoint '{method.upper()} {path}' was added.",
                            )
                        )

    return changes


def format_report(changes: list[Change], fmt: str, include_non_breaking: bool) -> str:
    visible = [
        c for c in changes if include_non_breaking or c.severity != "non-breaking"
    ]
    breaking_count = sum(1 for c in changes if c.severity == "breaking")
    warning_count = sum(1 for c in changes if c.severity == "warning")
    non_breaking_count = sum(1 for c in changes if c.severity == "non-breaking")

    if fmt == "json":
        payload = {
            "summary": {
                "breaking": breaking_count,
                "warnings": warning_count,
                "non_breaking": non_breaking_count,
                "has_breaking_changes": breaking_count > 0,
            },
            "changes": [c.to_dict() for c in visible],
        }
        return json.dumps(payload, indent=2)

    if fmt == "markdown":
        lines = [
            "# OpenAPI Breaking Change Report",
            "",
            f"- **Breaking:** {breaking_count}",
            f"- **Warnings:** {warning_count}",
            f"- **Non-breaking:** {non_breaking_count}",
            "",
        ]
        if not visible:
            lines.append("No breaking changes or warnings detected.")
            return "\n".join(lines)
        lines.append("| Severity | Category | Location | Details |")
        lines.append("| --- | --- | --- | --- |")
        for c in visible:
            lines.append(f"| {c.severity.upper()} | `{c.category}` | `{c.location}` | {c.message} |")
        return "\n".join(lines)

    # Default text format
    lines = [
        f"Summary: {breaking_count} breaking, {warning_count} warning(s), {non_breaking_count} non-breaking",
    ]
    if not visible:
        lines.append("OK: No breaking changes or warnings detected.")
        return "\n".join(lines)
    lines.append("-" * 72)
    for c in visible:
        lines.append(f"[{c.severity.upper()}] {c.location} ({c.category}): {c.message}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="openapi-breaking-diff",
        description="Detect breaking API contract changes between two OpenAPI 3.x JSON files.",
    )
    parser.add_argument("old_spec", help="Path to baseline OpenAPI JSON file")
    parser.add_argument("new_spec", help="Path to candidate OpenAPI JSON file")
    parser.add_argument(
        "--format",
        choices=("text", "markdown", "json"),
        default="text",
        help="Output report format (default: text)",
    )
    parser.add_argument(
        "--include-non-breaking",
        action="store_true",
        help="Include non-breaking additions in the output",
    )
    parser.add_argument(
        "--no-fail",
        action="store_true",
        help="Exit with code 0 even when breaking changes are detected",
    )
    parser.add_argument(
        "--output",
        help="Write report to a file instead of stdout",
    )

    args = parser.parse_args(argv)

    try:
        old_spec = load_json(args.old_spec)
        new_spec = load_json(args.new_spec)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"Error loading OpenAPI spec: {exc}", file=sys.stderr)
        return 2

    changes = compare_specs(old_spec, new_spec)
    report = format_report(changes, args.format, args.include_non_breaking)

    if args.output:
        Path(args.output).write_text(report + "\n", encoding="utf-8")
    else:
        print(report)

    has_breaking = any(c.severity == "breaking" for c in changes)
    if has_breaking and not args.no_fail:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
