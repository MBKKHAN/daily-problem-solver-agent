"""
Cloud Cost Anomaly Detector
Parses cloud billing CSV exports to flag unexpected daily cost surges per service SKU.
"""

import csv
import sys
import argparse
from collections import defaultdict


def parse_billing_csv(lines, threshold_pct):
    """
    Parses CSV lines containing columns: date, service, cost
    Compares consecutive days per service and flags spikes > threshold_pct.
    """
    reader = csv.DictReader(lines)
    # Validate columns
    required_fields = {'date', 'service', 'cost'}
    if not reader.fieldnames or not required_fields.issubset(set(reader.fieldnames)):
        raise ValueError(f"CSV must contain columns: {required_fields}. Found: {reader.fieldnames}")

    # Organize costs by service -> date -> cost
    service_data = defaultdict(lambda: defaultdict(float))
    
    for row in reader:
        date_str = row['date'].strip()
        service = row['service'].strip()
        try:
            cost = float(row['cost'])
        except ValueError:
            continue
        service_data[service][date_str] += cost

    anomalies = []

    for service, dates in service_data.items():
        sorted_dates = sorted(dates.keys())
        for i in range(1, len(sorted_dates)):
            prev_date = sorted_dates[i - 1]
            curr_date = sorted_dates[i]
            
            prev_cost = dates[prev_date]
            curr_cost = dates[curr_date]
            
            if prev_cost <= 0:
                # Avoid division by zero; if previous was 0 and current > 0 with significant value
                if curr_cost > 10.0:
                    anomalies.append({
                        "service": service,
                        "date": curr_date,
                        "previous_cost": prev_cost,
                        "current_cost": curr_cost,
                        "pct_change": 100.0
                    })
                continue

            pct_change = ((curr_cost - prev_cost) / prev_cost) * 100.0
            if pct_change >= threshold_pct:
                anomalies.append({
                    "service": service,
                    "date": curr_date,
                    "previous_cost": round(prev_cost, 2),
                    "current_cost": round(curr_cost, 2),
                    "pct_change": round(pct_change, 2)
                })

    return anomalies


def main():
    parser = argparse.ArgumentParser(description="Detect daily cloud billing anomalies.")
    parser.add_argument("file", help="Path to CSV billing export (date,service,cost)")
    parser.add_argument("--threshold", type=float, default=50.0, help="Percentage increase threshold to flag (default: 50)")
    args = parser.parse_args()

    try:
        with open(args.file, mode='r', encoding='utf-8') as f:
            anomalies = parse_billing_csv(f, args.threshold)
            
        if not anomalies:
            print("No cost anomalies detected.")
            sys.exit(0)

        print(f"Found {len(anomalies)} cost anomalies (threshold >= {args.threshold}%):\n")
        print(f"{'DATE':<12} | {'SERVICE':<25} | {'PREV ($)':<10} | {'CURR ($)':<10} | {'CHANGE (%)':<10}")
        print("-" * 75)
        for anom in anomalies:
            print(f"{anom['date']:<12} | {anom['service']:<25} | {anom['previous_cost']:<10} | {anom['current_cost']:<10} | +{anom['pct_change']}%")
            
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == '__main__':
    main()
