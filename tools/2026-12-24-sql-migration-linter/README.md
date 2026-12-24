# SQL Migration Linter & Safety Gate

A zero-dependency Python CLI tool that scans SQL migration files in CI/CD pipelines to catch dangerous production database operations before deployment.

## Features

- **Catches Table-Locking Defaults**: Flags `ALTER TABLE ... ADD COLUMN ... DEFAULT` anti-patterns that lock large tables.
- **Prevents Destructive Drops & Renames**: Flags unverified table drops and table renames that break application uptime.
- **Lightweight & Fast**: Pure Python standard library with zero external dependencies, running in milliseconds in any CI runner.

## Installation & Usage

Drop `main.py` into your repository or call it directly in your CI pipeline:

```bash
python main.py ./migrations
```

### Options

- `--strict`: Treat all warnings (like unindexed foreign keys) as fatal errors (exit code 1).

### Example CI Integration (GitHub Actions)

```yaml
- name: Lint SQL Migrations
  run: python ./scripts/main.py ./db/migrations
```
