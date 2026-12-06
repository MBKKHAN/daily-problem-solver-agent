from __future__ import annotations

import argparse
import csv
import io
import json
import sys
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any


@dataclass
class ReconcileConfig:
    ledger_id_col: str = "id"
    ledger_amount_col: str = "amount"
    ledger_currency_col: str | None = "currency"
    payout_id_col: str = "reference_id"
    payout_gross_col: str = "gross_amount"
    payout_fee_col: str | None = "fee"
    payout_net_col: str | None = "net_amount"
    payout_currency_col: str | None = "currency"
    tolerance: Decimal = Decimal("0.01")
    expected_fee_rate: Decimal | None = None
    expected_fee_fixed: Decimal = Decimal("0.00")
    ignore_statuses: set[str] = field(default_factory=set)
    ledger_status_col: str | None = "status"


@dataclass
class Discrepancy:
    kind: str
    record_id: str
    details: str
    ledger_amount: str | None = None
    payout_amount: str | None = None
    delta: str | None = None


@dataclass
class ReconcileSummary:
    ledger_records: int
    payout_records: int
    matched_records: int
    discrepancy_count: int
    ledger_total: str
    payout_gross_total: str
    payout_fee_total: str
    payout_net_total: str
    net_variance: str
    clean: bool
    discrepancies: list[Discrepancy]


def parse_decimal(raw: Any, field_name: str, row_num: int) -> Decimal:
    if raw is None:
        raise ValueError(f"Row {row_num}: missing value for '{field_name}'")
    cleaned = str(raw).strip().replace("$", "").replace(",", "")
    if not cleaned:
        raise ValueError(f"Row {row_num}: empty numeric value for '{field_name}'")
    try:
        return Decimal(cleaned)
    except InvalidOperation as exc:
        raise ValueError(
            f"Row {row_num}: invalid decimal '{raw}' in column '{field_name}'"
        ) from exc


def load_csv(path: Path, required_cols: list[str]) -> list[dict[str, str]]:
    if not path.exists():
        raise FileNotFoundError(f"CSV file not found: {path}")
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            raise ValueError(f"CSV file is empty or missing header row: {path}")
        headers = {h.strip() for h in reader.fieldnames if h is not None}
        missing = [col for col in required_cols if col not in headers]
        if missing:
            raise ValueError(
                f"CSV '{path}' missing required column(s): {', '.join(missing)}. "
                f"Found: {', '.join(sorted(headers))}"
            )
        rows: list[dict[str, str]] = []
        for raw_row in reader:
            normalized = {
                (k.strip() if k is not None else ""): (v.strip() if v is not None else "")
                for k, v in raw_row.items()
            }
            if any(normalized.values()):
                rows.append(normalized)
        return rows


