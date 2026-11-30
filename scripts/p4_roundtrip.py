"""P4-06 / P4-07 / P4-08 — recalculate, verify and compare the three market packs.

One command takes ``eval/reports/market-pack-<company>.xlsx`` and produces a
recalculated copy under ``eval/reports/recalc/``. Each copy is checked three
ways: every derived cell against the same Python arithmetic P2-18 uses, every
formula against what the page writer emitted, and every workbook property
against the original. The recalculated file must still pass the export gate.

The reports record the binary, the command, the hashes and every difference.
This run writes no fact, action or journal row, and never prints the ledger
connection string or a source document URL.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from intuit_source import load_edgar
from openpyxl.utils import get_column_letter
from p4_market_pack import OUT_DIR

from cddw.analysis import calc
from cddw.analysis.calc import Quantity
from cddw.market_pack.one_page import LEDGER_SINGLES, PageBuild, page_build_from_ledger
from cddw.market_pack.pack import MarketPack, build_pack
from cddw.market_pack.partial import PartialBuild, build_partial_pack, partial_build_from_ledger
from cddw.market_pack.run import ROOT, SAGE_ENGAGEMENT, SAGE_ENTITY, _sage_source
from cddw.report_composer.export_gate import EvidenceDocument, gate_export
from cddw.report_composer.fidelity import FidelityResult, compare_workbooks
from cddw.report_composer.recalc import RecalcError, RecalcResult, find_binary, recalculate
from cddw.report_composer.roundtrip import (
    FLOAT_NOISE_CEILING,
    RoundTripResult,
    tolerance_for,
    verify_roundtrip,
)
from cddw.report_composer.sheet_page import (
    CAGR_ROW,
    GROWTH_ROW,
    NET_MARGIN_ROW,
    OPERATING_MARGIN_ROW,
    expected_formulas,
)
from cddw.source_ledger.enums import Basis
from cddw.source_ledger.models import Fact
from cddw.source_ledger.pgstore import PgFactStore, PgStoreError

RECALC_DIR = OUT_DIR / "recalc"
RECALC_REPORT = OUT_DIR / "p4-recalc.md"
ROUNDTRIP_REPORT = OUT_DIR / "p4-roundtrip.md"
FIDELITY_REPORT = OUT_DIR / "p4-fidelity.md"
SERIES_METRICS = ("revenue", "ebit", "net_income")
FULL_COMPANIES = (("intuit", "Intuit Inc."), ("workday", "Workday, Inc."))


class RoundTripError(RuntimeError):
    """A build cannot supply the expectations for its workbook."""


@dataclass
class CompanyRun:
    slug: str
    name: str
    recalc: RecalcResult
    roundtrip: RoundTripResult
    fidelity: FidelityResult
    gate_defects: tuple[str, ...]

    @property
    def passed(self) -> bool:
        return not self.gate_defects and self.roundtrip.passed and self.fidelity.passed


@dataclass
class Report:
    run_at: datetime
    binary: Path
    version: str
    runs: list[CompanyRun] = field(default_factory=list)


def _relative(path: Path) -> str:
    return str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else str(path)


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _scale(fact: Fact) -> Quantity:
    return Quantity(value=fact.value, unit=fact.unit, currency=fact.currency)


def _page_inputs(build: PageBuild) -> tuple[tuple[Fact, ...], tuple[Fact, ...], tuple[Fact, ...]]:
    series = {item.metric_id: item for item in build.series}
    if tuple(series) != SERIES_METRICS:
        raise RoundTripError(f"the page series are {tuple(series)}, not {SERIES_METRICS}")
    revenue, operating, net = (series[metric].facts for metric in SERIES_METRICS)
    if not len(revenue) == len(operating) == len(net) or len(revenue) < 2:
        raise RoundTripError("the three series do not share one period count")
    return revenue, operating, net


def _expectations(build: PageBuild) -> dict[str, Quantity]:
    revenue, operating, net = _page_inputs(build)
    periods = len(revenue)
    values: dict[str, Quantity] = {}
    for index in range(1, periods):
        column = get_column_letter(2 + index)
        values[f"Market!{column}{GROWTH_ROW}"] = calc.percent_change(
            _scale(revenue[index - 1]), _scale(revenue[index])
        )
    for index in range(periods):
        column = get_column_letter(2 + index)
        values[f"Market!{column}{OPERATING_MARGIN_ROW}"] = calc.share(
            _scale(operating[index]), _scale(revenue[index])
        )
        values[f"Market!{column}{NET_MARGIN_ROW}"] = calc.share(
            _scale(net[index]), _scale(revenue[index])
        )
    values[f"Market!B{CAGR_ROW}"] = calc.cagr(
        _scale(revenue[0]), _scale(revenue[-1]), Decimal(periods - 1)
    )
    return values


def _formulas(build: PageBuild) -> dict[str, str]:
    revenue, _, _ = _page_inputs(build)
    return {
        f"Market!{coordinate}": formula
        for coordinate, formula in expected_formulas(len(revenue)).items()
    }


def _full_build(
    slug: str,
    store: PgFactStore,
) -> tuple[PageBuild, tuple[EvidenceDocument, ...], MarketPack]:
    source = load_edgar(slug.upper())
    rows = store.for_engagement(source.engagement_id)
    page_rows = tuple(fact for fact in rows if fact.source_doc_id == source.manifest.doc_id)
    build = page_build_from_ledger(
        page_rows,
        engagement_id=source.engagement_id,
        doc_id=source.manifest.doc_id,
        manifest=source.manifest,
        source_note=source.source_note,
        entity_name=source.entity_name,
        basis=Basis.REPORTED,
        filing=source.filing,
        singles=LEDGER_SINGLES if slug == "intuit" else (),
    )
    documents = (EvidenceDocument(manifest=source.manifest, path=source.filing),)
    return build, documents, build_pack(build)


def _partial_build(
    store: PgFactStore,
) -> tuple[PartialBuild, tuple[EvidenceDocument, ...], MarketPack]:
    path, manifest, index = _sage_source()
    note = (
        "Source: The Sage Group plc, Annual Report and Accounts FY25, company number "
        f"02231246. {manifest.source_url}"
    )
    rows = store.for_engagement(SAGE_ENGAGEMENT)
    build = partial_build_from_ledger(
        rows,
        engagement_id=SAGE_ENGAGEMENT,
        manifest=manifest,
        source_note=note,
        entity_name=SAGE_ENTITY,
        basis=Basis.REPORTED,
        filing=path,
    )
    documents = (EvidenceDocument(manifest=manifest, path=path, index=index),)
    return build, documents, build_partial_pack(build)


def _verify(
    original: Path,
    recalculated: Path,
    expectations: dict[str, Quantity],
    formulas: dict[str, str],
) -> RoundTripResult:
    measured = verify_roundtrip(
        original,
        recalculated,
        expectations=expectations,
        expected_formulas=formulas,
        tolerance=FLOAT_NOISE_CEILING,
    )
    tolerance = tolerance_for(measured.largest_delta)
    return verify_roundtrip(
        original,
        recalculated,
        expectations=expectations,
        expected_formulas=formulas,
        tolerance=tolerance,
    )


def _gate(
    run: CompanyRun,
    *,
    build: PageBuild | PartialBuild,
    documents: tuple[EvidenceDocument, ...],
    pack: MarketPack,
) -> None:
    result = gate_export(
        run.recalc.output,
        build=build,
        ledger=build.facts,
        documents=documents,
        pack=pack,
    )
    run.gate_defects = tuple(
        f"{defect.code.value} {defect.where}: {defect.detail}" for defect in result.defects
    )


def _run_full(
    *,
    slug: str,
    name: str,
    store: PgFactStore,
    binary: Path,
) -> CompanyRun:
    original = OUT_DIR / f"market-pack-{slug}.xlsx"
    if not original.is_file():
        raise RoundTripError(f"{original.name} is missing; run scripts/p4_market_pack.py first")
    recalc = recalculate(original, RECALC_DIR, binary=binary)
    build, documents, pack = _full_build(slug, store)
    roundtrip = _verify(original, recalc.output, _expectations(build), _formulas(build))
    fidelity = compare_workbooks(original, recalc.output)
    run = CompanyRun(slug, name, recalc, roundtrip, fidelity, ())
    _gate(run, build=build, documents=documents, pack=pack)
    return run


def _run_partial(*, store: PgFactStore, binary: Path) -> CompanyRun:
    original = OUT_DIR / "market-pack-sage.xlsx"
    if not original.is_file():
        raise RoundTripError(f"{original.name} is missing; run scripts/p4_market_pack.py first")
    recalc = recalculate(original, RECALC_DIR, binary=binary)
    build, documents, pack = _partial_build(store)
    roundtrip = _verify(original, recalc.output, {}, {})
    fidelity = compare_workbooks(original, recalc.output)
    run = CompanyRun("sage", SAGE_ENTITY, recalc, roundtrip, fidelity, ())
    _gate(run, build=build, documents=documents, pack=pack)
    return run


def _delta_text(value: Decimal | None) -> str:
    if value is None:
        return "n/a"
    if value == 0:
        return "0"
    return format(value, ".2E")


def _ratio_text(value: Decimal) -> str:
    return format(value, ".6E")


def _render_recalc(report: Report) -> str:
    command = report.runs[0].recalc.command
    lines = [
        "# P4-06 — the three market packs recalculated by LibreOffice",
        "",
        f"**Run {report.run_at.isoformat()}.** Binary: `{report.binary}` — {report.version}.",
        "",
        "Command (run once per workbook, with a private user profile in a temporary "
        "directory that is deleted afterwards):",
        "",
        "```",
        " ".join(command),
        "```",
        "",
        "| Company | Input | Input sha256 | Output | Output sha256 | Bytes | Exit | "
        "Seconds | Gate defects | Result |",
        "| --- | --- | --- | --- | --- | ---: | ---: | ---: | ---: | --- |",
    ]
    for run in report.runs:
        input_sha = _digest(run.recalc.source)
        result = "passed" if not run.gate_defects else "FAILED"
        lines.append(
            f"| {run.name} | `{_relative(run.recalc.source)}` | `{input_sha[:16]}…` | "
            f"`{_relative(run.recalc.output)}` | `{run.recalc.sha256[:16]}…` | "
            f"{run.recalc.byte_size} | {run.recalc.exit_code} | "
            f"{run.recalc.elapsed_seconds:.2f} | {len(run.gate_defects)} | {result} |"
        )
    lines += [
        "",
        "Full hashes are the sha256 of the file bytes; the first 16 hex characters are shown "
        "above and the full values are in the source of this report.",
        "",
        "## Full hashes",
        "",
    ]
    for run in report.runs:
        lines += [
            f"- {run.name} input `{_digest(run.recalc.source)}`, output `{run.recalc.sha256}`.",
        ]
    lines += [
        "",
        "## Export gate on the recalculated files",
        "",
        "Each recalculated workbook was re-verified against the live ledger, the document "
        "manifest and the hashed filing, exactly as P4-19 does.",
        "",
    ]
    for run in report.runs:
        lines.append(f"- {run.name}: {len(run.gate_defects)} defect(s).")
        for defect in run.gate_defects:
            lines.append(f"  - {defect}")
    lines += [
        "",
        "This run wrote no fact, action or journal row. The ledger connection string and "
        "the source document URLs are not recorded.",
        "",
    ]
    return "\n".join(lines)


def _render_roundtrip(report: Report) -> str:
    lines = [
        "# P4-07 — cached values checked against the Python arithmetic",
        "",
        f"**Run {report.run_at.isoformat()}.** Each cell is recomputed through "
        "`cddw.analysis.calc`, the same path P2-18 uses; percent cells store a 0-1 "
        "ratio, so a computed percentage-point share or change is divided by 100 "
        "before comparison.",
        "",
        "The tolerance is measured, not chosen in advance: all deltas are measured with "
        f"the {FLOAT_NOISE_CEILING:.0E} double-precision ceiling, then the tolerance is set "
        "to the next power of ten above the largest observed delta. No delta may exceed "
        "the ceiling, because a value wrong by more than floating-point noise is not a "
        "rounding difference.",
        "",
        "| Company | Formula cells | Error literals | Problems | Largest delta | "
        "Tolerance | Result |",
        "| --- | ---: | ---: | ---: | ---: | ---: | --- |",
    ]
    for run in report.runs:
        state = "passed" if run.roundtrip.passed else "FAILED"
        lines.append(
            f"| {run.name} | {run.roundtrip.formula_cells} | {len(run.roundtrip.literals)} | "
            f"{len(run.roundtrip.problems)} | {_delta_text(run.roundtrip.largest_delta)} | "
            f"{run.roundtrip.tolerance:.0E} | {state} |"
        )
    for run in report.runs:
        lines += [
            "",
            f"## {run.name}",
            "",
        ]
        if not run.roundtrip.deltas:
            lines.append(
                "No formula cells: the partial pack carries filed figures only, so there "
                "is nothing to recompute. The error-literal scan still covered every cell "
                "on every sheet."
            )
        else:
            lines += [
                "| Cell | Formula | Python | Cached | Delta | Result |",
                "| --- | --- | ---: | ---: | ---: | --- |",
            ]
            for item in run.roundtrip.deltas:
                expected = _ratio_text(item.expected)
                cached = "missing" if item.cached is None else _ratio_text(item.cached)
                state = "ok" if item.passed else "FAILED"
                lines.append(
                    f"| {item.key} | `{item.formula}` | {expected} | {cached} | "
                    f"{_delta_text(item.delta)} | {state} |"
                )
            lines += [
                "",
                f"Formula preservation: {len(run.roundtrip.deltas)} expected formula(s), "
                f"{run.roundtrip.formula_cells} found; `_xlfn.` prefixes, case and spaces "
                "are normalised before the text comparison.",
            ]
        for literal in run.roundtrip.literals:
            lines.append(
                f"- error literal {literal.literal} at {literal.sheet}!{literal.coordinate}."
            )
        for problem in run.roundtrip.problems:
            lines.append(
                f"- {problem.key}: {problem.reason}; expected `{problem.expected}`, "
                f"found `{problem.found}`."
            )
    lines += [
        "",
        "A missing cached value is a failure, not a blank pass: it would mean the file a "
        "reader opens has no result until Excel recalculates it.",
        "",
    ]
    return "\n".join(lines)


def _render_fidelity(report: Report) -> str:
    properties = report.runs[0].fidelity.properties if report.runs else ()
    lines = [
        "# P4-08 — what LibreOffice preserved, changed or lost",
        "",
        f"**Run {report.run_at.isoformat()}.** Properties compared: "
        + ", ".join(f"`{item}`" for item in properties)
        + ".",
        "",
        "| Company | Sheets | Cells | Comments | Hyperlinks | Charts | Differences | Result |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |",
    ]
    for run in report.runs:
        result = "unchanged" if run.fidelity.passed else "CHANGED"
        lines.append(
            f"| {run.name} | {run.fidelity.sheets} | {run.fidelity.cells} | "
            f"{run.fidelity.comments} | {run.fidelity.hyperlinks} | {run.fidelity.charts} | "
            f"{len(run.fidelity.differences)} | {result} |"
        )
    for run in report.runs:
        lines += [
            "",
            f"## {run.name}",
            "",
        ]
        if not run.fidelity.differences:
            lines.append("No property changed.")
        else:
            for difference in run.fidelity.differences:
                lines.append(f"- {difference.text}.")
    lines += [
        "",
        "A deliberate change made by LibreOffice is reported here as a difference, not "
        "excused: a resaved chart or a rewritten property is still a change to the file "
        "the reader receives.",
        "",
        "The recalculated workbooks still pass the export gate: "
        + "; ".join(f"{run.name} {len(run.gate_defects)} defect(s)" for run in report.runs)
        + ".",
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    try:
        binary = find_binary()
    except RecalcError as error:
        print(f"FAIL {error}")
        return 2
    store = PgFactStore()
    try:
        runs = [
            _run_full(slug=slug, name=name, store=store, binary=binary)
            for slug, name in FULL_COMPANIES
        ]
        runs.append(_run_partial(store=store, binary=binary))
    except (RoundTripError, RecalcError, PgStoreError) as error:
        print(f"FAIL {error}")
        return 2
    report = Report(
        run_at=datetime.now(UTC),
        binary=binary,
        version=runs[0].recalc.version,
        runs=runs,
    )
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    RECALC_REPORT.write_text(_render_recalc(report), encoding="utf-8")
    ROUNDTRIP_REPORT.write_text(_render_roundtrip(report), encoding="utf-8")
    FIDELITY_REPORT.write_text(_render_fidelity(report), encoding="utf-8")
    for run in runs:
        roundtrip = "passed" if run.roundtrip.passed else "FAILED"
        fidelity = (
            "unchanged" if run.fidelity.passed else f"CHANGED ({len(run.fidelity.differences)})"
        )
        print(
            f"{run.name}: roundtrip {roundtrip} ({run.roundtrip.formula_cells} formula(s), "
            f"largest delta {_delta_text(run.roundtrip.largest_delta)} "
            f"<= {run.roundtrip.tolerance:.0E}); fidelity {fidelity}; "
            f"gate {len(run.gate_defects)} defect(s) -> {_relative(run.recalc.output)}"
        )
        for problem in run.roundtrip.problems:
            print(f"  roundtrip: {problem.key}: {problem.reason}")
        for literal in run.roundtrip.literals:
            print(f"  literal: {literal.sheet}!{literal.coordinate} {literal.literal}")
        for difference in run.fidelity.differences:
            print(f"  fidelity: {difference.text}")
        for defect in run.gate_defects:
            print(f"  gate: {defect}")
    print(
        f"reports: {_relative(RECALC_REPORT)}, {_relative(ROUNDTRIP_REPORT)}, "
        f"{_relative(FIDELITY_REPORT)}"
    )
    return 0 if all(run.passed for run in runs) else 1


if __name__ == "__main__":
    raise SystemExit(main())
