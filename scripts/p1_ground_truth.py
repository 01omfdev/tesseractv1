"""P1-21 — diff the ledger against the hand-review ground truth CSV.

Reads ``eval/golden/facts.csv`` (one row per ledger fact, with the value read
from the filing's printed line or tagged display text) and compares every field
to the live fact table. Mismatches are reported by fact id, as are rows that
appear on only one side; the report is written before the exit code, so a
failure is inspectable. P1-21 is not ticked by this script: the founder's
hand-check is the remaining evidence.
"""

from __future__ import annotations

import argparse
import csv
import io
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from uuid import UUID

from cddw.source_ledger.documents import doc_id_for
from cddw.source_ledger.models import Fact
from cddw.source_ledger.pgstore import PgFactStore

ROOT = Path(__file__).resolve().parents[1]
CSV_PATH = ROOT / "eval" / "golden" / "facts.csv"
OUT = ROOT / "eval" / "reports" / "p1-ground-truth.md"

EXPECTED_FACTS = 50
FIELDS = (
    "fact_id",
    "company",
    "metric_id",
    "period_start",
    "period_end",
    "instant",
    "expected_value",
    "unit",
    "currency",
    "method",
    "evidence_ref",
    "quote",
    "source_sha256",
)
_SHA = re.compile(r"^[0-9a-f]{64}$")
_PAGE = re.compile(r"^p(\d+)$")
COMPANY_ORDER = {"Intuit": 0, "Workday": 1, "Sage": 2}


@dataclass(frozen=True)
class Expected:
    fact_id: UUID
    company: str
    metric_id: str
    period_start: date | None
    period_end: date | None
    instant: date | None
    value: Decimal
    unit: str
    currency: str
    method: str
    evidence_ref: str
    quote: str
    source_sha256: str


@dataclass(frozen=True)
class Difference:
    fact_id: UUID
    field: str
    expected: str
    stored: str


@dataclass(frozen=True)
class DiffResult:
    rows: tuple[Expected, ...]
    compared: int
    ledger_total: int
    differences: tuple[Difference, ...]
    missing_from_csv: tuple[UUID, ...]
    missing_from_ledger: tuple[UUID, ...]
    duplicates: tuple[UUID, ...]
    errors: tuple[str, ...]
    count_issues: tuple[str, ...]

    @property
    def problems(self) -> tuple[str, ...]:
        return (
            *self.errors,
            *self.count_issues,
            *(f"{d.fact_id}: {d.field}" for d in self.differences),
            *(f"{fact_id}: ledger row not in the CSV" for fact_id in self.missing_from_csv),
            *(f"{fact_id}: CSV row not in the ledger" for fact_id in self.missing_from_ledger),
            *(f"{fact_id}: repeated in the CSV" for fact_id in self.duplicates),
        )

    @property
    def ok(self) -> bool:
        return not self.problems


def _optional_date(text: str, field: str, line: int) -> date | None:
    if text.strip() == "":
        return None
    try:
        return date.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"line {line}: {field} is not an ISO date: {text!r}") from exc


def _parse(item: dict[str, str], line: int) -> Expected:
    fact_id = UUID(item["fact_id"])
    method = item["method"].strip()
    if method not in {"table", "text", "xbrl"}:
        raise ValueError(f"line {line}: unknown method {method!r}")
    evidence = item["evidence_ref"].strip()
    if method == "xbrl":
        if not evidence.startswith("ixbrl:"):
            raise ValueError(f"line {line}: an xbrl row needs a locator, not {evidence!r}")
    elif _PAGE.fullmatch(evidence) is None:
        raise ValueError(f"line {line}: a page row needs pNN, not {evidence!r}")
    sha = item["source_sha256"].strip()
    if _SHA.fullmatch(sha) is None:
        raise ValueError(f"line {line}: source_sha256 is not a lowercase sha256")
    try:
        value = Decimal(item["expected_value"].strip())
    except InvalidOperation as exc:
        raise ValueError(f"line {line}: expected_value is not a decimal") from exc
    if not value.is_finite():
        raise ValueError(f"line {line}: expected_value must be finite")
    return Expected(
        fact_id=fact_id,
        company=item["company"].strip(),
        metric_id=item["metric_id"].strip(),
        period_start=_optional_date(item["period_start"], "period_start", line),
        period_end=_optional_date(item["period_end"], "period_end", line),
        instant=_optional_date(item["instant"], "instant", line),
        value=value,
        unit=item["unit"].strip(),
        currency=item["currency"].strip(),
        method=method,
        evidence_ref=evidence,
        quote=item["quote"],
        source_sha256=sha,
    )


