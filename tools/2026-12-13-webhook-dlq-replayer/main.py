#!/usr/bin/env python3
"""Webhook DLQ Replayer: replay dead-lettered webhook events with HMAC signing and audit reporting."""

from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
import hashlib
import hmac
import json
from pathlib import Path
import sys
import time
from typing import Any
import urllib.error
import urllib.request


def load_events(path: Path) -> list[dict[str, Any]]:
    """Load webhook events from a .jsonl file or a .json file (list or single object)."""
    if not path.exists():
        raise FileNotFoundError(f"Input file not found: {path}")

    raw = path.read_text(encoding="utf-8").strip()
    if not raw:
        return []

    if path.suffix.lower() == ".jsonl":
        events: list[dict[str, Any]] = []
        for idx, line in enumerate(raw.splitlines(), start=1):
            stripped = line.strip()
            if not stripped:
                continue
            try:
                item = json.loads(stripped)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Invalid JSON on line {idx} of {path}: {exc}") from exc
            if not isinstance(item, dict):
                raise ValueError(f"Line {idx} of {path} must be a JSON object")
            events.append(item)
        return events

    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON in {path}: {exc}") from exc

    if isinstance(parsed, list):
        for idx, item in enumerate(parsed):
            if not isinstance(item, dict):
                raise ValueError(f"Element {idx} in {path} must be a JSON object")
        return parsed
    if isinstance(parsed, dict):
        return [parsed]
    raise ValueError(f"Root JSON in {path} must be an object or array of objects")


def compute_signature(
    secret: str,
    body_bytes: bytes,
    scheme: str = "sha256-prefix",
    timestamp: int | None = None,
) -> str:
    """Compute an HMAC-SHA256 webhook signature header value."""
    secret_bytes = secret.encode("utf-8")
    ts = int(time.time()) if timestamp is None else timestamp

    if scheme == "raw-hex":
        return hmac.new(secret_bytes, body_bytes, hashlib.sha256).hexdigest()
    if scheme == "sha256-prefix":
        digest = hmac.new(secret_bytes, body_bytes, hashlib.sha256).hexdigest()
        return f"sha256={digest}"
    if scheme == "timestamped-v1":
        signed_payload = f"{ts}.".encode("utf-8") + body_bytes
        digest = hmac.new(secret_bytes, signed_payload, hashlib.sha256).hexdigest()
        return f"t={ts},v1={digest}"
    raise ValueError(f"Unsupported signature scheme: {scheme}")


def serialize_payload(payload: Any) -> bytes:
    """Serialize event payload to UTF-8 JSON bytes or raw UTF-8 string bytes."""
    if isinstance(payload, (bytes, bytearray)):
        return bytes(payload)
    if isinstance(payload, str):
        return payload.encode("utf-8")
    return json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def parse_extra_headers(header_args: list[str]) -> dict[str, str]:
    """Parse CLI -H 'Key: Value' arguments."""
    headers: dict[str, str] = {}
    for item in header_args:
        if ":" not in item:
            raise ValueError(f"Invalid header format '{item}'. Expected 'Key: Value'.")
        key, value = item.split(":", 1)
        key = key.strip()
        if not key:
            raise ValueError(f"Empty header name in '{item}'.")
        headers[key] = value.strip()
    return headers


