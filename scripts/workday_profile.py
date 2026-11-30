"""P4-17 — the Workday one-page competitor profile, built from the live ledger.

Every cell value comes from the nine stored facts: the script reads
``PgFactStore.for_engagement``, keeps the filing's nine rows, assembles the page
from them and renders through the T5 writer. The filing is ingested for its
manifest and evidence, but it is not the source of any number. The workbook is
``eval/reports/workday-profile.xlsx``; the read-back report is
``eval/reports/p4-17-workday.md`` and ``.json``. The URL is never printed.
"""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from uuid import UUID

from intuit_source import ROOT, EdgarSource, load_edgar
from openpyxl import load_workbook
from openpyxl.worksheet.worksheet import Worksheet

from cddw.competitor_teardown.profile import CompetitorProfile, ProfileError, build_profile
from cddw.market_pack.one_page import PageBuild, PageError, page_build_from_ledger
from cddw.market_pack.pack import build_pack
from cddw.report_composer.charts import attach_charts
from cddw.report_composer.export_gate import EvidenceDocument, gate_export
from cddw.report_composer.sheet_page import render_page, verify_page
from cddw.source_ledger.enums import Basis, FactStatus
from cddw.source_ledger.models import Fact
from cddw.source_ledger.pgstore import PgFactStore, PgStoreError

DEFAULT_OUT = ROOT / "eval" / "reports" / "workday-profile.xlsx"
OUT_MD = ROOT / "eval" / "reports" / "p4-17-workday.md"
OUT_JSON = ROOT / "eval" / "reports" / "p4-17-workday.json"
COMPANY = "WORKDAY"
EXPECTED_FACTS = 9


def _relative(path: Path) -> str:
    return str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else str(path)


def _cell_citations(workbook: Path, stored: dict[UUID, Fact]) -> tuple[int, int]:
    checked = 0
    resolved = 0
    for row in load_workbook(workbook)["Market"].iter_rows():
        for cell in row:
            if cell.comment is None:
                continue
            for line in cell.comment.text.splitlines():
                if not line.startswith("fact_id: "):
                    continue
                checked += 1
                fact = stored.get(UUID(line.split(":", 1)[1].strip()))
                if fact is not None and fact.status is FactStatus.APPROVED:
                    resolved += 1
    return checked, resolved


def _millions(fact: Fact) -> str:
    value = fact.value / Decimal(1_000_000)
    return f"{value:,.0f}"


