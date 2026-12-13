import csv
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import threading
import pytest

import main


class MockWebhookServer:
    def __init__(self) -> None:
        self.requests: list[dict] = []
        self.fail_until_attempt: dict[str, int] = {}
        self.attempt_counts: dict[str, int] = {}
        self.always_fail_paths: set[str] = {"/fail"}
        self.bad_request_paths: set[str] = {"/bad"}
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                body = self.rfile.read(length)
                headers_lower = {k.lower(): v for k, v in self.headers.items()}
                outer.requests.append(
                    {"path": self.path, "headers": headers_lower, "body": body}
                )

                if self.path in outer.bad_request_paths:
                    self.send_response(400)
                    self.end_headers()
                    self.wfile.write(b"bad payload")
                    return

                if self.path in outer.always_fail_paths:
                    self.send_response(500)
                    self.end_headers()
                    self.wfile.write(b"internal error")
                    return

                count = outer.attempt_counts.get(self.path, 0) + 1
                outer.attempt_counts[self.path] = count
                threshold = outer.fail_until_attempt.get(self.path, 0)
                if count <= threshold:
                    self.send_response(503)
                    self.end_headers()
                    self.wfile.write(b"temporarily unavailable")
                    return

                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"ok")

            def log_message(self, format: str, *args) -> None:  # noqa: A002
                return

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_port
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def url(self, path: str = "/hook") -> str:
        return f"http://127.0.0.1:{self.port}{path}"

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture()
def webhook_server():
    srv = MockWebhookServer()
    try:
        yield srv
    finally:
        srv.close()


def test_replay_jsonl_with_hmac_sha256_prefix(tmp_path: Path, webhook_server: MockWebhookServer) -> None:
    dlq = tmp_path / "events.jsonl"
    report = tmp_path / "report.json"
    events = [
        {"id": "evt_1", "event_type": "invoice.paid", "payload": {"amount": 4900}},
        {"id": "evt_2", "event_type": "customer.created", "payload": {"id": "cus_99"}},
    ]
    dlq.write_text("\n".join(json.dumps(e) for e in events) + "\n", encoding="utf-8")

    secret = "whsec_test_secret"
    exit_code = main.main([
        str(dlq),
        "--url", webhook_server.url("/hook"),
        "--secret", secret,
        "--sig-header", "X-Hub-Signature-256",
        "--sig-scheme", "sha256-prefix",
        "-H", "X-Replay-Source: dlq-cli",
        "--report", str(report),
        "--quiet",
    ])

    assert exit_code == 0
    assert len(webhook_server.requests) == 2

    first_req = webhook_server.requests[0]
    assert first_req["headers"]["x-replay-source"] == "dlq-cli"
    expected_digest = hmac.new(secret.encode(), first_req["body"], hashlib.sha256).hexdigest()
    assert first_req["headers"]["x-hub-signature-256"] == f"sha256={expected_digest}"

    report_data = json.loads(report.read_text(encoding="utf-8"))
    assert len(report_data) == 2
    assert all(item["status"] == "succeeded" for item in report_data)


def test_timestamped_v1_signature_format() -> None:
    sig = main.compute_signature("sec123", b'{"ok":true}', scheme="timestamped-v1", timestamp=1700000000)
    expected = hmac.new(b"sec123", b'1700000000.{"ok":true}', hashlib.sha256).hexdigest()
    assert sig == f"t=1700000000,v1={expected}"


def test_retries_succeed_on_transient_503(tmp_path: Path, webhook_server: MockWebhookServer) -> None:
    webhook_server.fail_until_attempt["/flaky"] = 2
    dlq = tmp_path / "flaky.json"
    dlq.write_text(json.dumps([{"id": "evt_flaky", "payload": {"retry": True}}]), encoding="utf-8")

    exit_code = main.main([
        str(dlq),
        "--url", webhook_server.url("/flaky"),
        "--retries", "2",
        "--backoff", "0.01",
        "--quiet",
    ])

    assert exit_code == 0
    assert len(webhook_server.requests) == 3


def test_failed_events_written_to_failed_out_and_csv_report(
    tmp_path: Path, webhook_server: MockWebhookServer
) -> None:
    dlq = tmp_path / "mixed.jsonl"
    failed_out = tmp_path / "still_failed.jsonl"
    report_csv = tmp_path / "audit.csv"
    events = [
        {"id": "ok_1", "target_url": webhook_server.url("/hook"), "payload": {"a": 1}},
        {"id": "fail_1", "target_url": webhook_server.url("/fail"), "payload": {"a": 2}},
        {"id": "bad_1", "target_url": webhook_server.url("/bad"), "payload": {"a": 3}},
    ]
    dlq.write_text("\n".join(json.dumps(e) for e in events) + "\n", encoding="utf-8")

    exit_code = main.main([
        str(dlq),
        "--retries", "1",
        "--backoff", "0.01",
        "--failed-out", str(failed_out),
        "--report", str(report_csv),
        "--quiet",
    ])

    assert exit_code == 1
    failed_lines = [json.loads(line) for line in failed_out.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert [item["id"] for item in failed_lines] == ["fail_1", "bad_1"]

    with report_csv.open("r", encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 3
    assert rows[0]["status"] == "succeeded"
    assert rows[1]["http_status"] == "500"
    assert rows[2]["attempts"] == "1"  # 400 is non-retryable


def test_filter_event_and_dry_run(tmp_path: Path, webhook_server: MockWebhookServer) -> None:
    dlq = tmp_path / "events.json"
    dlq.write_text(
        json.dumps([
            {"id": "1", "event_type": "order.created", "payload": {}},
            {"id": "2", "event_type": "order.paid", "payload": {}},
        ]),
        encoding="utf-8",
    )

    exit_code = main.main([
        str(dlq),
        "--url", webhook_server.url("/hook"),
        "--filter-event", "order.paid",
        "--dry-run",
        "--quiet",
    ])

    assert exit_code == 0
    assert len(webhook_server.requests) == 0


def test_invalid_input_returns_exit_code_2(tmp_path: Path) -> None:
    missing = tmp_path / "missing.jsonl"
    assert main.main([str(missing)]) == 2

    bad_json = tmp_path / "bad.jsonl"
    bad_json.write_text("{not valid json\n", encoding="utf-8")
    assert main.main([str(bad_json)]) == 2
