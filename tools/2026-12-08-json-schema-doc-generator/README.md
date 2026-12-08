# JSON Schema & Data Dictionary Documenter

A zero-dependency Python CLI tool that ingests raw JSON payloads or JSON schemas and outputs pristine, human-readable Markdown data dictionaries and integration specifications.

## Features

- **Zero External Dependencies**: Uses Python standard library only.
- **Automatic Type Inference**: Recursively inspects nested objects and arrays.
- **Integration Ready**: Instantly produces clean Markdown tables for client onboarding, Confluence, or GitHub wikis.

## Installation & Setup

Ensure Python 3.8+ is installed. Place `main.py` in your working directory or path.

## CLI Usage Examples

### 1. Generate Markdown to Standard Output
```bash
python main.py sample_payload.json -t "Stripe Webhook Spec"
```

### 2. Save Directly to a Documentation File
```bash
python main.py data/user_response.json -o docs/user_dictionary.md -t "User API Response"
```

### 3. Run Tests
```bash
pytest test_main.py
```
