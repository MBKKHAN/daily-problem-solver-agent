from __future__ import annotations

import argparse
import csv
import io
import json
import sys
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Iterable


INACTIVE_STATUSES = {
    "inactive",
    "disabled",
    "suspended",
    "terminated",
    "deactivated",
    "deleted",
    "archived",
    "offboarded",
    "false",
    "0",
}

NEVER_VALUES = {"", "never", "none", "null", "n/a", "na", "-"}


@dataclass
class SeatRecord:
    row_number: int
    email: str
    status: str
    last_active: date | None
    plan: str
    monthly_cost: float


@dataclass
class DirectoryRecord:
    email: str
    status: str
    department: str


@dataclass
class Finding:
    email: str
    row_number: int
    plan: str
    monthly_cost: float
    reasons: list[str] = field(default_factory=list)
    days_inactive: int | None = None
    directory_status: str = ""
    department: str = ""


@dataclass
class AuditReport:
    as_of_date: str
    inactive_threshold_days: int
    total_seats_scanned: int
    active_seats_scanned: int
    flagged_seat_count: int
    monthly_recoverable_spend: float
    annual_recoverable_spend: float
    reason_counts: dict[str, int]
    findings: list[Finding]


def normalize_header(header: str) -> str:
    return "_".join(header.strip().lower().replace("-", " ").split())


