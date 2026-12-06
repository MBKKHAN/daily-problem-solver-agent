# csv-payout-reconciler

Zero-dependency Python CLI tool that reconciles internal order/invoice ledger CSVs against payment processor payout CSVs (Stripe, PayPal, Adyen, Square, or bank settlements).

## Features

- **Zero external dependencies**: Uses only the Python standard library (`csv`, `decimal`, `json`, `argparse`).
- **Exact cent precision**: Uses `Decimal` arithmetic with configurable cent tolerance.
- **Comprehensive checks**:
  - Missing payouts (`missing_in_payout`) & unrecorded settlements (`missing_in_ledger`)
  - Amount mismatches (`amount_mismatch`) & currency mismatches (`currency_mismatch`)
  - Duplicate transaction IDs in either file (`duplicate_in_ledger`, `duplicate_in_payout`)
  - Processor net math verification (`gross - fee == net`)
  - Optional fee rate auditing (`--fee-rate` + `--fee-fixed`)
- **Automation-friendly exit codes**:
  - `0`: Clean reconciliation (or `--no-fail-on-diff` set)
  - `1`: Input/config/CSV schema error
  - `2`: Discrepancies detected

## Setup

Requires Python 3.10+.

```bash
python3 main.py --help
```

Run the test suite:

```bash
pytest -q
```

## CLI Usage Examples

### 1. Basic daily reconciliation

```bash
python3 main.py \
  --ledger exports/orders_2026-12-06.csv \
  --payout exports/stripe_payout_2026-12-06.csv
```

### 2. Custom columns, ignored statuses, and fee auditing

```bash
python3 main.py \
  --ledger exports/invoices.csv \
  --ledger-id-col invoice_id \
  --ledger-amount-col subtotal \
  --ignore-status draft \
  --ignore-status void \
  --payout exports/settlement.csv \
  --payout-id-col metadata_invoice_id \
  --payout-gross-col gross \
  --fee-rate 0.029 \
  --fee-fixed 0.30 \
  --format markdown \
  --output reports/reconcile_2026-12-06.md
```

### 3. JSON output for Slack/webhook alerting in cron or CI

```bash
python3 main.py \
  --ledger ledger.csv \
  --payout payout.csv \
  --format json
```
