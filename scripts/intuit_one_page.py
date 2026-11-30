"""Build and verify the Intuit one-page Market Pack from the filed 10-K."""

from __future__ import annotations

import argparse
import json
import re
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from zipfile import ZipFile

from intuit_source import D2_MANIFEST, ROOT, EdgarSource, load_intuit
from openpyxl.worksheet.worksheet import Worksheet

from cddw.analysis.calc import Quantity, cagr, percent_change, percent_points, share
from cddw.market_pack.one_page import (
    LEDGER_SINGLES,
    SERIES,
    PageBuild,
    PageError,
    page_build_from_ledger,
)
from cddw.market_pack.pack import build_pack
from cddw.report_composer.annex import AnnexError, render_annex
from cddw.report_composer.charts import attach_charts
from cddw.report_composer.export_gate import EvidenceDocument, ExportRefused, gate_export
from cddw.report_composer.sheet_page import (
    expected_formulas,
    render_page,
    verify_page,
)
from cddw.source_ledger.enums import Basis, Unit
from cddw.source_ledger.models import Fact
from cddw.source_ledger.pgstore import PgFactStore, PgStoreError

DEFAULT_OUT = ROOT / "eval" / "reports" / "intuit-one-page.xlsx"
DEFAULT_ANNEX = ROOT / "eval" / "reports" / "intuit-one-page-annex.docx"
LEDGER_MD = ROOT / "eval" / "reports" / "p4-19-ledger.md"
LEDGER_JSON = ROOT / "eval" / "reports" / "p4-19-ledger.json"
_TIMESTAMP = re.compile(rb"(<dcterms:(?:created|modified)\b[^>]*>)[^<]*")
_LABELS = {metric: label for metric, label, _ in SERIES}
_LABELS.update({metric: label for metric, label, _ in LEDGER_SINGLES})
_LABELS["headcount"] = "Headcount"


def _derived(build) -> list[str]:
    lines: list[str] = []
    revenue, ebit, net = build.series
    for label, item in (("Revenue", revenue), ("Operating income", ebit), ("Net income", net)):
        numbers = " -> ".join(f"{fact.value / Decimal(1_000_000):,.0f}" for fact in item.facts)
        lines.append(f"{label}: {numbers} USD m")
    revenue_values = [
        Quantity(value=fact.value, unit=Unit.CURRENCY, currency="USD") for fact in revenue.facts
    ]
    growth = [percent_change(revenue_values[index], revenue_values[index + 1]) for index in (0, 1)]
    lines.append("Revenue growth: " + ", ".join(f"{item.value:.1f}%" for item in growth))
    rate = percent_points(cagr(revenue_values[0], revenue_values[2], Decimal(2)))
    lines.append(f"Revenue CAGR: {rate.value:.1f}%")
    margins = [
        share(
            Quantity(value=ebit.facts[index].value, unit=Unit.CURRENCY, currency="USD"),
            revenue_values[index],
        )
        for index in range(len(revenue.facts))
    ]
    lines.append("Operating margin: " + ", ".join(f"{item.value:.1f}%" for item in margins))
    net_margins = [
        share(
            Quantity(value=net.facts[index].value, unit=Unit.CURRENCY, currency="USD"),
            revenue_values[index],
        )
        for index in range(len(revenue.facts))
    ]
    lines.append("Net margin: " + ", ".join(f"{item.value:.1f}%" for item in net_margins))
    for single in build.singles:
        fact = single.fact
        lines.append(
            f"{single.label}: {fact.value / Decimal(1_000_000):,.0f} USD m "
            f"in FY{fact.period_end.year}"
        )
    return lines


