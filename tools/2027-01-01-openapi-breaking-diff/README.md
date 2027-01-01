# OpenAPI Breaking Change Diff CLI (`openapi-breaking-diff`)

A fast, zero-dependency Python CLI tool that compares two OpenAPI 3.x JSON specifications and flags breaking API contract changes before deployment.

## Features
- **Pure Python Standard Library** (no Node.js, Java, or pip dependencies required)
- Resolves internal `$ref` schemas (including nested objects, arrays, `allOf`, and cyclic references)
- Detects:
  - Removed paths or HTTP methods
  - Removed parameters or optional parameters promoted to required
  - New required query/header/path parameters or request body fields
  - Narrowed request enums
  - Removed 2xx success responses or removed response properties
  - Schema type and nullability mismatches
- Outputs **Text**, **Markdown** (for PR comments), or **JSON** (for CI pipelines)
- Exits with code `1` on breaking changes for instant CI/CD gating

## Requirements
- Python 3.10+

## CLI Usage

```bash
# Basic terminal diff (exits 1 if breaking changes are found)
python3 main.py openapi-prod.json openapi-pr.json

# Generate a Markdown report for a GitHub/GitLab PR comment
python3 main.py openapi-prod.json openapi-pr.json --format markdown --output diff-report.md

# Emit JSON including non-breaking additions without failing the build
python3 main.py openapi-prod.json openapi-pr.json --format json --include-non-breaking --no-fail
```

## Running Tests

```bash
pytest -v
```
