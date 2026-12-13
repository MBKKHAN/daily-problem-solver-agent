# Webhook DLQ Replayer

A zero-dependency Python CLI tool for safely replaying dead-lettered webhook payloads (`.jsonl` or `.json`) against production, staging, or local APIs—complete with fresh HMAC-SHA256 signatures, exponential backoff, rate limiting, and audit reporting.

## Why It Exists
When a webhook consumer goes down, times out, or rotates secrets, queued events pile up in S3, SQS dumps, or database exports. Writing one-off `curl` loops risks duplicate charges, failed signature verification, or overwhelming downstream services.

## Setup
Requires Python 3.10+ (standard library only).

```bash
python3 main.py --help
```

Run the test suite (requires `pytest`):

```bash
pytest -v
```

## Input Format
Supports `.jsonl` (one JSON object per line) or `.json` (array of objects or single object). Each event can contain:
- `id` or `event_id` (optional)
- `event_type` or `type` (optional, used with `--filter-event`)
- `target_url` or `url` (optional if `--url` is passed)
- `headers` (optional dict of original headers)
- `payload` (optional; if omitted, the whole object is sent)

## CLI Examples

### 1. Dry-run filtered events
```bash
python3 main.py dlq_events.jsonl \
  --url https://api.example.com/webhooks/stripe \
  --filter-event invoice.payment_succeeded \
  --dry-run
```

### 2. Replay with Stripe-style `t=...,v1=...` HMAC re-signing and rate limiting
```bash
python3 main.py dlq_events.jsonl \
  --url https://api.example.com/webhooks/billing \
  --secret "$WEBHOOK_SECRET" \
  --sig-header Stripe-Signature \
  --sig-scheme timestamped-v1 \
  --rate-limit 5 \
  --retries 3 \
  --report replay_audit.csv \
  --failed-out still_failed.jsonl
```

### 3. Replay GitHub/Shopify-style `sha256=<hex>` webhooks
```bash
python3 main.py shopify_dlq.json \
  --url https://staging.example.com/hooks/orders \
  --secret "$SHOPIFY_SECRET" \
  --sig-header X-Shopify-Hmac-Sha256 \
  --sig-scheme sha256-prefix
```

## Exit Codes
- `0`: All processed events succeeded (or `--dry-run` completed)
- `1`: One or more events failed after retries
- `2`: Invalid CLI arguments or malformed input file
