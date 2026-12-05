"""
Tests for Log Metric Aggregator
"""

import io
import json
import pytest
from main import parse_line, analyze_logs, compute_percentiles

def test_parse_line_json():
    line = '{"status": 200, "latency": 45.5, "method": "GET", "url": "/api/v1/health"}'
    parsed = parse_line(line)
    assert parsed is not None
    assert parsed["status"] == "200"
    assert parsed["latency"] == 45.5
    assert parsed["method"] == "GET"
    assert parsed["url"] == "/api/v1/health"

def test_parse_line_clf():
    line = '127.0.0.1 - - [05/Dec/2026:10:00:00 +0000] "POST /submit HTTP/1.1" 201 232'
    parsed = parse_line(line)
    assert parsed is not None
    assert parsed["status"] == "201"
    assert parsed["method"] == "POST"
    assert parsed["url"] == "/submit"

def test_parse_line_invalid():
    assert parse_line("") is None
    assert parse_line("random garbage log line") is None

def test_compute_percentiles():
    vals = [10, 20, 30, 40, 50, 60, 70, 80, 90, 100]
    res = compute_percentiles(vals, [50, 90])
    assert "50" in res
    assert "90" in res
    assert res["50"] >= 50

def test_analyze_logs():
    log_data = (
        '{"status": 200, "latency": 10, "method": "GET", "url": "/home"}\n'
        '{"status": 500, "latency": 150, "method": "POST", "url": "/submit"}\n'
        'invalid line format\n'
    )
    f = io.StringIO(log_data)
    results = analyze_logs(f)
    assert results["total_lines"] == 3
    assert results["parsed_lines"] == 2
    assert results["error_rate_pct"] == 50.0
    assert results["status_breakdown"]["200"] == 1
    assert results["status_breakdown"]["500"] == 1
