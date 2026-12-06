from __future__ import annotations

import csv
import json
from decimal import Decimal
from pathlib import Path

import pytest

from main import ReconcileConfig, main, reconcile


def write_csv(path: Path, fieldnames: list[str], rows: list[dict[str, str]]) -> Path:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    return path


def test_clean_reconciliation_cli(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    ledger = write_csv(
        tmp_path / "ledger.csv",
        ["id", "amount", "currency", "status"],
        [
            {"id": "ord_1", "amount": "100.00", "currency": "USD", "status": "paid"},
            {"id": "ord_2", "amount": "50.00", "currency": "USD", "status": "paid"},
            {"id": "ord_3", "amount": "25.00", "currency": "USD", "status": "void"},
        ],
    )
    payout = write_csv(
        tmp_path / "payout.csv",
        ["reference_id", "gross_amount", "fee", "net_amount", "currency"],
        [
            {
                "reference_id": "ord_1",
                "gross_amount": "100.00",
                "fee": "3.20",
                "net_amount": "96.80",
                "currency": "USD",
            },
            {
                "reference_id": "ord_2",
                "gross_amount": "50.00",
                "fee": "1.75",
                "net_amount": "48.25",
                "currency": "USD",
            },
        ],
    )

    exit_code = main(
        [
            "--ledger",
            str(ledger),
            "--payout",
            str(payout),
            "--ignore-status",
            "void",
            "--format",
            "json",
        ]
    )
    captured = capsys.readouterr()
    assert exit_code == 0
    payload = json.loads(captured.out)
    assert payload["clean"] is True
    assert payload["matched_records"] == 2
    assert payload["ledger_total"] == "150.00"
    assert payload["payout_net_total"] == "145.05"


def test_detects_missing_and_amount_mismatch(tmp_path: Path) -> None:
    ledger = write_csv(
        tmp_path / "ledger.csv",
        ["id", "amount", "currency"],
        [
            {"id": "ord_1", "amount": "$100.00", "currency": "USD"},
            {"id": "ord_2", "amount": "40.00", "currency": "USD"},
        ],
    )
    payout = write_csv(
        tmp_path / "payout.csv",
        ["reference_id", "gross_amount", "fee", "net_amount", "currency"],
        [
            {
                "reference_id": "ord_1",
                "gross_amount": "98.00",
                "fee": "3.00",
                "net_amount": "95.00",
                "currency": "USD",
            },
            {
                "reference_id": "ord_3",
                "gross_amount": "15.00",
                "fee": "0.75",
                "net_amount": "14.25",
                "currency": "USD",
            },
        ],
    )

    out_file = tmp_path / "report.md"
    exit_code = main(
        [
            "--ledger",
            str(ledger),
            "--payout",
            str(payout),
            "--format",
            "markdown",
            "--output",
            str(out_file),
        ]
    )
    assert exit_code == 2
    report = out_file.read_text(encoding="utf-8")
    assert "DISCREPANCIES FOUND" in report
    assert "amount_mismatch" in report
    assert "missing_in_payout" in report
    assert "missing_in_ledger" in report


def test_tolerance_and_no_fail_on_diff(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    ledger = write_csv(
        tmp_path / "ledger.csv",
        ["id", "amount"],
        [{"id": "ord_1", "amount": "10.00"}],
    )
    payout = write_csv(
        tmp_path / "payout.csv",
        ["reference_id", "gross_amount"],
        [{"reference_id": "ord_1", "gross_amount": "10.01"}],
    )

    code_within = main(["--ledger", str(ledger), "--payout", str(payout), "--tolerance", "0.01"])
    assert code_within == 0

    code_strict_override = main(
        [
            "--ledger",
            str(ledger),
            "--payout",
            str(payout),
            "--tolerance",
            "0.00",
            "--no-fail-on-diff",
        ]
    )
    capsys.readouterr()
    assert code_strict_override == 0


def test_duplicates_net_math_currency_and_fee_anomaly() -> None:
    ledger_rows = [
        {"id": "dup_1", "amount": "20.00", "currency": "USD"},
        {"id": "dup_1", "amount": "20.00", "currency": "USD"},
        {"id": "ord_bad", "amount": "100.00", "currency": "USD"},
    ]
    payout_rows = [
        {
            "reference_id": "dup_1",
            "gross_amount": "40.00",
            "fee": "1.46",
            "net_amount": "38.54",
            "currency": "USD",
        },
        {
            "reference_id": "ord_bad",
            "gross_amount": "100.00",
            "fee": "5.00",
            "net_amount": "90.00",
            "currency": "EUR",
        },
    ]
    config = ReconcileConfig(
        expected_fee_rate=Decimal("0.029"),
        expected_fee_fixed=Decimal("0.30"),
    )
    summary = reconcile(ledger_rows, payout_rows, config)
    kinds = {d.kind for d in summary.discrepancies}
    assert "duplicate_in_ledger" in kinds
    assert "currency_mismatch" in kinds
    assert "net_math_mismatch" in kinds
    assert "fee_anomaly" in kinds
    assert summary.clean is False


def test_missing_required_column_returns_exit_1(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ledger = write_csv(tmp_path / "ledger.csv", ["order_id", "amount"], [{"order_id": "1", "amount": "10"}])
    payout = write_csv(tmp_path / "payout.csv", ["reference_id", "gross_amount"], [])

    exit_code = main(["--ledger", str(ledger), "--payout", str(payout)])
    captured = capsys.readouterr()
    assert exit_code == 1
    assert "missing required column" in captured.err.lower()


def test_csv_output_format(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    ledger = write_csv(tmp_path / "ledger.csv", ["id", "amount"], [{"id": "a1", "amount": "10.00"}])
    payout = write_csv(tmp_path / "payout.csv", ["reference_id", "gross_amount"], [])

    exit_code = main(["--ledger", str(ledger), "--payout", str(payout), "--format", "csv"])
    captured = capsys.readouterr()
    assert exit_code == 2
    lines = captured.out.strip().splitlines()
    assert lines[0] == "kind,record_id,ledger_amount,payout_amount,delta,details"
    assert "missing_in_payout,a1,10.00,0.00,-10.00" in lines[1]
