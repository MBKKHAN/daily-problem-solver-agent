"""
Tests for Cloud Cost Anomaly Detector
"""

import io
import pytest
from main import parse_billing_csv


def get_sample_csv():
    return io.StringIO(
        "date,service,cost\n"
        "2026-12-01,AmazonEC2,100.00\n"
        "2026-12-02,AmazonEC2,105.00\n"
        "2026-12-03,AmazonEC2,200.00\n"
        "2026-12-01,AmazonS3,50.00\n"
        "2026-12-02,AmazonS3,52.00\n"
        "2026-12-03,AmazonS3,53.00\n"
    )


def test_parse_billing_csv_detects_spike():
    csv_file = get_sample_csv()
    anomalies = parse_billing_csv(csv_file, threshold_pct=50.0)
    
    assert len(anomalies) == 1
    assert anomalies[0]['service'] == 'AmazonEC2'
    assert anomalies[0]['date'] == '2026-12-03'
    assert anomalies[0]['previous_cost'] == 105.00
    assert anomalies[0]['current_cost'] == 200.00
    assert anomalies[0]['pct_change'] == 90.48


def test_parse_billing_csv_no_spike_with_high_threshold():
    csv_file = get_sample_csv()
    anomalies = parse_billing_csv(csv_file, threshold_pct=200.0)
    assert len(anomalies) == 0


def test_invalid_columns():
    bad_csv = io.StringIO("wrong,columns,here\n1,2,3\n")
    with pytest.raises(ValueError, match="CSV must contain columns"):
        parse_billing_csv(bad_csv, threshold_pct=50.0)