def load_csv(path: Path) -> tuple[tuple[Expected, ...], tuple[str, ...], tuple[UUID, ...]]:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        return (), (f"cannot read {path}: {exc}",), ()
    reader = csv.DictReader(io.StringIO(text))
    header = reader.fieldnames or []
    missing = [field for field in FIELDS if field not in header]
    if missing:
        return (), (f"{path.name}: missing columns {', '.join(missing)}",), ()
    rows: list[Expected] = []
    errors: list[str] = []
    seen: set[UUID] = set()
    duplicates: list[UUID] = []
    for line, item in enumerate(reader, start=2):
        try:
            row = _parse(item, line)
        except (ValueError, InvalidOperation) as exc:
            errors.append(str(exc))
            continue
        if row.fact_id in seen:
            duplicates.append(row.fact_id)
        seen.add(row.fact_id)
        rows.append(row)
    return tuple(rows), tuple(errors), tuple(duplicates)


def _iso(value: date | None) -> str:
    return "" if value is None else value.isoformat()


def _differences(row: Expected, fact: Fact) -> tuple[Difference, ...]:
    checks: list[tuple[str, str, str]] = [
        ("metric_id", row.metric_id, fact.metric_id),
        ("value", str(row.value), str(fact.value)),
        ("unit", row.unit, fact.unit.value),
        ("currency", row.currency, fact.currency or ""),
        ("period_start", _iso(row.period_start), _iso(fact.period_start)),
        ("period_end", _iso(row.period_end), _iso(fact.period_end)),
        ("instant", _iso(row.instant), _iso(fact.instant)),
        ("method", row.method, fact.extraction_method.value),
        ("source_doc", str(doc_id_for(row.source_sha256)), str(fact.source_doc_id)),
    ]
    if row.method == "xbrl":
        checks.append(("locator", row.evidence_ref, fact.source_locator or ""))
    else:
        checks.append(("page", row.evidence_ref, f"p{fact.source_page}"))
        checks.append(("quote", row.quote, fact.quote or ""))
    return tuple(
        Difference(row.fact_id, name, expected, stored)
        for name, expected, stored in checks
        if expected != stored
    )


def diff(rows: tuple[Expected, ...], facts: tuple[Fact, ...]) -> DiffResult:
    by_id = {fact.fact_id: fact for fact in facts}
    csv_ids = {row.fact_id for row in rows}
    differences: list[Difference] = []
    compared = 0
    for row in rows:
        fact = by_id.get(row.fact_id)
        if fact is None:
            continue
        compared += 1
        differences.extend(_differences(row, fact))
    missing_from_csv = tuple(str_id for str_id in by_id if str_id not in csv_ids)
    missing_from_ledger = tuple(row.fact_id for row in rows if row.fact_id not in by_id)
    count_issues: list[str] = []
    if len(rows) != EXPECTED_FACTS:
        count_issues.append(f"CSV holds {len(rows)} rows, expected {EXPECTED_FACTS}")
    if len(facts) != EXPECTED_FACTS:
        count_issues.append(f"ledger holds {len(facts)} facts, expected {EXPECTED_FACTS}")
    return DiffResult(
        rows=rows,
        compared=compared,
        ledger_total=len(facts),
        differences=tuple(differences),
        missing_from_csv=tuple(sorted(missing_from_csv, key=str)),
        missing_from_ledger=missing_from_ledger,
        duplicates=(),
        errors=(),
        count_issues=tuple(count_issues),
    )


def _value(value: Decimal) -> str:
    return f"{value:,}"


def _period(row: Expected) -> str:
    if row.instant is not None:
        return row.instant.isoformat()
    return f"{_iso(row.period_start)} to {_iso(row.period_end)}"


def _cell(text: str) -> str:
    return text.replace("|", r"\|")


def _shown(field: str, text: str) -> str:
    if field == "source_doc":
        return f"`{text[:8]}...`"
    return _cell(text)