def replay_single_event(
    event: dict[str, Any],
    index: int,
    default_url: str | None,
    secret: str | None,
    sig_header: str,
    sig_scheme: str,
    timeout: float,
    retries: int,
    backoff: float,
    dry_run: bool,
    extra_headers: dict[str, str],
) -> dict[str, Any]:
    """Replay one webhook event with retries and return an audit record."""
    event_id = str(event.get("id") or event.get("event_id") or f"event-{index + 1}")
    event_type = str(event.get("event_type") or event.get("type") or "unknown")
    target_url = str(event.get("target_url") or event.get("url") or default_url or "")

    if not target_url:
        return {
            "event_id": event_id,
            "event_type": event_type,
            "target_url": "",
            "status": "failed",
            "http_status": None,
            "attempts": 0,
            "latency_ms": 0.0,
            "error": "Missing target_url and no --url override provided",
            "response_snippet": "",
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        }

    payload = event.get("payload", event)
    body_bytes = serialize_payload(payload)

    headers: dict[str, str] = {"Content-Type": "application/json", "User-Agent": "webhook-dlq-replayer/1.0"}
    event_headers = event.get("headers")
    if isinstance(event_headers, dict):
        for k, v in event_headers.items():
            if str(k).lower() not in {"content-length", "host"}:
                headers[str(k)] = str(v)
    headers.update(extra_headers)

    if secret:
        headers[sig_header] = compute_signature(secret=secret, body_bytes=body_bytes, scheme=sig_scheme)

    if dry_run:
        return {
            "event_id": event_id,
            "event_type": event_type,
            "target_url": target_url,
            "status": "dry_run",
            "http_status": None,
            "attempts": 0,
            "latency_ms": 0.0,
            "error": "",
            "response_snippet": "",
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        }

    max_attempts = max(1, retries + 1)
    last_error = ""
    last_status: int | None = None
    last_snippet = ""
    total_start = time.monotonic()

    for attempt in range(1, max_attempts + 1):
        req = urllib.request.Request(target_url, data=body_bytes, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                status_code = resp.getcode()
                resp_body = resp.read(512).decode("utf-8", errors="replace")
                latency_ms = round((time.monotonic() - total_start) * 1000.0, 2)
                return {
                    "event_id": event_id,
                    "event_type": event_type,
                    "target_url": target_url,
                    "status": "succeeded",
                    "http_status": status_code,
                    "attempts": attempt,
                    "latency_ms": latency_ms,
                    "error": "",
                    "response_snippet": resp_body,
                    "timestamp_utc": datetime.now(timezone.utc).isoformat(),
                }
        except urllib.error.HTTPError as exc:
            last_status = exc.code
            try:
                last_snippet = exc.read(512).decode("utf-8", errors="replace")
            except Exception:
                last_snippet = ""
            last_error = f"HTTP {exc.code}: {exc.reason}"
            retryable = exc.code == 429 or exc.code >= 500
            if not retryable:
                break
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_status = None
            last_error = str(exc)

        if attempt < max_attempts and backoff > 0:
            time.sleep(backoff * (2 ** (attempt - 1)))

    latency_ms = round((time.monotonic() - total_start) * 1000.0, 2)
    return {
        "event_id": event_id,
        "event_type": event_type,
        "target_url": target_url,
        "status": "failed",
        "http_status": last_status,
        "attempts": attempt,
        "latency_ms": latency_ms,
        "error": last_error,
        "response_snippet": last_snippet,
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
    }


def write_report(results: list[dict[str, Any]], report_path: Path) -> None:
    """Write replay audit report as CSV or JSON based on file extension."""
    report_path.parent.mkdir(parents=True, exist_ok=True)
    if report_path.suffix.lower() == ".csv":
        fieldnames = [
            "event_id",
            "event_type",
            "target_url",
            "status",
            "http_status",
            "attempts",
            "latency_ms",
            "error",
            "response_snippet",
            "timestamp_utc",
        ]
        with report_path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(results)
    else:
        report_path.write_text(json.dumps(results, indent=2), encoding="utf-8")


def write_failed_dlq(
    events: list[dict[str, Any]],
    results: list[dict[str, Any]],
    failed_out_path: Path,
) -> int:
    """Write events that still failed into a JSONL file for subsequent retry."""
    failed_out_path.parent.mkdir(parents=True, exist_ok=True)
    failed_events = [
        event
        for event, result in zip(events, results)
        if result.get("status") == "failed"
    ]
    lines = [json.dumps(ev, ensure_ascii=False) for ev in failed_events]
    content = ("\n".join(lines) + "\n") if lines else ""
    failed_out_path.write_text(content, encoding="utf-8")
    return len(failed_events)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="webhook-dlq-replayer",
        description="Replay dead-lettered webhook JSON/JSONL events with HMAC signing, backoff, and audit reports.",
    )
    parser.add_argument("input_file", type=Path, help="Path to .jsonl or .json webhook DLQ file")
    parser.add_argument("--url", dest="default_url", default=None, help="Override or fallback target webhook URL")
    parser.add_argument("--secret", default=None, help="HMAC-SHA256 signing secret")
    parser.add_argument("--sig-header", default="X-Webhook-Signature", help="Header name for HMAC signature")
    parser.add_argument(
        "--sig-scheme",
        choices=["raw-hex", "sha256-prefix", "timestamped-v1"],
        default="sha256-prefix",
        help="Signature format (default: sha256-prefix)",
    )
    parser.add_argument("-H", "--header", action="append", default=[], help="Extra HTTP header 'Key: Value' (repeatable)")
    parser.add_argument("--filter-event", default=None, help="Only replay events matching event_type/type")
    parser.add_argument("--rate-limit", type=float, default=0.0, help="Max requests per second (0 = unlimited)")
    parser.add_argument("--retries", type=int, default=2, help="Retries per event on 5xx/429/network errors")
    parser.add_argument("--backoff", type=float, default=0.5, help="Initial backoff in seconds")
    parser.add_argument("--timeout", type=float, default=10.0, help="HTTP request timeout in seconds")
    parser.add_argument("--dry-run", action="store_true", help="Validate and preview without sending HTTP requests")
    parser.add_argument("--report", type=Path, default=None, help="Output audit report path (.json or .csv)")
    parser.add_argument("--failed-out", type=Path, default=None, help="Write still-failing events to JSONL file")
    parser.add_argument("--quiet", action="store_true", help="Suppress per-event stdout summary")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        events = load_events(args.input_file)
        extra_headers = parse_extra_headers(args.header)
    except (FileNotFoundError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    if args.filter_event:
        events = [
            ev
            for ev in events
            if str(ev.get("event_type") or ev.get("type") or "") == args.filter_event
        ]

    results: list[dict[str, Any]] = []
    min_interval = (1.0 / args.rate_limit) if args.rate_limit > 0 else 0.0

    for idx, event in enumerate(events):
        start = time.monotonic()
        res = replay_single_event(
            event=event,
            index=idx,
            default_url=args.default_url,
            secret=args.secret,
            sig_header=args.sig_header,
            sig_scheme=args.sig_scheme,
            timeout=args.timeout,
            retries=args.retries,
            backoff=args.backoff,
            dry_run=args.dry_run,
            extra_headers=extra_headers,
        )
        results.append(res)
        if not args.quiet:
            print(
                f"[{res['status'].upper()}] id={res['event_id']} type={res['event_type']} "
                f"http={res['http_status']} attempts={res['attempts']} latency={res['latency_ms']}ms"
            )
        if min_interval > 0 and not args.dry_run and idx < len(events) - 1:
            elapsed = time.monotonic() - start
            if elapsed < min_interval:
                time.sleep(min_interval - elapsed)

    if args.report:
        write_report(results, args.report)

    if args.failed_out:
        write_failed_dlq(events, results, args.failed_out)

    failed_count = sum(1 for r in results if r["status"] == "failed")
    succeeded_count = sum(1 for r in results if r["status"] == "succeeded")
    dry_count = sum(1 for r in results if r["status"] == "dry_run")

    if not args.quiet:
        print(
            f"Summary: total={len(results)} succeeded={succeeded_count} "
            f"failed={failed_count} dry_run={dry_count}"
        )

    return 1 if failed_count > 0 else 0


if __name__ == "__main__":
    sys.exit(main())
