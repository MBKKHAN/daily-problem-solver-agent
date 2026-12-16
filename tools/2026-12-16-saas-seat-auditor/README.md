# SaaS Seat & License Waste Auditor (`saas-seat-auditor`)

A zero-dependency Python CLI tool that audits SaaS license exports (CSV or JSON) against login activity and an authoritative HR/IdP directory to identify **orphaned**, **stale**, and **duplicate** paid seats.

## Why It Exists

Finance, IT, and RevOps teams routinely lose 15%–30% of monthly SaaS spend on ex-employees, inactive contractors, and forgotten trials. `saas-seat-auditor` turns raw CSV/JSON exports into an exact reclamation checklist and dollar-savings summary in seconds.

## Setup

Requires **Python 3.10+** (standard library only).

```bash
python3 --version
```

Run the test suite with `pytest`:

```bash
pytest -v
```

## CLI Usage

### 1. Basic inactivity audit (CSV export)

```bash
python3 main.py \
  --seats figma_seats.csv \
  --inactive-days 30 \
  --default-cost 15.00
```

### 2. Cross-reference SaaS seats against HR / Okta directory

```bash
python3 main.py \
  --seats salesforce_users.csv \
  --directory okta_directory.csv \
  --inactive-days 45 \
  --as-of 2026-12-16
```

### 3. Export JSON or CSV report for FinOps / Finance review

```bash
python3 main.py \
  --seats slack_members.json \
  --directory hr_roster.csv \
  --format csv \
  --out slack_reclaim_list.csv
```

### 4. Enforce budget hygiene in scheduled CI/Cron jobs

```bash
python3 main.py \
  --seats github_seats.csv \
  --directory okta_directory.csv \
  --format json \
  --fail-on-waste
```

`--fail-on-waste` exits with code `2` whenever recoverable spend is detected (and `0` when clean).

## Supported Input Columns

Headers are normalized case-insensitively:
- **Seats (`--seats`)**: `email` (`user_email`, `work_email`), `status` (`state`, `active`), `last_active` (`last_login`, `last_seen`), `plan` (`tier`, `role`), `monthly_cost` (`cost`, `price`, `spend`)
- **Directory (`--directory`)**: `email` (`work_email`, `primary_email`), `status` (`employment_status`, `state`), `department` (`dept`, `team`)
