import json
from pathlib import Path

import pytest

from main import compare_specs, format_report, main


def _base_spec() -> dict:
    return {
        "openapi": "3.0.3",
        "info": {"title": "Orders API", "version": "1.0.0"},
        "paths": {
            "/orders": {
                "get": {
                    "parameters": [
                        {
                            "name": "status",
                            "in": "query",
                            "required": False,
                            "schema": {"type": "string", "enum": ["open", "closed"]},
                        }
                    ],
                    "responses": {
                        "200": {
                            "description": "OK",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "array",
                                        "items": {"$ref": "#/components/schemas/Order"},
                                    }
                                }
                            },
                        }
                    },
                },
                "post": {
                    "requestBody": {
                        "required": True,
                        "content": {
                            "application/json": {
                                "schema": {"$ref": "#/components/schemas/CreateOrder"}
                            }
                        },
                    },
                    "responses": {"201": {"description": "Created"}},
                },
            }
        },
        "components": {
            "schemas": {
                "Order": {
                    "type": "object",
                    "required": ["id", "total"],
                    "properties": {
                        "id": {"type": "string"},
                        "total": {"type": "number"},
                        "note": {"type": "string"},
                    },
                },
                "CreateOrder": {
                    "type": "object",
                    "required": ["item_id"],
                    "properties": {
                        "item_id": {"type": "string"},
                        "coupon": {"type": "string", "enum": ["SAVE10", "VIP"]},
                    },
                },
            }
        },
    }


def test_identical_specs_no_breaking_changes():
    spec = _base_spec()
    changes = compare_specs(spec, spec)
    assert changes == []


def test_removed_path_and_method_are_breaking():
    old = _base_spec()
    new = _base_spec()
    del new["paths"]["/orders"]["post"]
    new["paths"]["/legacy"] = {"get": {"responses": {"200": {"description": "OK"}}}}

    changes = compare_specs(old, new)
    cats = {c.category for c in changes if c.severity == "breaking"}
    assert "operation-removed" in cats
    assert "path-added" in {c.category for c in changes if c.severity == "non-breaking"}


def test_removed_entire_path_is_breaking():
    old = _base_spec()
    new = _base_spec()
    del new["paths"]["/orders"]

    changes = compare_specs(old, new)
    assert len(changes) == 1
    assert changes[0].severity == "breaking"
    assert changes[0].category == "path-removed"


def test_parameter_and_request_body_breaking_changes():
    old = _base_spec()
    new = _base_spec()
    # Make query param required
    new["paths"]["/orders"]["get"]["parameters"][0]["required"] = True
    # Add new required header param
    new["paths"]["/orders"]["get"]["parameters"].append(
        {"name": "X-Tenant", "in": "header", "required": True, "schema": {"type": "string"}}
    )
    # Add required field and narrow enum on CreateOrder
    create_schema = new["components"]["schemas"]["CreateOrder"]
    create_schema["properties"]["currency"] = {"type": "string"}
    create_schema["required"].append("currency")
    create_schema["properties"]["coupon"]["enum"] = ["SAVE10"]

    changes = compare_specs(old, new)
    cats = {c.category for c in changes if c.severity == "breaking"}
    assert "parameter-became-required" in cats
    assert "required-parameter-added" in cats
    assert "request-required-property-added" in cats
    assert "request-enum-narrowed" in cats


def test_response_property_removed_and_type_changed():
    old = _base_spec()
    new = _base_spec()
    order_schema = new["components"]["schemas"]["Order"]
    del order_schema["properties"]["note"]
    order_schema["properties"]["total"]["type"] = "string"

    changes = compare_specs(old, new)
    cats = {c.category for c in changes if c.severity == "breaking"}
    assert "response-property-removed" in cats
    assert "schema-type-changed" in cats


def test_cyclic_ref_does_not_infinite_loop():
    old = {
        "openapi": "3.0.3",
        "paths": {
            "/nodes": {
                "get": {
                    "responses": {
                        "200": {
                            "description": "OK",
                            "content": {
                                "application/json": {"schema": {"$ref": "#/components/schemas/Node"}}
                            },
                        }
                    }
                }
            }
        },
        "components": {
            "schemas": {
                "Node": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string"},
                        "parent": {"$ref": "#/components/schemas/Node"},
                    },
                }
            }
        },
    }
    new = json.loads(json.dumps(old))
    del new["components"]["schemas"]["Node"]["properties"]["id"]

    changes = compare_specs(old, new)
    assert any(c.category == "response-property-removed" for c in changes)


def test_cli_exit_codes_and_formats(tmp_path: Path, capsys):
    old_file = tmp_path / "old.json"
    new_file = tmp_path / "new.json"
    out_file = tmp_path / "report.md"

    old = _base_spec()
    new = _base_spec()
    # Non-breaking addition first
    new["components"]["schemas"]["Order"]["properties"]["created_at"] = {"type": "string"}
    old_file.write_text(json.dumps(old), encoding="utf-8")
    new_file.write_text(json.dumps(new), encoding="utf-8")

    exit_code = main([str(old_file), str(new_file), "--format", "json", "--include-non-breaking"])
    assert exit_code == 0
    captured = capsys.readouterr()
    parsed = json.loads(captured.out)
    assert parsed["summary"]["has_breaking_changes"] is False
    assert parsed["summary"]["non_breaking"] == 1

    # Introduce breaking change
    del new["components"]["schemas"]["Order"]["properties"]["total"]
    new_file.write_text(json.dumps(new), encoding="utf-8")

    exit_code_fail = main([str(old_file), str(new_file), "--format", "markdown", "--output", str(out_file)])
    assert exit_code_fail == 1
    md = out_file.read_text(encoding="utf-8")
    assert "BREAKING" in md
    assert "response-property-removed" in md

    # --no-fail overrides exit code
    assert main([str(old_file), str(new_file), "--no-fail"]) == 0


def test_format_report_empty():
    out = format_report([], "text", include_non_breaking=False)
    assert "OK: No breaking changes" in out
