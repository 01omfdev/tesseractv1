"""P4-19 — the Market Pack workbook for each demo company, built from the ledger.

One command reads the live fact table per engagement and writes three
workbooks plus ``eval/reports/market-pack.md``.  The build itself lives in
``cddw.market_pack.run.build_run``; this file keeps the CLI and the report.

Every cited cell carries its fact id and, for a page fact, the page and quote;
the gate re-verifies each against the ledger, the document hash and the saved
page index. This run writes no fact, action or journal row. The URL is never
printed.
"""

from __future__ import annotations

from datetime import UTC, datetime

from cddw.market_pack.run import (
    NO_REVENUE,
    OUT_DIR,
    SAGE_ENGAGEMENT,
    CompanyRun,
    build_run,
    facts_digest,
    load_edgar,
    relative_to_root,
)
from cddw.report_composer.export_gate import GateCode
from cddw.source_ledger.pgstore import PgFactStore, PgStoreError

REPORT = OUT_DIR / "market-pack.md"


def _render(
    *,
    run_at: datetime,
    facts_read: int,
    digest: str,
    runs: tuple[CompanyRun, ...],
) -> None:
    codes = ", ".join(code.value for code in GateCode)
    lines = [
        "# P4-19 — the three Market Pack workbooks, built from the live ledger",
        "",
        f"**Run {run_at.isoformat()}.** Three engagements were read from the fact table; "
        f"{facts_read} rows in total. Every figure in every workbook is read from those "
        "rows. The run wrote no fact, action or journal row. The connection URL is not "
        "recorded.",
        "",
        f"**Input fingerprint** (sha256 over the sorted `fact_id|value` lines): `{digest}`",
        "",
        "## Workbooks",
        "",
        "| Company | Workbook | Kind | Ledger rows | Facts cited | Sections | "
        "Statements | Result |",
        "| --- | --- | --- | ---: | ---: | ---: | ---: | --- |",
    ]
    for run in runs:
        state = "passed" if run.passed else "FAILED"
        lines.append(
            f"| {run.name} | `{relative_to_root(run.workbook)}` | {run.kind} | "
            f"{run.ledger_rows} | {run.facts_cited} | {len(run.sections)} | "
            f"{run.statements} | {state} |"
        )
    for run in runs:
        lines += [
            "",
            f"## {run.name}",
            "",
            f"- Kind: {run.kind}.",
            f"- Sections built: {', '.join(run.sections) if run.sections else 'none'}.",
            f"- Facts cited: {run.facts_cited} of {run.ledger_rows} ledger rows for the "
            "engagement.",
            f"- Statements: {run.statements}.",
        ]
        if run.charts:
            lines.append(f"- Charts: {'; '.join(run.charts)}.")
        if run.kind == "partial":
            lines += [
                f"- {NO_REVENUE}.",
                "- No growth, margin or CAGR is shown: none of those ratios has both operands "
                "stored for this engagement.",
            ]
        if run.error is not None:
            lines.append(f"- Refused: {run.error}.")
        else:
            lines.append(f"- Gate: {len(run.gate_defects)} defect(s).")
            lines.append(f"- Read-back verifier: {len(run.verify_problems)} discrepancy(ies).")
            for defect in run.gate_defects:
                lines.append(f"  - gate: {defect}")
            for problem in run.verify_problems:
                lines.append(f"  - verify: {problem}")
    lines += [
        "",
        "## Gate codes",
        "",
        f"The export gate applied all {len(GateCode)} codes: {codes}.",
        "",
        "For the two full packs each input cell's fact id is checked against the ledger, "
        "the comment's id against the cell, the cell against the fact in millions, every "
        "_Source_Ledger row against the fact and its manifest, the document hash against "
        "the file, and every `ixbrl:` locator against the parsed filing. For the Sage "
        "partial pack the same checks apply, and a page fact is verified by its quote and "
        "bbox on the saved page index instead of an XBRL locator.",
        "",
        "## Boundaries",
        "",
        "- The workbooks carry filed figures only; the derived rows on the full packs are "
        "live formulas, so Excel has not recalculated them for this run.",
        "- The Sage pack is partial by construction: it states on its face that no revenue "
        "fact is stored, and it owns no revenue row.",
        "- A green gate proves the citations match the stored facts and the hashed "
        "documents. It does not prove a filing is correct.",
        "",
    ]
    REPORT.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    store = PgFactStore()
    intuit = load_edgar("INTUIT")
    workday = load_edgar("WORKDAY")
    try:
        intuit_rows = store.for_engagement(intuit.engagement_id)
        workday_rows = store.for_engagement(workday.engagement_id)
        sage_rows = store.for_engagement(SAGE_ENGAGEMENT)
    except PgStoreError as error:
        print(f"FAIL the live ledger is unavailable: {error.detail}")
        return 2

    runs = [build_run("INTUIT"), build_run("WORKDAY"), build_run("SAGE")]
    read = intuit_rows + workday_rows + sage_rows
    _render(
        run_at=datetime.now(UTC),
        facts_read=len(read),
        digest=facts_digest(read),
        runs=tuple(runs),
    )
    for run in runs:
        state = "passed" if run.passed else "FAILED"
        print(
            f"{run.name}: {state}; {run.facts_cited} facts, {len(run.sections)} sections, "
            f"{len(run.gate_defects)} gate defect(s), {len(run.verify_problems)} verify "
            f"discrepancy(ies) -> {relative_to_root(run.workbook)}"
        )
        if run.error is not None:
            print(f"  refused: {run.error}")
        for defect in run.gate_defects:
            print(f"  gate: {defect}")
        for problem in run.verify_problems:
            print(f"  verify: {problem}")
    print(f"report: {relative_to_root(REPORT)}")
    return 0 if all(run.passed for run in runs) else 1


if __name__ == "__main__":
    raise SystemExit(main())
