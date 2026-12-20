"""
API Rate Limit & Quota Exhaustion Simulator
Validates outbound client traffic patterns against complex provider rate limits.
"""

import argparse
import json
import sys
import time
from typing import Dict, List


class TokenBucket:
    def __init__(self, capacity: float, refill_rate_per_sec: float):
        self.capacity = capacity
        self.tokens = capacity
        self.refill_rate = refill_rate_per_sec
        self.last_refill = time.time()

    def consume(self, tokens: int = 1) -> bool:
        now = time.time()
        elapsed = now - self.last_refill
        self.last_refill = now
        self.tokens = min(self.capacity, self.tokens + elapsed * self.refill_rate)
        
        if self.tokens >= tokens:
            self.tokens -= tokens
            return True
        return False


class ConcurrencyLimiter:
    def __init__(self, max_concurrent: int):
        self.max_concurrent = max_concurrent
        self.current = 0

    def acquire(self) -> bool:
        if self.current < self.max_concurrent:
            self.current += 1
            return True
        return False

    def release(self):
        if self.current > 0:
            self.current -= 1


def run_simulation(traffic_plan: List[Dict], bucket: TokenBucket, concurrency: ConcurrencyLimiter) -> Dict:
    results = {
        "total_requests": len(traffic_plan),
        "success": 0,
        "rate_limited_token": 0,
        "rate_limited_concurrency": 0,
        "timeline": []
    }

    for step in traffic_plan:
        req_id = step.get("id", "req")
        cost = step.get("cost", 1)
        
        # Check concurrency
        if not concurrency.acquire():
            results["rate_limited_concurrency"] += 1
            results["timeline"].append({"id": req_id, "status": "REJECTED_CONCURRENCY"})
            continue

        try:
            # Check token bucket rate limit
            if not bucket.consume(cost):
                results["rate_limited_token"] += 1
                results["timeline"].append({"id": req_id, "status": "REJECTED_RATE_LIMIT"})
            else:
                results["success"] += 1
                results["timeline"].append({"id": req_id, "status": "SUCCESS"})
        finally:
            concurrency.release()
        
        # Optional micro-sleep for realistic timing simulation
        time.sleep(step.get("delay_ms", 0) / 1000.0)

    return results


def main():
    parser = argparse.ArgumentParser(description="Simulate API rate limits & quotas for resilience testing.")
    parser.add_argument("--plan", required=True, help="Path to JSON traffic plan file.")
    parser.add_argument("--capacity", type=float, default=10.0, help="Token bucket capacity.")
    parser.add_argument("--refill-rate", type=float, default=5.0, help="Tokens per second refill rate.")
    parser.add_argument("--max-concurrency", type=int, default=3, help="Max concurrent requests.")
    
    args = parser.parse_args()

    try:
        with open(args.plan, "r") as f:
            plan = json.load(f)
    except Exception as e:
        print(f"Error reading traffic plan: {e}", file=sys.stderr)
        sys.exit(1)

    bucket = TokenBucket(args.capacity, args.refill_rate)
    concurrency = ConcurrencyLimiter(args.max_concurrency)

    print(f"Starting simulation with {len(plan)} requests...")
    start_time = time.time()
    summary = run_simulation(plan, bucket, concurrency)
    duration = time.time() - start_time

    summary["duration_seconds"] = round(duration, 3)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
