"""
Production Log Metric Aggregator
Parses standard log formats (JSON or common log format) to output high-value
operational summaries, latency percentiles, and error breakdowns.
"""

import sys
import json
import re
import argparse
from collections import defaultdict, Counter
from datetime import datetime

# Common Log Format (CLF) Regex: IP - - [Timestamp] "METHOD URL PROTOCOL" Status Size
CLF_REGEX = re.compile(
    r'^(?P<ip>\S+)\s+\S+\s+\S+\s+\[(?P<timestamp>[^\]]+)\]\s+'
    r'"(?P<method>\S+)\s+(?P<url>\S+)\s+(?P<protocol>[^"]+)"\s+'
    r'(?P<status>\d+)\s+(?P<size>\S+)'
)

def parse_line(line):
    line = line.strip()
    if not line:
        return None
    
    # Try JSON first
    if line.startswith('{') and line.endswith('}'):
        try:
            data = json.loads(line)
            return {
                "status": str(data.get("status", data.get("status_code", "200"))),
                "latency": float(data.get("latency", data.get("duration", 0.0))),
                "method": data.get("method", "UNKNOWN"),
                "url": data.get("url", data.get("path", "/"))
            }
        except (json.JSONDecodeError, ValueError):
            pass
            
    # Try Common Log Format
    match = CLF_REGEX.match(line)
    if match:
        d = match.groupdict()
        return {
            "status": d["status"],
            "latency": 0.0,  # CLF usually doesn't include latency
            "method": d["method"],
            "url": d["url"]
        }
    
    return None

def compute_percentiles(values, percentiles=[50, 90, 99]):
    if not values:
        return {p: 0.0 for p in percentiles}
    sorted_vals = sorted(values)
    l = len(sorted_vals)
    res = {}
    for p in percentiles:
        idx = int(l * (p / 100.0))
        idx = min(idx, l - 1)
        res[str(p)] = sorted_vals[idx]
    return res

def analyze_logs(file_obj):
    total_lines = 0
    parsed_lines = 0
    status_counts = Counter()
    method_counts = Counter()
    url_counts = Counter()
    latencies = []
    
    for line in file_obj:
        total_lines += 1
        record = parse_line(line)
        if record:
            parsed_lines += 1
            status_counts[record["status"]] += 1
            method_counts[record["method"]] += 1
            url_counts[record["url"]] += 1
            if record["latency"] > 0:
                latencies.append(record["latency"])
                
    error_count = sum(count for status, count in status_counts.items() if status.startswith('5') or status.startswith('4'))
    error_rate = (error_count / parsed_lines * 100) if parsed_lines > 0 else 0.0
    
    return {
        "total_lines": total_lines,
        "parsed_lines": parsed_lines,
        "error_rate_pct": round(error_rate, 2),
        "status_breakdown": dict(status_counts.most_common(10)),
        "top_urls": dict(url_counts.most_common(10)),
        "top_methods": dict(method_counts.most_common(5)),
        "latency_percentiles_ms": compute_percentiles(latencies, [50, 95, 99])
    }

def main():
    parser = argparse.ArgumentParser(description="Parse and aggregate production logs instantly.")
    parser.add_argument("file", nargs="?", type=argparse.FileType('r'), default=sys.stdin,
                        help="Log file path to analyze (defaults to stdin)")
    parser.add_argument("--json", action="store_true", help="Output results in JSON format")
    args = parser.parse_args()

    try:
        results = analyze_logs(args.file)
    except Exception as e:
        print(f"Error processing logs: {e}", file=sys.stderr)
        sys.exit(1)

    if args.json:
        print(json.dumps(results, indent=2))
    else:
        print("=== LOG METRIC AGGREGATOR REPORT ===")
        print(f"Total Lines Scanned : {results['total_lines']}")
        print(f"Successfully Parsed : {results['parsed_lines']}")
        print(f"Error Rate (4xx/5xx): {results['error_rate_pct']}%")
        print("\n--- Status Code Breakdown ---")
        for status, count in results["status_breakdown"].items():
            print(f"  Status {status}: {count}")
        print("\n--- Latency Percentiles (ms) ---")
        for p, val in results["latency_percentiles_ms"].items():
            print(f"  p{p}: {val}ms")
        print("\n--- Top 5 URLs ---")
        for url, count in list(results["top_urls"].items())[:5]:
            print(f"  {url}: {count} requests")

if __name__ == '__main__':
    main()