def _package_state(
    fresh: Path, committed: Path, *, volatile: frozenset[str] = frozenset()
) -> tuple[str, int, tuple[str, ...]]:
    """Compare package members; ``volatile`` parts must match once timestamps are stripped."""
    if not committed.is_file():
        return "absent", 0, ()
    with ZipFile(fresh) as left, ZipFile(committed) as right:
        names = left.namelist()
        if sorted(names) != sorted(right.namelist()):
            return "differs", len(names), ("member list",)
        differing: list[str] = []
        for name in names:
            found, wanted = left.read(name), right.read(name)
            if name in volatile:
                found, wanted = _TIMESTAMP.sub(rb"\1", found), _TIMESTAMP.sub(rb"\1", wanted)
            if found != wanted:
                differing.append(name)
    return ("identical" if not differing else "differs"), len(names), tuple(differing)


def _relative(path: Path) -> str:
    return str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else str(path)


def _ledger_report(
    *,
    run_at: datetime,
    source: EdgarSource,
    rows: tuple[Fact, ...],
    build: PageBuild,
    workbook_state: tuple[str, int, tuple[str, ...]],
    annex_state: tuple[str, int, tuple[str, ...]],
    workbook_target: Path,
    annex_target: Path,
    replaced: bool,
) -> bool:
    page_facts = build.facts
    page_by_metric: dict[str, int] = {}
    for fact in page_facts:
        page_by_metric[fact.metric_id] = page_by_metric.get(fact.metric_id, 0) + 1
    ledger_by_metric: dict[str, int] = {}
    for fact in rows:
        ledger_by_metric[fact.metric_id] = ledger_by_metric.get(fact.metric_id, 0) + 1
    metrics = sorted(ledger_by_metric)
    equal = workbook_state[0] == "identical" and annex_state[0] == "identical"

    lines = [
        "# P4-19 — the one-page pack built from the live ledger",
        "",
        f"**Run {run_at.isoformat()}** — the ledger holds {len(rows)} rows for engagement "
        f"`{source.engagement_id}`; {len(page_facts)} are from the filing's document "
        f"(`{source.manifest.doc_id}`) and only those are assembled. The filing is not "
        "parsed to obtain a number.",
        "",
        f"## Cell-bearing facts ({len(page_facts)})",
        "",
        "| metric | label | period start | period end | value (USD) | fact id |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    labels = {item.metric_id: item.label for item in build.series}
    labels.update({item.fact.metric_id: item.label for item in build.singles})
    for fact in page_facts:
        lines.append(
            f"| {fact.metric_id} | {labels[fact.metric_id]} | {fact.period_start} | "
            f"{fact.period_end} | {fact.value:,} | `{fact.fact_id}` |"
        )
    lines += [
        "",
        f"## Metric groups in the ledger ({len(metrics)})",
        "",
        "| metric | label | ledger rows | on this page |",
        "| --- | --- | --- | --- |",
    ]
    for metric in metrics:
        lines.append(
            f"| {metric} | {_LABELS.get(metric, metric)} | {ledger_by_metric[metric]} | "
            f"{page_by_metric.get(metric, 0)} |"
        )
    lines += [
        "",
        "`headcount` is a page-evidenced fact from the PDF rendition — a different "
        "document, and `SelectedFact` accepts XBRL only — so this XBRL page does not "
        "carry it. It stays in the ledger and in the P1 provenance report.",
        "",
        "## Package-part comparison",
        "",
        f"- Workbook `{_relative(workbook_target)}`: {workbook_state[1]} members, "
        f"**{workbook_state[0]}**"
        + (
            "; `docProps/core.xml` is compared with its "
            "`dcterms:created`/`dcterms:modified` stripped, and every member is then "
            "byte-identical (zip entry write times are headers, not members)"
            if workbook_state[0] == "identical"
            else f"; differing: {', '.join(workbook_state[2]) or 'not comparable'}"
        )
        + ".",
        f"- Annex `{_relative(annex_target)}`: {annex_state[1]} members, "
        f"**{annex_state[0]}**"
        + (f"; differing: {', '.join(annex_state[2])}" if annex_state[2] else "")
        + ".",
        f"- Committed artefacts rewritten by the ledger path: {'yes' if replaced else 'no'}.",
        "",
        f"Result: {'passed' if equal else 'failed'}.",
        "",
    ]
    LEDGER_MD.write_text("\n".join(lines), encoding="utf-8")

    payload = {
        "run_at": run_at.isoformat(),
        "engagement_id": str(source.engagement_id),
        "document_id": str(source.manifest.doc_id),
        "ledger_rows": len(rows),
        "filing_rows": len(page_facts),
        "facts": [
            {
                "metric_id": fact.metric_id,
                "label": labels[fact.metric_id],
                "period_start": fact.period_start.isoformat() if fact.period_start else None,
                "period_end": fact.period_end.isoformat() if fact.period_end else None,
                "value": str(fact.value),
                "fact_id": str(fact.fact_id),
            }
            for fact in page_facts
        ],
        "groups": {
            metric: {
                "label": _LABELS.get(metric, metric),
                "ledger_rows": ledger_by_metric[metric],
                "page_facts": page_by_metric.get(metric, 0),
            }
            for metric in metrics
        },
        "comparison": {
            "workbook": {
                "target": _relative(workbook_target),
                "state": workbook_state[0],
                "parts": workbook_state[1],
                "volatile": ["docProps/core.xml"],
                "timestamps_ignored": ["docProps/core.xml"],
                "differing": list(workbook_state[2]),
            },
            "annex": {
                "target": _relative(annex_target),
                "state": annex_state[0],
                "parts": annex_state[1],
                "differing": list(annex_state[2]),
            },
        },
        "committed_rewritten": replaced,
        "result": "passed" if equal else "failed",
    }
    LEDGER_JSON.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return equal


def _memory_run(source: EdgarSource, args: argparse.Namespace) -> int:
    build = source.build
    manifest = source.manifest

    pack = build_pack(build)
    chart_names: list[str] = []

    def attach(sheet: Worksheet) -> None:
        chart_names.extend(attach_charts(sheet, build, source.registry))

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
        documents=(EvidenceDocument(manifest=manifest, path=source.filing),),
        pack=pack,
    )
    if problems or not gate.ok:
        for problem in problems:
            print(f"FAIL {problem}")
        for defect in gate.defects:
            print(f"FAIL {defect.code.value} {defect.where}: {defect.detail}")
        workbook.unlink(missing_ok=True)
        return 2

    annex_staging = args.annex.with_suffix(".tmp.docx")
    try:
        annex = render_annex(
            build,
            annex_staging,
            workbook=workbook,
            ledger=build.facts,
            documents=(EvidenceDocument(manifest=manifest, path=source.filing),),
            registry=source.registry,
            pack=pack,
        )
    except ExportRefused as error:
        for defect in error.defects:
            print(f"FAIL annex {defect.code.value} {defect.where}: {defect.detail}")
        workbook.unlink(missing_ok=True)
        annex_staging.unlink(missing_ok=True)
        return 2
    except AnnexError as error:
        print(f"FAIL annex: {error}")
        workbook.unlink(missing_ok=True)
        annex_staging.unlink(missing_ok=True)
        return 2

    workbook = workbook.replace(args.out)
    annex = annex.replace(args.annex)

    for line in _derived(build):
        print(line)
    target = workbook.relative_to(ROOT) if workbook.is_relative_to(ROOT) else workbook
    annex_target = annex.relative_to(ROOT) if annex.is_relative_to(ROOT) else annex
    formulas = len(expected_formulas(len(build.periods)))
    print(
        f"verified: {len(build.facts)} cited inputs, {len(pack.statements)} statements, "
        f"{len(build.facts)} source rows, {formulas} formulas -> {target}"
    )
    print(f"charts: {'; '.join(chart_names)}")
    print(f"gate: passed, {len(gate.defects)} defects")
    definitions = len({fact.metric_id for fact in build.facts})
    print(
        f"annex: source list, methodology note, {definitions} registry definitions "
        f"-> {annex_target}"
    )
    return 0