def reconcile(
    ledger_rows: list[dict[str, str]],
    payout_rows: list[dict[str, str]],
    config: ReconcileConfig,
) -> ReconcileSummary:
    discrepancies: list[Discrepancy] = []

    ledger_by_id: dict[str, list[tuple[int, dict[str, str], Decimal]]] = defaultdict(list)
    ledger_total = Decimal("0.00")
    filtered_ledger_count = 0

    for idx, row in enumerate(ledger_rows, start=2):
        if config.ledger_status_col and config.ledger_status_col in row:
            status_val = row[config.ledger_status_col].strip().lower()
            if status_val in config.ignore_statuses:
                continue
        rec_id = row.get(config.ledger_id_col, "").strip()
        if not rec_id:
            raise ValueError(f"Ledger row {idx}: empty ID in column '{config.ledger_id_col}'")
        amount = parse_decimal(row.get(config.ledger_amount_col), config.ledger_amount_col, idx)
        ledger_by_id[rec_id].append((idx, row, amount))
        ledger_total += amount
        filtered_ledger_count += 1

    payout_by_id: dict[str, list[tuple[int, dict[str, str], Decimal, Decimal, Decimal | None]]] = (
        defaultdict(list)
    )
    payout_gross_total = Decimal("0.00")
    payout_fee_total = Decimal("0.00")
    payout_net_total = Decimal("0.00")

    for idx, row in enumerate(payout_rows, start=2):
        rec_id = row.get(config.payout_id_col, "").strip()
        if not rec_id:
            raise ValueError(f"Payout row {idx}: empty ID in column '{config.payout_id_col}'")
        gross = parse_decimal(row.get(config.payout_gross_col), config.payout_gross_col, idx)
        fee = Decimal("0.00")
        if config.payout_fee_col and config.payout_fee_col in row and row[config.payout_fee_col] != "":
            fee = parse_decimal(row.get(config.payout_fee_col), config.payout_fee_col, idx)
        net: Decimal | None = None
        if config.payout_net_col and config.payout_net_col in row and row[config.payout_net_col] != "":
            net = parse_decimal(row.get(config.payout_net_col), config.payout_net_col, idx)
            payout_net_total += net
        else:
            payout_net_total += gross - fee

        payout_gross_total += gross
        payout_fee_total += fee
        payout_by_id[rec_id].append((idx, row, gross, fee, net))

    for rec_id, entries in ledger_by_id.items():
        if len(entries) > 1:
            total_dup = sum((e[2] for e in entries), Decimal("0.00"))
            discrepancies.append(
                Discrepancy(
                    kind="duplicate_in_ledger",
                    record_id=rec_id,
                    details=f"Found {len(entries)} ledger rows for ID '{rec_id}'",
                    ledger_amount=f"{total_dup:.2f}",
                )
            )

    for rec_id, entries in payout_by_id.items():
        if len(entries) > 1:
            total_dup = sum((e[2] for e in entries), Decimal("0.00"))
            discrepancies.append(
                Discrepancy(
                    kind="duplicate_in_payout",
                    record_id=rec_id,
                    details=f"Found {len(entries)} payout rows for ID '{rec_id}'",
                    payout_amount=f"{total_dup:.2f}",
                )
            )

    matched_records = 0
    all_ids = sorted(set(ledger_by_id.keys()) | set(payout_by_id.keys()))

    for rec_id in all_ids:
        l_entries = ledger_by_id.get(rec_id, [])
        p_entries = payout_by_id.get(rec_id, [])

        if l_entries and not p_entries:
            l_sum = sum((e[2] for e in l_entries), Decimal("0.00"))
            discrepancies.append(
                Discrepancy(
                    kind="missing_in_payout",
                    record_id=rec_id,
                    details="Present in internal ledger but missing from payout CSV",
                    ledger_amount=f"{l_sum:.2f}",
                    payout_amount="0.00",
                    delta=f"{-l_sum:.2f}",
                )
            )
            continue

        if p_entries and not l_entries:
            p_sum = sum((e[2] for e in p_entries), Decimal("0.00"))
            discrepancies.append(
                Discrepancy(
                    kind="missing_in_ledger",
                    record_id=rec_id,
                    details="Present in payout CSV but missing from internal ledger",
                    ledger_amount="0.00",
                    payout_amount=f"{p_sum:.2f}",
                    delta=f"{p_sum:.2f}",
                )
            )
            continue

        l_row = l_entries[0][1]
        l_amount = sum((e[2] for e in l_entries), Decimal("0.00"))
        p_row = p_entries[0][1]
        p_gross = sum((e[2] for e in p_entries), Decimal("0.00"))
        p_fee = sum((e[3] for e in p_entries), Decimal("0.00"))
        has_issue = False

        delta = p_gross - l_amount
        if abs(delta) > config.tolerance:
            has_issue = True
            discrepancies.append(
                Discrepancy(
                    kind="amount_mismatch",
                    record_id=rec_id,
                    details=(
                        f"Ledger amount ({l_amount:.2f}) differs from payout gross "
                        f"({p_gross:.2f}) beyond tolerance ({config.tolerance:.2f})"
                    ),
                    ledger_amount=f"{l_amount:.2f}",
                    payout_amount=f"{p_gross:.2f}",
                    delta=f"{delta:.2f}",
                )
            )

        if (
            config.ledger_currency_col
            and config.payout_currency_col
            and config.ledger_currency_col in l_row
            and config.payout_currency_col in p_row
        ):
            l_cur = l_row[config.ledger_currency_col].upper()
            p_cur = p_row[config.payout_currency_col].upper()
            if l_cur and p_cur and l_cur != p_cur:
                has_issue = True
                discrepancies.append(
                    Discrepancy(
                        kind="currency_mismatch",
                        record_id=rec_id,
                        details=f"Currency mismatch: ledger='{l_cur}', payout='{p_cur}'",
                    )
                )

        for row_idx, _, gross, fee, net in p_entries:
            if net is not None:
                expected_net = gross - fee
                net_diff = net - expected_net
                if abs(net_diff) > config.tolerance:
                    has_issue = True
                    discrepancies.append(
                        Discrepancy(
                            kind="net_math_mismatch",
                            record_id=rec_id,
                            details=(
                                f"Row {row_idx}: gross ({gross:.2f}) - fee ({fee:.2f}) = "
                                f"{expected_net:.2f}, but net_amount is {net:.2f}"
                            ),
                            payout_amount=f"{net:.2f}",
                            delta=f"{net_diff:.2f}",
                        )
                    )

        if config.expected_fee_rate is not None:
            expected_fee = (p_gross * config.expected_fee_rate) + config.expected_fee_fixed
            fee_diff = p_fee - expected_fee
            if abs(fee_diff) > config.tolerance:
                has_issue = True
                discrepancies.append(
                    Discrepancy(
                        kind="fee_anomaly",
                        record_id=rec_id,
                        details=(
                            f"Actual fee ({p_fee:.2f}) deviates from expected "
                            f"({expected_fee:.2f} at rate {config.expected_fee_rate} + "
                            f"{config.expected_fee_fixed:.2f})"
                        ),
                        payout_amount=f"{p_fee:.2f}",
                        delta=f"{fee_diff:.2f}",
                    )
                )

        if len(l_entries) == 1 and len(p_entries) == 1 and not has_issue:
            matched_records += 1

    net_variance = payout_gross_total - ledger_total
    return ReconcileSummary(
        ledger_records=filtered_ledger_count,
        payout_records=len(payout_rows),
        matched_records=matched_records,
        discrepancy_count=len(discrepancies),
        ledger_total=f"{ledger_total:.2f}",
        payout_gross_total=f"{payout_gross_total:.2f}",
        payout_fee_total=f"{payout_fee_total:.2f}",
        payout_net_total=f"{payout_net_total:.2f}",
        net_variance=f"{net_variance:.2f}",
        clean=len(discrepancies) == 0,
        discrepancies=discrepancies,
    )


