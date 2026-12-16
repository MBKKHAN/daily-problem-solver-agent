# Daily Problem-Solving Tools Catalog

Automatically generated, `pytest`-verified Python utilities targeting high-frequency operational and business bottlenecks.

| Date | Tool | Summary | Path |
| :--- | :--- | :--- | :--- |
| 2026-12-16 | **SaaS Seat & License Waste Auditor** | Audits SaaS user seat exports against HR/IdP directories and login activity to detect orphaned, stale, and duplicate licenses. Calculates exact monthly and annualized recoverable spend in seconds using zero external dependencies. | `tools/2026-12-16-saas-seat-auditor` |
| 2026-12-13 | **Webhook DLQ Replayer & Signature Auditor** | Replays dead-lettered webhook events (JSON/JSONL) against target API endpoints with automatic HMAC-SHA256 re-signing, rate limiting, exponential backoff, and failure isolation. Eliminates hours of brittle manual curl scripting when recovering dropped payment, e-commerce, or SaaS integration webhooks. | `tools/2026-12-13-webhook-dlq-replayer` |
| 2026-12-08 | **JSON Schema & Data Dictionary Documenter** | Automates the generation of clean, human-readable Markdown data dictionaries and integration specs directly from raw JSON API payloads or JSON Schema files, eliminating manual documentation drift for client-facing APIs. | `tools/2026-12-08-json-schema-doc-generator` |
| 2026-12-06 | **CSV Payout & Ledger Reconciler CLI** | Eliminates manual daily spreadsheet cross-checking by automatically reconciling internal order/invoice CSV ledgers against payment processor payout CSVs. Detects missing settlements, cent-level amount drift, fee overcharges, net-math errors, and duplicate entries in seconds with CI-ready exit codes and audit reports. | `tools/2026-12-06-csv-payout-reconciler` |
| 2026-12-05 | **Production Log Metric Aggregator** | Instantly parses newline-delimited operational or server logs to compute error rates, latency percentiles, and traffic volume without expensive SaaS log indexing. Solves the daily bottleneck of rapidly auditing system health or extracting metrics for client SLA reporting. | `tools/2026-12-05-log-metric-aggregator` |
| 2026-12-04 | **Env Schema Validator & Diff Tool** | Validates .env files against annotated .env.example templates (types, enums, regexes, required keys) and safely diffs environment files with automatic secret masking for local development and CI pipelines. | `tools/2026-12-04-env-schema-diff` |