def normalize_email(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip().lower()


def pick_field(row: dict[str, Any], candidates: Iterable[str], default: Any = "") -> Any:
    for key in candidates:
        if key in row and row[key] is not None and str(row[key]).strip() != "":
            return row[key]
    return default


def parse_date(value: Any) -> date | None:
    if value is None:
        return None
    text = str(value).strip()
    if text.lower() in NEVER_VALUES:
        return None

    if text.endswith("Z"):
        text = text[:-1] + "+00:00"

    try:
        return datetime.fromisoformat(text).date()
    except ValueError:
        pass

    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%m/%d/%Y", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue

    raise ValueError(f"Unrecognized date format: {value!r}")


def parse_cost(value: Any, default_cost: float) -> float:
    if value is None or str(value).strip() == "":
        return round(float(default_cost), 2)
    cleaned = str(value).strip().replace("$", "").replace(",", "")
    try:
        return round(float(cleaned), 2)
    except ValueError as exc:
        raise ValueError(f"Invalid monthly cost value: {value!r}") from exc


def is_active_status(status: str) -> bool:
    normalized = status.strip().lower()
    if not normalized:
        return True
    return normalized not in INACTIVE_STATUSES


def load_raw_records(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        raise FileNotFoundError(f"Input file not found: {path}")

    suffix = path.suffix.lower()
    raw_text = path.read_text(encoding="utf-8-sig")

    if suffix == ".json":
        data = json.loads(raw_text)
        if isinstance(data, dict):
            for key in ("users", "seats", "records", "data", "items"):
                if key in data and isinstance(data[key], list):
                    data = data[key]
                    break
        if not isinstance(data, list):
            raise ValueError(f"JSON file must contain a list of objects: {path}")
        normalized_rows: list[dict[str, Any]] = []
        for item in data:
            if not isinstance(item, dict):
                raise ValueError(f"Each JSON record must be an object: {path}")
            normalized_rows.append({normalize_header(str(k)): v for k, v in item.items()})
        return normalized_rows

    reader = csv.DictReader(io.StringIO(raw_text))
    if reader.fieldnames is None:
        return []
    normalized_rows = []
    for row in reader:
        normalized_rows.append(
            {normalize_header(k): v for k, v in row.items() if k is not None}
        )
    return normalized_rows


def load_seats(path: Path, default_cost: float) -> list[SeatRecord]:
    raw_rows = load_raw_records(path)
    seats: list[SeatRecord] = []
    for idx, row in enumerate(raw_rows, start=1):
        email = normalize_email(
            pick_field(row, ("email", "user_email", "work_email", "member_email", "username"))
        )
        if not email:
            raise ValueError(f"Missing email in seat record #{idx} ({path})")

        status = str(pick_field(row, ("status", "seat_status", "state", "active"), "active")).strip()
        last_active_raw = pick_field(
            row,
            ("last_active", "last_active_at", "last_login", "last_login_at", "last_seen"),
            "",
        )
        last_active = parse_date(last_active_raw)
        plan = str(pick_field(row, ("plan", "tier", "role", "license_type", "seat_type"), "standard")).strip()
        cost_raw = pick_field(row, ("monthly_cost", "cost", "price", "unit_cost", "spend"), "")
        monthly_cost = parse_cost(cost_raw, default_cost)

        seats.append(
            SeatRecord(
                row_number=idx,
                email=email,
                status=status,
                last_active=last_active,
                plan=plan,
                monthly_cost=monthly_cost,
            )
        )
    return seats


def load_directory(path: Path) -> dict[str, DirectoryRecord]:
    raw_rows = load_raw_records(path)
    directory: dict[str, DirectoryRecord] = {}
    for idx, row in enumerate(raw_rows, start=1):
        email = normalize_email(
            pick_field(row, ("email", "user_email", "work_email", "primary_email"))
        )
        if not email:
            raise ValueError(f"Missing email in directory record #{idx} ({path})")
        status = str(pick_field(row, ("status", "employment_status", "state", "active"), "active")).strip()
        department = str(pick_field(row, ("department", "dept", "team", "org"), "")).strip()
        directory[email] = DirectoryRecord(email=email, status=status, department=department)
    return directory


def audit_seats(
    seats: list[SeatRecord],
    directory: dict[str, DirectoryRecord] | None = None,
    inactive_days: int = 30,
    as_of: date | None = None,
) -> AuditReport:
    if inactive_days < 0:
        raise ValueError("inactive_days must be non-negative")

    audit_date = as_of or datetime.now(timezone.utc).date()
    seen_active_emails: set[str] = set()
    findings: list[Finding] = []
    reason_counts = {"ORPHANED": 0, "STALE": 0, "DUPLICATE": 0}
    active_seat_count = 0
    monthly_waste = 0.0

    for seat in seats:
        if not is_active_status(seat.status):
            continue

        active_seat_count += 1
        reasons: list[str] = []
        dir_status = ""
        department = ""
        days_inactive: int | None = None

        if seat.email in seen_active_emails:
            reasons.append("DUPLICATE")
        else:
            seen_active_emails.add(seat.email)

        if directory is not None:
            dir_entry = directory.get(seat.email)
            if dir_entry is None:
                reasons.append("ORPHANED")
                dir_status = "missing_from_directory"
            else:
                dir_status = dir_entry.status
                department = dir_entry.department
                if not is_active_status(dir_entry.status):
                    reasons.append("ORPHANED")

        if seat.last_active is None:
            reasons.append("STALE")
        else:
            delta = (audit_date - seat.last_active).days
            days_inactive = max(delta, 0)
            if delta >= inactive_days:
                reasons.append("STALE")

        if reasons:
            for reason in reasons:
                reason_counts[reason] += 1
            monthly_waste += seat.monthly_cost
            findings.append(
                Finding(
                    email=seat.email,
                    row_number=seat.row_number,
                    plan=seat.plan,
                    monthly_cost=seat.monthly_cost,
                    reasons=reasons,
                    days_inactive=days_inactive,
                    directory_status=dir_status,
                    department=department,
                )
            )

    monthly_waste = round(monthly_waste, 2)
    annual_waste = round(monthly_waste * 12, 2)

    return AuditReport(
        as_of_date=audit_date.isoformat(),
        inactive_threshold_days=inactive_days,
        total_seats_scanned=len(seats),
        active_seats_scanned=active_seat_count,
        flagged_seat_count=len(findings),
        monthly_recoverable_spend=monthly_waste,
        annual_recoverable_spend=annual_waste,
        reason_counts=reason_counts,
        findings=findings,
    )


def format_report_text(report: AuditReport) -> str:
    lines = [
        f"SaaS Seat Audit Report (as of {report.as_of_date})",
        "=" * 56,
        f"Total seat rows scanned   : {report.total_seats_scanned}",
        f"Active seats evaluated    : {report.active_seats_scanned}",
        f"Flagged wasteful seats    : {report.flagged_seat_count}",
        f"Inactivity threshold      : {report.inactive_threshold_days} days",
        f"Monthly recoverable spend : ${report.monthly_recoverable_spend:,.2f}",
        f"Annual recoverable spend  : ${report.annual_recoverable_spend:,.2f}",
        (
            "Breakdown by reason       : "
            f"ORPHANED={report.reason_counts['ORPHANED']}, "
            f"STALE={report.reason_counts['STALE']}, "
            f"DUPLICATE={report.reason_counts['DUPLICATE']}"
        ),
    ]

    if not report.findings:
        lines.append("\nNo wasteful seats detected.")
        return "\n".join(lines) + "\n"

    lines.append("\nFlagged Seats:")
    lines.append("-" * 56)
    for item in report.findings:
        inactive_label = "never" if item.days_inactive is None else f"{item.days_inactive}d"
        reasons_label = ",".join(item.reasons)
        dir_info = f" | dir={item.directory_status}" if item.directory_status else ""
        dept_info = f" | dept={item.department}" if item.department else ""
        lines.append(
            f"[row {item.row_number}] {item.email} | plan={item.plan} | "
            f"${item.monthly_cost:.2f}/mo | inactive={inactive_label} | "
            f"reasons={reasons_label}{dir_info}{dept_info}"
        )
    return "\n".join(lines) + "\n"


def format_report_json(report: AuditReport) -> str:
    payload = asdict(report)
    return json.dumps(payload, indent=2) + "\n"


def format_report_csv(report: AuditReport) -> str:
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(
        [
            "row_number",
            "email",
            "plan",
            "monthly_cost",
            "reasons",
            "days_inactive",
            "directory_status",
            "department",
        ]
    )
    for item in report.findings:
        writer.writerow(
            [
                item.row_number,
                item.email,
                item.plan,
                f"{item.monthly_cost:.2f}",
                ";".join(item.reasons),
                "never" if item.days_inactive is None else item.days_inactive,
                item.directory_status,
                item.department,
            ]
        )
    return output.getvalue()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="saas-seat-auditor",
        description="Detect orphaned, stale, and duplicate SaaS seats and quantify recoverable spend.",
    )
    parser.add_argument(
        "--seats",
        required=True,
        type=Path,
        help="Path to SaaS seat export (.csv or .json)",
    )
    parser.add_argument(
        "--directory",
        type=Path,
        default=None,
        help="Optional path to authoritative HR/IdP directory export (.csv or .json)",
    )
    parser.add_argument(
        "--inactive-days",
        type=int,
        default=30,
        help="Flag seats inactive for at least N days (default: 30)",
    )
    parser.add_argument(
        "--as-of",
        type=str,
        default=None,
        help="Audit reference date (YYYY-MM-DD, default: current UTC date)",
    )
    parser.add_argument(
        "--default-cost",
        type=float,
        default=0.0,
        help="Fallback monthly seat cost if missing in seat export (default: 0.0)",
    )
    parser.add_argument(
        "--format",
        choices=("text", "json", "csv"),
        default="text",
        help="Output format (default: text)",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Optional output file path (defaults to stdout)",
    )
    parser.add_argument(
        "--fail-on-waste",
        action="store_true",
        help="Exit with status code 2 when wasteful seats are found",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        as_of_date = parse_date(args.as_of) if args.as_of else None
        seats = load_seats(args.seats, default_cost=args.default_cost)
        directory = load_directory(args.directory) if args.directory else None
        report = audit_seats(
            seats=seats,
            directory=directory,
            inactive_days=args.inactive_days,
            as_of=as_of_date,
        )
    except (FileNotFoundError, ValueError, json.JSONDecodeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    if args.format == "json":
        rendered = format_report_json(report)
    elif args.format == "csv":
        rendered = format_report_csv(report)
    else:
        rendered = format_report_text(report)

    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(rendered, encoding="utf-8")
    else:
        sys.stdout.write(rendered)

    if args.fail_on_waste and report.flagged_seat_count > 0:
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