def render(result: DiffResult) -> str:
    generated = datetime.now(UTC).isoformat()
    mismatched = {difference.fact_id for difference in result.differences}
    lines = [
        "# P1-21 — ground truth check (draft, not hand-checked)",
        "",
        f"Generated {generated} by `scripts/p1_ground_truth.py`. Compared "
        f"`eval/golden/facts.csv` with every row in the live `cddw_dev` fact table.",
        "The connection URL is not recorded. This run wrote no fact, action or journal row.",
        "",
        "> **Status: not hand-checked.** P1-21 stays open until the founder reads the 50 "
        "rows against the filings. This script proves the ledger agrees with the draft "
        "CSV; it does not replace the hand-check.",
        "",
        "## Checks",
        "",
        "| Check | Result |",
        "|---|---|",
        f"| CSV rows | {len(result.rows)} |",
        f"| Ledger facts | {result.ledger_total} |",
        f"| Rows compared | {result.compared} |",
        f"| Field mismatches | {len(result.differences)} |",
        f"| Ledger rows missing from the CSV | {len(result.missing_from_csv)} |",
        f"| CSV rows missing from the ledger | {len(result.missing_from_ledger)} |",
        f"| Repeated CSV ids | {len(result.duplicates)} |",
        f"| Exit | {0 if result.ok else 1} |",
        "",
        "Compared fields: metric, value, unit, currency, period shape, method, page or "
        "locator, document (source sha256 → doc id), and the quote for page facts. The "
        "XBRL `quote` is the tag's displayed text, kept for review and not compared.",
        "",
        "## Mismatches",
        "",
    ]
    if result.differences:
        lines += [
            "| Fact id | Field | CSV expects | Ledger stores |",
            "|---|---|---|---|",
        ]
        for difference in result.differences:
            lines.append(
                f"| `{difference.fact_id}` | {difference.field} | "
                f"{_shown(difference.field, difference.expected)} | "
                f"{_shown(difference.field, difference.stored)} |"
            )
    else:
        lines.append("None.")
    lines += ["", "## Rows on one side only", ""]
    if result.missing_from_csv or result.missing_from_ledger:
        lines += ["| Side | Fact id |", "|---|---|"]
        for fact_id in result.missing_from_csv:
            lines.append(f"| ledger | `{fact_id}` |")
        for fact_id in result.missing_from_ledger:
            lines.append(f"| CSV | `{fact_id}` |")
    else:
        lines.append("None.")
    if result.errors or result.duplicates or result.count_issues:
        lines += ["", "## Input errors", ""]
        lines += [f"- {problem}" for problem in result.problems]

    lines += [
        "",
        "## The 50 rows",
        "",
        "Expected values are in base units, transcribed from the printed statement line or "
        "the tagged display text named by the evidence reference — not copied from the fact "
        "table. Source sha256 is shortened for the table; the CSV has the full value.",
        "",
        "| # | Company | Metric | Period | Expected value | Evidence | Quote "
        "| Source sha256 | Check |",
        "|---:|---|---|---|---:|---|---|---|---|",
    ]
    ordered = sorted(
        result.rows,
        key=lambda row: (
            COMPANY_ORDER.get(row.company, 9),
            row.metric_id,
            _iso(row.period_start) or _iso(row.instant),
            row.method,
        ),
    )
    for number, row in enumerate(ordered, start=1):
        check = "MISMATCH" if row.fact_id in mismatched else "match"
        lines.append(
            f"| {number} | {row.company} | `{row.metric_id}` | {_period(row)} | "
            f"{_value(row.value)} | {_cell(row.evidence_ref)} | {_cell(row.quote)} | "
            f"`{row.source_sha256[:12]}...` | {check} |"
        )
    lines += [
        "",
        "## Limits",
        "",
        "- The CSV's values are transcribed from the filing by the builder of this report; "
        "the founder's hand-check is the independent review P1-21 still needs.",
        "- The diff checks agreement between the stored row and the CSV, not that the "
        "transcription itself is right.",
        "- Page quotes are compared exactly against the normalised page text; XBRL quotes "
        "are the tag's displayed text and are not compared.",
        "",
    ]
    return "\n".join(lines)


def _run(csv_path: Path) -> DiffResult:
    rows, errors, duplicates = load_csv(csv_path)
    facts = PgFactStore().all()
    result = diff(rows, facts)
    if errors or duplicates:
        result = DiffResult(
            rows=result.rows,
            compared=result.compared,
            ledger_total=result.ledger_total,
            differences=result.differences,
            missing_from_csv=result.missing_from_csv,
            missing_from_ledger=result.missing_from_ledger,
            duplicates=duplicates,
            errors=errors,
            count_issues=result.count_issues,
        )
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", type=Path, default=CSV_PATH)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args(argv)

    result = _run(args.csv)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(render(result), encoding="utf-8")
    try:
        target = args.out.relative_to(ROOT).as_posix()
    except ValueError:
        target = args.out.as_posix()
    print(
        f"rows {len(result.rows)} compared {result.compared} "
        f"mismatches {len(result.differences)} "
        f"missing {len(result.missing_from_csv)}/{len(result.missing_from_ledger)} "
        f"-> {target}"
    )
    for problem in result.problems:
        print(f"PROBLEM: {problem}")
    return 0 if result.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
