import csv
import json
from datetime import date
from pathlib import Path

import pytest

import main


def write_csv(path: Path, headers: list[str], rows: list[list[str]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(headers)
        writer.writerows(rows)


def test_audit_detects_orphaned_stale_and_duplicate_without_double_counting(tmp_path: Path) -> None:
    seats_file = tmp_path / "seats.csv"
    dir_file = tmp_path / "directory.csv"

    write_csv(
        seats_file,
        ["Email", "Status", "Last Login", "Plan", "Monthly Cost"],
        [
            ["alice@acme.com", "active", "2026-12-10", "Pro", "$25.00"],
            ["bob@acme.com", "active", "2026-10-01", "Pro", "25"],
            ["carol@acme.com", "active", "never", "Enterprise", "50"],
            ["alice@acme.com", "active", "2026-12-12", "Pro", "25"],
            ["dave@acme.com", "deactivated", "2025-01-01", "Pro", "25"],
        ],
    )

    write_csv(
        dir_file,
        ["work_email", "employment_status", "department"],
        [
            ["alice@acme.com", "active", "Engineering"],
            ["bob@acme.com", "terminated", "Sales"],
        ],
    )

    seats = main.load_seats(seats_file, default_cost=10.0)
    directory = main.load_directory(dir_file)
    report = main.audit_seats(
        seats=seats,
        directory=directory,
        inactive_days=30,
        as_of=date(2026, 12, 16),
    )

    assert report.total_seats_scanned == 5
    assert report.active_seats_scanned == 4
    assert report.flagged_seat_count == 3
    assert report.monthly_recoverable_spend == 100.0
    assert report.annual_recoverable_spend == 1200.0
    assert report.reason_counts == {"ORPHANED": 2, "STALE": 2, "DUPLICATE": 1}

    by_email_rows = {(f.email, f.row_number): f for f in report.findings}
    bob = by_email_rows[("bob@acme.com", 2)]
    assert bob.reasons == ["ORPHANED", "STALE"]
    assert bob.days_inactive == 76
    assert bob.department == "Sales"

    carol = by_email_rows[("carol@acme.com", 3)]
    assert carol.reasons == ["ORPHANED", "STALE"]
    assert carol.days_inactive is None
    assert carol.directory_status == "missing_from_directory"

    dup_alice = by_email_rows[("alice@acme.com", 4)]
    assert dup_alice.reasons == ["DUPLICATE"]


def test_json_inputs_and_default_cost(tmp_path: Path) -> None:
    seats_file = tmp_path / "seats.json"
    seats_file.write_text(
        json.dumps(
            {
                "users": [
                    {
                        "user_email": "stale@acme.com",
                        "state": "active",
                        "last_active_at": "2026-11-01T08:30:00Z",
                        "tier": "Creator",
                    },
                    {
                        "user_email": "healthy@acme.com",
                        "state": "active",
                        "last_active_at": "2026-12-15T12:00:00Z",
                        "tier": "Viewer",
                    },
                ]
            }
        ),
        encoding="utf-8",
    )

    seats = main.load_seats(seats_file, default_cost=15.0)
    report = main.audit_seats(seats, directory=None, inactive_days=30, as_of=date(2026, 12, 16))

    assert report.flagged_seat_count == 1
    assert report.monthly_recoverable_spend == 15.0
    assert report.findings[0].email == "stale@acme.com"
    assert report.findings[0].reasons == ["STALE"]
    assert report.findings[0].days_inactive == 45


def test_cli_outputs_json_csv_and_fail_on_waste(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    seats_file = tmp_path / "seats.csv"
    out_json = tmp_path / "report.json"
    write_csv(
        seats_file,
        ["email", "last_active", "monthly_cost"],
        [["idle@acme.com", "2026-10-01", "40"]],
    )

    exit_code = main.main(
        [
            "--seats",
            str(seats_file),
            "--as-of",
            "2026-12-16",
            "--format",
            "json",
            "--out",
            str(out_json),
            "--fail-on-waste",
        ]
    )
    assert exit_code == 2
    payload = json.loads(out_json.read_text(encoding="utf-8"))
    assert payload["monthly_recoverable_spend"] == 40.0
    assert payload["findings"][0]["email"] == "idle@acme.com"

    csv_code = main.main(
        [
            "--seats",
            str(seats_file),
            "--as-of",
            "2026-12-16",
            "--format",
            "csv",
        ]
    )
    assert csv_code == 0
    captured = capsys.readouterr()
    assert "idle@acme.com" in captured.out
    assert "STALE" in captured.out


def test_cli_returns_zero_when_clean_and_one_on_missing_file(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    seats_file = tmp_path / "clean.csv"
    write_csv(
        seats_file,
        ["email", "last_active", "monthly_cost"],
        [["active@acme.com", "2026-12-15", "20"]],
    )

    clean_code = main.main(
        [
            "--seats",
            str(seats_file),
            "--as-of",
            "2026-12-16",
            "--fail-on-waste",
        ]
    )
    assert clean_code == 0
    assert "No wasteful seats detected." in capsys.readouterr().out

    err_code = main.main(["--seats", str(tmp_path / "missing.csv")])
    assert err_code == 1
    assert "Error:" in capsys.readouterr().err