def format_report(summary: ReconcileSummary, fmt: str) -> str:
    if fmt == "json":
        return json.dumps(asdict(summary), indent=2)

    if fmt == "csv":
        buf = io.StringIO()
        writer = csv.DictWriter(
            buf,
            fieldnames=["kind", "record_id", "ledger_amount", "payout_amount", "delta", "details"],
        )
        writer.writeheader()
        for item in summary.discrepancies:
            writer.writerow(asdict(item))
        return buf.getvalue()

    if fmt == "markdown":
        status_badge = "CLEAN" if summary.clean else "DISCREPANCIES FOUND"
        lines = [
            f"# Payout Reconciliation Report ({status_badge})",
            "",
            f"- **Ledger records:** {summary.ledger_records}",
            f"- **Payout records:** {summary.payout_records}",
            f"- **Matched records:** {summary.matched_records}",
            f"- **Discrepancies:** {summary.discrepancy_count}",
            f"- **Ledger total:** {summary.ledger_total}",
            f"- **Payout gross total:** {summary.payout_gross_total}",
            f"- **Payout fee total:** {summary.payout_fee_total}",
            f"- **Payout net total:** {summary.payout_net_total}",
            f"- **Gross variance (payout - ledger):** {summary.net_variance}",
        ]
        if summary.discrepancies:
            lines.extend(
                [
                    "",
                    "## Discrepancies",
                    "",
                    "| Kind | Record ID | Ledger | Payout | Delta | Details |",
                    "| --- | --- | --- | --- | --- | --- |",
                ]
            )
            for d in summary.discrepancies:
                lines.append(
                    f"| {d.kind} | {d.record_id} | {d.ledger_amount or '-'} | "
                    f"{d.payout_amount or '-'} | {d.delta or '-'} | {d.details} |"
                )
        return "\n".join(lines) + "\n"

    status_label = "CLEAN" if summary.clean else "DISCREPANCIES FOUND"
    lines = [
        f"Payout Reconciliation Summary [{status_label}]",
        "=" * 48,
        f"Ledger records     : {summary.ledger_records}",
        f"Payout records     : {summary.payout_records}",
        f"Matched records    : {summary.matched_records}",
        f"Discrepancies      : {summary.discrepancy_count}",
        f"Ledger total       : {summary.ledger_total}",
        f"Payout gross total : {summary.payout_gross_total}",
        f"Payout fee total   : {summary.payout_fee_total}",
        f"Payout net total   : {summary.payout_net_total}",
        f"Gross variance     : {summary.net_variance}",
    ]
    if summary.discrepancies:
        lines.append("\nDiscrepancies:")
        for d in summary.discrepancies:
            lines.append(f"- [{d.kind}] {d.record_id}: {d.details}")
    return "\n".join(lines) + "\n"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="csv-payout-reconciler",
        description="Reconcile an internal ledger CSV against a payment processor payout CSV.",
    )
    parser.add_argument("--ledger", required=True, type=Path, help="Path to internal ledger CSV")
    parser.add_argument("--payout", required=True, type=Path, help="Path to processor payout CSV")
    parser.add_argument("--ledger-id-col", default="id", help="Ledger ID column name (default: id)")
    parser.add_argument(
        "--ledger-amount-col", default="amount", help="Ledger amount column name (default: amount)"
    )
    parser.add_argument(
        "--ledger-currency-col",
        default="currency",
        help="Ledger currency column name (default: currency)",
    )
    parser.add_argument(
        "--ledger-status-col",
        default="status",
        help="Ledger status column name (default: status)",
    )
    parser.add_argument(
        "--ignore-status",
        action="append",
        default=[],
        help="Ledger status value to ignore (repeatable, e.g. --ignore-status void)",
    )
    parser.add_argument(
        "--payout-id-col",
        default="reference_id",
        help="Payout reference ID column name (default: reference_id)",
    )
    parser.add_argument(
        "--payout-gross-col",
        default="gross_amount",
        help="Payout gross amount column name (default: gross_amount)",
    )
    parser.add_argument(
        "--payout-fee-col", default="fee", help="Payout fee column name (default: fee)"
    )
    parser.add_argument(
        "--payout-net-col",
        default="net_amount",
        help="Payout net amount column name (default: net_amount)",
    )
    parser.add_argument(
        "--payout-currency-col",
        default="currency",
        help="Payout currency column name (default: currency)",
    )
    parser.add_argument(
        "--tolerance",
        default="0.01",
        help="Allowed absolute cent tolerance for amount/fee checks (default: 0.01)",
    )
    parser.add_argument(
        "--fee-rate",
        default=None,
        help="Optional expected percentage fee rate as decimal (e.g. 0.029 for 2.9%%)",
    )
    parser.add_argument(
        "--fee-fixed",
        default="0.00",
        help="Optional fixed per-transaction fee (e.g. 0.30, default: 0.00)",
    )
    parser.add_argument(
        "--format",
        choices=["text", "markdown", "json", "csv"],
        default="text",
        help="Report output format (default: text)",
    )
    parser.add_argument("--output", type=Path, default=None, help="Optional output file path")
    parser.add_argument(
        "--no-fail-on-diff",
        action="store_true",
        help="Return exit code 0 even when discrepancies are found",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        tolerance = Decimal(args.tolerance)
        fee_rate = Decimal(args.fee_rate) if args.fee_rate is not None else None
        fee_fixed = Decimal(args.fee_fixed)
    except InvalidOperation as exc:
        print(f"Configuration error: invalid numeric argument ({exc})", file=sys.stderr)
        return 1

    config = ReconcileConfig(
        ledger_id_col=args.ledger_id_col,
        ledger_amount_col=args.ledger_amount_col,
        ledger_currency_col=args.ledger_currency_col,
        ledger_status_col=args.ledger_status_col,
        ignore_statuses={s.strip().lower() for s in args.ignore_status if s.strip()},
        payout_id_col=args.payout_id_col,
        payout_gross_col=args.payout_gross_col,
        payout_fee_col=args.payout_fee_col,
        payout_net_col=args.payout_net_col,
        payout_currency_col=args.payout_currency_col,
        tolerance=tolerance,
        expected_fee_rate=fee_rate,
        expected_fee_fixed=fee_fixed,
    )

    try:
        ledger_rows = load_csv(args.ledger, [config.ledger_id_col, config.ledger_amount_col])
        payout_rows = load_csv(args.payout, [config.payout_id_col, config.payout_gross_col])
        summary = reconcile(ledger_rows, payout_rows, config)
    except (FileNotFoundError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    rendered = format_report(summary, args.format)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered, encoding="utf-8")
    else:
        print(rendered, end="")

    if not summary.clean and not args.no_fail_on_diff:
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