def _ledger_run(source: EdgarSource, args: argparse.Namespace) -> int:
    try:
        rows = PgFactStore().for_engagement(source.engagement_id)
    except PgStoreError as error:
        print(f"FAIL the live ledger is unavailable: {error.detail}")
        return 2
    if not rows:
        print(
            f"FAIL no facts in the ledger for engagement {source.engagement_id}; no page was built"
        )
        return 2
    page_rows = tuple(fact for fact in rows if fact.source_doc_id == source.manifest.doc_id)
    if not page_rows:
        print(
            f"FAIL the ledger holds {len(rows)} row(s) but none from document "
            f"{source.manifest.doc_id}; no page was built"
        )
        return 2
    try:
        build = page_build_from_ledger(
            page_rows,
            engagement_id=source.engagement_id,
            doc_id=source.manifest.doc_id,
            manifest=source.manifest,
            source_note=source.source_note,
            entity_name=source.entity_name,
            basis=Basis.REPORTED,
            filing=source.filing,
        )
    except PageError as error:
        print(f"FAIL {error}; no page was built")
        return 2

    pack = build_pack(build)
    chart_names: list[str] = []

    def attach(sheet: Worksheet) -> None:
        chart_names.extend(attach_charts(sheet, build, source.registry))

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

    annex_staging = args.annex.with_suffix(".tmp.docx")
    try:
        annex = render_annex(
            build,
            annex_staging,
            workbook=workbook,
            ledger=build.facts,
            documents=(EvidenceDocument(manifest=source.manifest, path=source.filing),),
            registry=source.registry,
            pack=pack,
        )
    except ExportRefused as error:
        for defect in error.defects:
            print(f"FAIL annex {defect.code.value} {defect.where}: {defect.detail}")
        workbook.unlink(missing_ok=True)
        annex_staging.unlink(missing_ok=True)
        return 2
    except AnnexError as error:
        print(f"FAIL annex: {error}")
        workbook.unlink(missing_ok=True)
        annex_staging.unlink(missing_ok=True)
        return 2

    workbook_state = _package_state(workbook, args.out, volatile=frozenset({"docProps/core.xml"}))
    annex_state = _package_state(annex, args.annex)
    equal = _ledger_report(
        run_at=datetime.now(UTC),
        source=source,
        rows=rows,
        build=build,
        workbook_state=workbook_state,
        annex_state=annex_state,
        workbook_target=args.out,
        annex_target=args.annex,
        replaced=workbook_state[0] == "identical" and annex_state[0] == "identical",
    )
    if not equal:
        for label, state in (("workbook", workbook_state), ("annex", annex_state)):
            print(f"FAIL {label} {state[0]}: {', '.join(state[2]) or 'missing target'}")
        workbook.unlink(missing_ok=True)
        annex.unlink(missing_ok=True)
        print(f"report: {LEDGER_MD.relative_to(ROOT)} (committed artefacts left untouched)")
        return 2

    workbook = workbook.replace(args.out)
    annex = annex.replace(args.annex)

    for line in _derived(build):
        print(line)
    print(
        f"ledger: {len(rows)} rows, {len(page_rows)} from the filing; "
        f"package workbook {workbook_state[0]} except docProps/core.xml, "
        f"annex {annex_state[0]}"
    )
    print(f"charts: {'; '.join(chart_names)}")
    print(f"gate: passed, {len(gate.defects)} defects")
    print(f"committed: {_relative(args.out)} and {_relative(args.annex)} rewritten by the ledger")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--d2", type=Path, default=D2_MANIFEST)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--annex", type=Path, default=DEFAULT_ANNEX)
    parser.add_argument("--ledger", choices=("memory", "postgres"), default="memory")
    args = parser.parse_args(argv)

    source = load_intuit(args.d2)
    if args.ledger == "postgres":
        return _ledger_run(source, args)
    return _memory_run(source, args)


if __name__ == "__main__":
    raise SystemExit(main())
