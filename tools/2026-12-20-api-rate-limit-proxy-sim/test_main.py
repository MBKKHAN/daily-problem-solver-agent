"""
Tests for API Rate Limit & Quota Exhaustion Simulator
"""

import json
import tempfile
import pytest
from main import TokenBucket, ConcurrencyLimiter, run_simulation


def test_token_bucket_allows_and_blocks():
    bucket = TokenBucket(capacity=2.0, refill_rate_per_sec=1.0)
    assert bucket.consume(1.0) is True
    assert bucket.consume(1.0) is True
    assert bucket.consume(1.0) is False  # Empty now


def test_concurrency_limiter():
    limiter = ConcurrencyLimiter(max_concurrent=1)
    assert limiter.acquire() is True
    assert limiter.acquire() is False
    limiter.release()
    assert limiter.acquire() is True


def test_run_simulation():
    plan = [
        {"id": "1", "cost": 1, "delay_ms": 0},
        {"id": "2", "cost": 1, "delay_ms": 0},
        {"id": "3", "cost": 5, "delay_ms": 0}
    ]
    bucket = TokenBucket(capacity=2.0, refill_rate_per_sec=0.1)
    concurrency = ConcurrencyLimiter(max_concurrent=5)
    
    results = run_simulation(plan, bucket, concurrency)
    assert results["total_requests"] == 3
    assert results["success"] + results["rate_limited_token"] + results["rate_limited_concurrency"] == 3
