"""
JSON Schema & Data Dictionary Documenter
Generates comprehensive Markdown documentation from sample JSON payloads or JSON Schema files.
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List


def infer_type(val: Any) -> str:
    if val is None:
        return "null"
    if isinstance(val, bool):
        return "boolean"
    if isinstance(val, int):
        return "integer"
    if isinstance(val, float):
        return "number"
    if isinstance(val, str):
        return "string"
    if isinstance(val, list):
        if not val:
            return "array[any]"
        return f"array[{infer_type(val[0])}]"
    if isinstance(val, dict):
        return "object"
    return "string"


def parse_payload(data: Any, prefix: str = "") -> List[Dict[str, str]]:
    fields = []
    if isinstance(data, dict):
        for key, val in sorted(data.items()):
            field_path = f"{prefix}.{key}" if prefix else key
            t = infer_type(val)
            fields.append({
                "path": field_path,
                "type": t,
                "sample": str(val)[:50] if not isinstance(val, (dict, list)) else "[complex]"
            })
            if isinstance(val, dict):
                fields.extend(parse_payload(val, field_path))
            elif isinstance(val, list) and val and isinstance(val[0], dict):
                fields.extend(parse_payload(val[0], f"{field_path}[]"))
    return fields


def generate_markdown(title: str, fields: List[Dict[str, str]]) -> str:
    lines = [
        f"# {title}",
        "",
        "Auto-generated data dictionary and integration spec.",
        "",
        "| Field Path | Type | Sample Value / Notes |",
        "| :--- | :--- | :--- |"
    ]
    for f in fields:
        sample = f["sample"].replace("|", "\\|")
        lines.append(f"| `{f['path']}` | `{f['type']}` | {sample} |")
    
    lines.append("")
    return "\n".join(lines)


def process_input(file_path: str, title: str) -> str:
    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"File not found: {file_path}")
    
    try:
        content = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise ValueError(f"Invalid JSON file: {e}")

    # Check if it's a JSON Schema or raw sample payload
    if isinstance(content, dict) and "properties" in content and not title:
        # Basic JSON schema handling
        title = content.get("title", "API Schema Specification")
        properties = content["properties"]
        # convert properties to a mock sample or direct extract
        fields = []
        for k, v in sorted(properties.items()):
            t = v.get("type", "string")
            desc = v.get("description", "")
            fields.append({"path": k, "type": t, "sample": desc})
        return generate_markdown(title, fields)
    else:
        doc_title = title or f"Data Dictionary: {path.name}"
        fields = parse_payload(content)
        return generate_markdown(doc_title, fields)


def main():
    parser = argparse.ArgumentParser(description="Generate Markdown data dictionaries from JSON.")
    parser.add_argument("input", help="Path to JSON sample or JSON Schema file")
    parser.add_argument("-t", "--title", default="", help="Title for the generated documentation")
    parser.add_argument("-o", "--output", help="Output Markdown file path (prints to stdout if omitted)")

    args = parser.parse_args()

    try:
        md_content = process_input(args.input, args.title)
        if args.output:
            Path(args.output).write_text(md_content, encoding="utf-8")
            print(f"Successfully wrote documentation to {args.output}", file=sys.stderr)
        else:
            print(md_content)
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
