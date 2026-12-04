# env-schema-diff

A zero-dependency Python CLI utility that validates `.env` files against annotated `.env.example` templates and safely compares environment files with automatic secret masking.

## Features

- **Schema directives** inside `.env.example` comments:
  - `# @required` / `# @optional`
  - `# @type: str|int|float|bool|port|url|email`
  - `# @enum: dev, staging, prod`
  - `# @regex: ^v\d+\.\d+$`
  - `# @secret` (forces masking in output)
- **Syntax checks**: catches malformed lines, invalid key names, unclosed quotes, and duplicate keys.
- **Safe environment diffing**: masks secret-like keys (`*SECRET*`, `*TOKEN*`, `*PASSWORD*`, `*KEY*`, etc.) unless `--show-values` is passed.
- **CI-friendly**: exit codes (`0` pass, `1` validation/diff failure, `2` file error), `--strict`, `--no-extra`, and `--format json`.

## Usage

### 1. Annotate `.env.example`

```dotenv
# @type: enum
# @enum: development, staging, production
APP_ENV=development

# @type: port
PORT=8080

# @type: url
DATABASE_URL=postgres://localhost:5432/app

# @optional
# @type: email
ALERT_EMAIL=
```

### 2. Validate `.env` against `.env.example`

```bash
python main.py check .env --schema .env.example
python main.py check .env -s .env.example --no-extra --strict --format json
```

### 3. Diff two `.env` files

```bash
python main.py diff .env.staging .env.production
python main.py diff .env.staging .env.production --fail-on-diff --format json
```

## Running Tests

```bash
pytest -q
```
