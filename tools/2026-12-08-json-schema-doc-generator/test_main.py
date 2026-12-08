"""
Tests for JSON Schema & Data Dictionary Documenter
"""

import json
import pytest
from pathlib import Path
from main import infer_type, parse_payload, generate_markdown, process_input


def test_infer_type():
    assert infer_type(None) == "null"
    assert infer_type(True) == "boolean"
    assert infer_type(123) == "integer"
    assert infer_type(45.67) == "number"
    assert infer_type("hello") == "string"
    assert infer_type([1, 2]) == "array[integer]"
    assert infer_type([]) == "array[any]"
    assert infer_type({"a": 1}) == "object"


def test_parse_payload():
    payload = {
        "id": 101,
        "user": {
            "name": "Alice",
            "active": True
        },
        "tags": ["admin", "user"]
    }
    fields = parse_payload(payload)
    paths = [f["path"] for f in fields]
    
    assert "id" in paths
    assert "user" in paths
    assert "user.name" in paths
    assert "user.active" in paths
    assert "tags" in paths


def test_generate_markdown():
    fields = [
        {"path": "id", "type": "integer", "sample": "101"}
    ]
    md = generate_markdown("Test API", fields)
    assert "# Test API" in md
    assert "| `id` | `integer` | 101 |" in md


def test_process_input_file(tmp_path: Path):
    sample_file = tmp_path / "sample.json"
    sample_file.write_text(json.dumps({"status": "success", "code": 200}))
    
    md = process_input(str(sample_file), "Custom Title")
    assert "# Custom Title" in md
    assert "status" in md
    assert "code" in md
