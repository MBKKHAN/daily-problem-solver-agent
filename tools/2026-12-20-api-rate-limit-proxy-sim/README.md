# API Rate Limit & Quota Exhaustion Simulator

A lightweight, zero-dependency CLI tool to simulate complex third-party API rate limits and quotas against application traffic plans. Catch resilience flaws before deploying to production.

## Features
- **Token Bucket Simulation**: Test burst vs sustained rate limits.
- **Concurrency Limiting**: Validate behavior under strict simultaneous request ceilings.
- **JSON-based Traffic Plans**: Easily script complex testing workloads.

## Installation
No installation required other than Python 3.8+.

## Usage
1. Create a traffic plan file (`plan.json`):
```json
[
  {"id": "req_1", "cost": 1, "delay_ms": 10},
  {"id": "req_2", "cost": 2, "delay_ms": 10},
  {"id": "req_3", "cost": 1, "delay_ms": 10}
]
```

2. Run the simulation:
```bash
python main.py --plan plan.json --capacity 2.0 --refill-rate 1.0 --max-concurrency 2
```
