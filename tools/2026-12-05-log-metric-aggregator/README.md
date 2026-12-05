# Log Metric Aggregator

A zero-dependency Python CLI utility that parses high-volume newline-delimited logs (JSON or Common Log Format) to compute operational metrics instantly without complex log management infrastructure.

## Features
- **Zero External Dependencies**: Uses Python standard library only (`argparse`, `re`, `json`, `collections`).
- **Dual Format Support**: Automatically handles JSON structured logs and standard Common Log Format (CLF).
- **Performance Insights**: Computes error rates, request volumes, status code breakdowns, and latency percentiles (p50, p95, p99).
- **Flexible Inputs**: Accepts files directly or via Unix pipes (stdin).

## Installation & Setup
No installation required other than having Python 3.8+ installed.

```bash
# Clone or copy main.py
python3 main.py --help
```

## Usage Examples

### 1. Analyze a log file and output human-readable report
```bash
python3 main.py access.log
```

### 2. Output metrics in JSON format for CI/CD or monitoring scripts
```bash
python3 main.py --json access.log > metrics.json
```

### 3. Pipe logs from remote servers via SSH
```bash
ssh user@production-server "tail -n 10000 /var/log/app.log" | python3 main.py
```

## Running Tests
```bash
pytest test_main.py
```