def _write_report(
    *,
    run_at: datetime,
    output: Path,
    source: EdgarSource,
    rows: tuple[Fact, ...],
    profile: CompetitorProfile,
    charts: list[str],
    defects: int,
    checked: int,
    resolved: int,
    passed: bool,
) -> None:
    lines = [
        "# P4-17 — the Workday one-page competitor profile, from the live ledger",
        "",
        f"**Run {run_at.isoformat()}** — `{COMPANY}` engagement "
        f"`{source.engagement_id}`; the ledger holds {len(rows)} rows for it and the "
        f"filing's document `{source.manifest.doc_id}` carries all "
        f"{len(profile.facts)}. Every cell value is read from those rows; the filing "
        "provides the manifest and evidence, not a number.",
        "",
        f"- Entity: {profile.entity_name}",
        f"- Source: `{source.filing.name}`, sha256 `{profile.source_sha256}`",
        f"- Registry version: {source.registry.version}",
        f"- Workbook: `{_relative(output)}`",
        "",
        "## Fiscal periods",
        "",
        "| Fiscal year | Period start | Period end |",
        "| --- | --- | --- |",
    ]
    for year, fact in zip(profile.fiscal_years, profile.rows[0].facts, strict=True):
        lines.append(f"| FY{year} | {fact.period_start} | {fact.period_end} |")
    lines += [
        "",
        f"## Cell-bearing facts ({len(profile.facts)})",
        "",
        "| metric | label | Period start | Period end | Value (USD) | Fact id |",
        "| --- | --- | --- | --- | ---: | --- |",
    ]
    for row in profile.rows:
        for fact in row.facts:
            lines.append(
                f"| {row.metric_id} | {row.label} | {fact.period_start} | "
                f"{fact.period_end} | {_millions(fact)} | `{fact.fact_id}` |"
            )
    lines += [
        "",
        "## Render",
        "",
        f"- Charts: {'; '.join(charts)}.",
        f"- Export gate: {defects} defect(s).",
        f"- Per-cell comment resolution: {resolved} / {checked} fact ids resolve to a "
        "stored, approved row.",
        "",
        f"Result: {'passed' if passed else 'failed'}.",
        "",
    ]
    OUT_MD.write_text("\n".join(lines), encoding="utf-8")
    OUT_JSON.write_text(
        json.dumps(
            {
                "run_at": run_at.isoformat(),
                "company": COMPANY,
                "entity_name": profile.entity_name,
                "engagement_id": str(source.engagement_id),
                "document_id": str(profile.source_doc_id),
                "sha256": profile.source_sha256,
                "registry_version": source.registry.version,
                "workbook": _relative(output),
                "ledger_rows": len(rows),
                "fiscal_periods": [
                    {
                        "year": year,
                        "period_start": fact.period_start.isoformat(),
                        "period_end": fact.period_end.isoformat(),
                    }
                    for year, fact in zip(profile.fiscal_years, profile.rows[0].facts, strict=True)
                ],
                "facts": [
                    {
                        "metric_id": row.metric_id,
                        "label": row.label,
                        "period_start": fact.period_start.isoformat(),
                        "period_end": fact.period_end.isoformat(),
                        "value": str(fact.value),
                        "fact_id": str(fact.fact_id),
                    }
                    for row in profile.rows
                    for fact in row.facts
                ],
                "charts": charts,
                "gate_defects": defects,
                "comments": {"resolved": resolved, "checked": checked},
                "result": "passed" if passed else "failed",
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args(argv)

    source = load_edgar(COMPANY)
    try:
        rows = PgFactStore().for_engagement(source.engagement_id)
    except PgStoreError as error:
        print(f"FAIL the live ledger is unavailable: {error.detail}")
        return 2
    if not rows:
        print(
            f"FAIL no facts in the ledger for engagement {source.engagement_id}; "
            "no profile was built"
        )
        return 2
    page_rows = tuple(fact for fact in rows if fact.source_doc_id == source.manifest.doc_id)
    if not page_rows:
        print(
            f"FAIL the ledger holds {len(rows)} row(s) but none from document "
            f"{source.manifest.doc_id}; no profile was built"
        )
        return 2
    try:
        build: PageBuild = page_build_from_ledger(
            page_rows,
            engagement_id=source.engagement_id,
            doc_id=source.manifest.doc_id,
            manifest=source.manifest,
            source_note=source.source_note,
            entity_name=source.entity_name,
            basis=Basis.REPORTED,
            filing=source.filing,
            singles=(),
        )
        profile = build_profile(build)
    except (ProfileError, PageError) as error:
        print(f"FAIL {error}; no profile was built")
        return 2

    pack = build_pack(build)
    charts: list[str] = []

    def attach(sheet: Worksheet) -> None:
        charts.extend(attach_charts(sheet, build, source.registry))

    workbook = render_page(
        build,
        args.out.with_name(f"{args.out.stem}.tmp.xlsx"),
        pack=pack,
        after_write=attach,
    )
    problems = verify_page(workbook, build, pack=pack)
    gate = gate_export(
        workbook,
        build=build,
        ledger=build.facts,
        documents=(EvidenceDocument(manifest=source.manifest, path=source.filing),),
        pack=pack,
    )
    if problems or not gate.ok:
        for problem in problems:
            print(f"FAIL {problem}")
        for defect in gate.defects:
            print(f"FAIL {defect.code.value} {defect.where}: {defect.detail}")
        workbook.unlink(missing_ok=True)
        return 2

    workbook = workbook.replace(args.out)
    checked, resolved = _cell_citations(workbook, {fact.fact_id: fact for fact in rows})
    passed = (
        len(profile.facts) == EXPECTED_FACTS
        and checked == EXPECTED_FACTS
        and resolved == EXPECTED_FACTS
        and gate.ok
    )
    _write_report(
        run_at=datetime.now(UTC),
        output=workbook,
        source=source,
        rows=rows,
        profile=profile,
        charts=charts,
        defects=len(gate.defects),
        checked=checked,
        resolved=resolved,
        passed=passed,
    )
    for row in profile.rows:
        numbers = " -> ".join(_millions(fact) for fact in row.facts)
        print(f"{row.label}: {numbers} USD m")
    print(f"charts: {'; '.join(charts)}")
    print(f"gate: {len(gate.defects)} defects; comments {resolved}/{checked} resolved")
    print(f"wrote {_relative(workbook)} and {OUT_MD.relative_to(ROOT)}")
    return 0 if passed else 2


if __name__ == "__main__":
    raise SystemExit(main())
