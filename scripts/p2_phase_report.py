"""P2-18 — the Phase 2 arithmetic gate over the fifty stored facts.

Re-derives every arithmetic figure the approved facts support, compares each
against the figure printed in the phase's two workbooks where one exists, and
runs the conflict detector over the same facts. Writes ``eval/reports/p2.md``.

Arithmetic goes only through ``cddw.analysis.calc`` and ``cddw.analysis.tolerance``.
The workbook's printed cells are read, never recalculated: every derived row in
the workbooks is a live formula, so the comparison is between the formula's own
printed operands and the ledger facts, not between two cached values.

The run refuses before writing a report when the approved count is not 50, and
exits non-zero when a check fails or a conflict case has no human decision.
This script writes no fact, action or journal row.
"""

from __future__ import annotations

import argparse
import hashlib
import itertools
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import NAMESPACE_URL, UUID, uuid5

from openpyxl import load_workbook
from openpyxl.worksheet.worksheet import Worksheet

from cddw.analysis import calc
from cddw.analysis.registry import MetricRegistry
from cddw.analysis.seed import default_registry
from cddw.analysis.tolerance import within_tolerance
from cddw.source_ledger.conflicts import (
    ConflictCase,
    ConflictKey,
    detect_conflicts,
    series_key,
)
from cddw.source_ledger.contract import PUBLISHED_STATUSES
from cddw.source_ledger.enums import ExtractionMethod, Unit
from cddw.source_ledger.models import Fact
from cddw.source_ledger.pgstore import PgFactStore
from cddw.source_ledger.resolutions import unresolved_cases

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "eval" / "reports" / "p2.md"

EXPECTED_FACTS = 50
SEEDED_AT = datetime(2026, 11, 21, tzinfo=UTC)
EXACT = Decimal(0)

INTUIT = uuid5(NAMESPACE_URL, "cddw:demo:engagement:intuit-fy2026")
WORKDAY = uuid5(NAMESPACE_URL, "cddw:demo:engagement:workday-fy2026")
SAGE = uuid5(NAMESPACE_URL, "cddw:demo:engagement:sage-fy2025")

COMPANIES = {INTUIT: "Intuit", WORKDAY: "Workday", SAGE: "Sage"}
WORKBOOKS = {
    INTUIT: ROOT / "eval" / "reports" / "intuit-one-page.xlsx",
    WORKDAY: ROOT / "eval" / "reports" / "workday-profile.xlsx",
}
COLUMNS = ("B", "C", "D")

# The derived rows the two workbooks print. A formula that drifts from this
# shape makes the printed comparison meaningless, so it is a gate failure.
EXPECTED_FORMULAS = {
    "C10": "=C6/B6-1",
    "D10": "=D6/C6-1",
    "B11": "=B7/B6",
    "C11": "=C7/C6",
    "D11": "=D7/D6",
    "B12": "=B8/B6",
    "C12": "=C8/C6",
    "D12": "=D8/D6",
    "B13": "=_xlfn.RRI(2,B6,D6)",
}


@dataclass(frozen=True)
class Check:
    company: str
    check: str
    inputs: tuple[UUID, ...]
    stored: Decimal
    recomputed: Decimal
    delta: Decimal
    tolerance: Decimal
    unit: Unit
    passed: bool
    source: str


@dataclass(frozen=True)
class Gap:
    identity: str
    missing: str
    reason: str


@dataclass(frozen=True)
class PrintedSheet:
    name: str
    revenue: tuple[Decimal, Decimal, Decimal]
    ebit: tuple[Decimal, Decimal, Decimal]
    net_income: tuple[Decimal, Decimal, Decimal]
    capex: tuple[tuple[int, Decimal], ...]
    formulas: dict[str, str]


@dataclass(frozen=True)
class PhaseReport:
    approved_total: int
    registry_version: int
    facts: tuple[Fact, ...]
    digest: str
    facts_by_company: tuple[tuple[str, int], ...]
    facts_by_metric: tuple[tuple[str, int], ...]
    checks: tuple[Check, ...]
    gaps: tuple[Gap, ...]
    cases: tuple[ConflictCase, ...]
    unresolved: tuple[UUID, ...]
    duplicate_series: int
    singleton_series: int
    agreeing_duplicates: int
    formula_problems: tuple[str, ...]

    @property
    def math_errors(self) -> int:
        return sum(1 for check in self.checks if not check.passed) + len(self.formula_problems)


GAPS = (
    Gap(
        "gross margin (`gross_margin`, `gross_profit_identity`)",
        "`revenue` for Sage; `gross_profit` and `cost_of_sales` for Intuit and Workday",
        "No company stores gross profit and revenue on the same period, so the ratio "
        "and the identity have no operand pair.",
    ),
    Gap(
        "EBITDA (`ebitda_identity`, `ebitda_margin`)",
        "`depreciation_and_amortisation`",
        "No D&A fact is stored for any company.",
    ),
    Gap(
        "net income identity (`net_income_identity`)",
        "`pretax_income`, `tax_expense`",
        "Only the net-income line is stored; Sage's tax figure sits in the PDF and "
        "was not written as a fact.",
    ),
    Gap(
        "EBIT identity (`ebit_identity`)",
        "`gross_profit`, `operating_expense`",
        "No operating-expense rows are stored, so EBIT cannot be rebuilt from its parts.",
    ),
    Gap(
        "net debt build-up (`net_debt_identity`)",
        "`interest_bearing_debt`, `cash_and_cash_equivalents`",
        "Sage's net debt is one narrative figure; neither component is a stored fact, "
        "and Sage stores no revenue for a net-debt/revenue ratio.",
    ),
    Gap(
        "working capital (`working_capital_identity`)",
        "`current_assets`, `current_liabilities`",
        "No balance-sheet line items are stored.",
    ),
    Gap(
        "segment revenue and shares (`revenue_identity_segments`, "
        "`segment_share_enterprise`, `segment_share_smb`, "
        "`segment_shares_sum_to_one_hundred`)",
        "`segment_revenue`",
        "No segment rows exist for any company.",
    ),
    Gap(
        "headcount change, growth and segments (`headcount_change`, "
        "`headcount_growth`, `headcount_segments_sum`)",
        "`headcount` at a second date; `segment_headcount`",
        "One headcount fact is stored (Intuit, instant 2026-07-31); a change or a "
        "growth rate needs a second instant.",
    ),
    Gap(
        "churn (`churn_share`)",
        "`customers_lost`, `customers_at_start`",
        "No customer-count facts are stored.",
    ),
    Gap(
        "market share, SAM and SOM (`market_share`, `sam_top_down`, `som_from_sam`, "
        "`market_size_estimate_band`)",
        "`market_size`",
        "No market-size fact is in the ledger; the estimate in the claims file was "
        "not written through the fact contract.",
    ),
    Gap(
        "capex cash-flow versus note (`capex_cash_flow_and_note_agree`)",
        "a second capex figure from the note",
        "One capex figure per period. The Intuit FY2026 page and XBRL facts agree "
        "exactly (conflicts section), but that is cross-source agreement, not the "
        "statement-versus-note check.",
    ),
    Gap(
        "tolerance boundaries (`tolerance_inclusive_boundary`, `tolerance_beyond_boundary`)",
        "a stored pair with a non-zero delta inside a tolerance band",
        "Every duplicate pair is exact (delta 0); only the zero-delta recipe "
        "(`tolerance_zero_identity`) can be instantiated.",
    ),
    Gap(
        "revenue decline (`revenue_decline_percent`)",
        "a period of declining revenue",
        "Intuit and Workday revenue rises every stored year; Sage stores no revenue. "
        "The percent-change operation itself is exercised by the growth checks.",
    ),
)


class PhaseReportError(RuntimeError):
    """The phase report cannot be produced from the artefacts on disk."""


def _q(value: Decimal, unit: Unit, currency: str | None = None) -> calc.Quantity:
    return calc.Quantity(value=value, unit=unit, currency=currency)


def _fact_q(fact: Fact) -> calc.Quantity:
    return _q(fact.value, fact.unit, fact.currency)


def _approved(facts: tuple[Fact, ...]) -> tuple[Fact, ...]:
    return tuple(fact for fact in facts if fact.status in PUBLISHED_STATUSES)


def _canonical(group: tuple[Fact, ...]) -> Fact:
    """The fact an arithmetic check reads when a series has two sources."""
    xbrl = [fact for fact in group if fact.extraction_method is ExtractionMethod.XBRL]
    pool = xbrl or list(group)
    return sorted(pool, key=lambda fact: str(fact.fact_id))[0]


def _ids(group: tuple[Fact, ...]) -> tuple[UUID, ...]:
    return tuple(sorted((fact.fact_id for fact in group), key=str))


def _series(facts: tuple[Fact, ...]) -> dict[ConflictKey, tuple[Fact, ...]]:
    groups: dict[ConflictKey, list[Fact]] = {}
    for fact in facts:
        groups.setdefault(series_key(fact), []).append(fact)
    return {
        key: tuple(sorted(group, key=lambda fact: str(fact.fact_id)))
        for key, group in groups.items()
    }


def _by_period(
    facts: tuple[Fact, ...],
) -> dict[tuple[UUID, str, date], tuple[Fact, ...]]:
    """Duration series keyed by engagement, metric and period end."""
    result: dict[tuple[UUID, str, date], list[Fact]] = {}
    for key, group in _series(facts).items():
        if key.instant is not None or key.period_end is None:
            continue
        slot = (key.engagement_id, key.metric_id, key.period_end)
        result.setdefault(slot, []).extend(group)
    return {slot: tuple(group) for slot, group in result.items()}


def _label(engagement_id: UUID) -> str:
    return COMPANIES.get(engagement_id, f"engagement {str(engagement_id)[:8]}")


def _fiscal_year(period_end: date) -> str:
    return f"FY{period_end.year}"


def _digest(facts: tuple[Fact, ...]) -> str:
    lines = sorted(f"{fact.fact_id}|{fact.value}" for fact in facts)
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()


def _whole_cell(sheet: Worksheet, coordinate: str) -> Decimal:
    value = sheet[coordinate].value
    if isinstance(value, bool) or not isinstance(value, int):
        raise PhaseReportError(f"cell {coordinate} is not a whole number: {value!r}")
    return Decimal(value)


def _formula_cell(sheet: Worksheet, coordinate: str) -> str:
    value = sheet[coordinate].value
    if not isinstance(value, str):
        raise PhaseReportError(f"cell {coordinate} is not a formula: {value!r}")
    return value


def _read_workbook(path: Path) -> PrintedSheet:
    if not path.exists():
        raise PhaseReportError(f"missing phase artefact: {path}")
    workbook = load_workbook(path, data_only=False)
    if "Market" not in workbook.sheetnames:
        raise PhaseReportError(f"{path.name} has no Market sheet")
    sheet = workbook["Market"]
    formulas = {coordinate: _formula_cell(sheet, coordinate) for coordinate in EXPECTED_FORMULAS}
    revenue = tuple(_whole_cell(sheet, f"{column}6") for column in COLUMNS)
    ebit = tuple(_whole_cell(sheet, f"{column}7") for column in COLUMNS)
    net_income = tuple(_whole_cell(sheet, f"{column}8") for column in COLUMNS)
    capex: list[tuple[int, Decimal]] = []
    for index, column in enumerate(COLUMNS):
        raw = sheet[f"{column}9"].value
        if raw is None:
            continue
        capex.append((index, _whole_cell(sheet, f"{column}9")))
    return PrintedSheet(
        name=path.name,
        revenue=(revenue[0], revenue[1], revenue[2]),
        ebit=(ebit[0], ebit[1], ebit[2]),
        net_income=(net_income[0], net_income[1], net_income[2]),
        capex=tuple(capex),
        formulas=formulas,
    )


def _ratio_check(
    *,
    company: str,
    name: str,
    inputs: tuple[UUID, ...],
    stored: calc.Quantity,
    recomputed: calc.Quantity,
    source: str,
) -> Check:
    delta = calc.difference(stored, recomputed)
    return Check(
        company=company,
        check=name,
        inputs=inputs,
        stored=stored.value,
        recomputed=recomputed.value,
        delta=delta.value,
        tolerance=EXACT,
        unit=stored.unit,
        passed=within_tolerance(stored.value, recomputed.value, EXACT),
        source=source,
    )


def _bound_check(
    *,
    company: str,
    name: str,
    inputs: tuple[UUID, ...],
    value: calc.Quantity,
    bound: calc.Quantity,
    source: str,
    lower: bool,
    strict: bool,
) -> Check:
    """``lower`` means value must sit above the bound; otherwise below it."""
    delta = calc.difference(value, bound) if lower else calc.difference(bound, value)
    passed = delta.value > 0 if strict else delta.value >= 0
    return Check(
        company=company,
        check=name,
        inputs=inputs,
        stored=value.value,
        recomputed=bound.value,
        delta=delta.value,
        tolerance=EXACT,
        unit=value.unit,
        passed=passed,
        source=source,
    )


def _printed_checks(
    company: str,
    sheet: PrintedSheet,
    revenue: dict[date, tuple[Fact, ...]],
    ebit: dict[date, tuple[Fact, ...]],
    net_income: dict[date, tuple[Fact, ...]],
    capex: dict[date, tuple[Fact, ...]],
) -> list[Check]:
    years = sorted(revenue)
    if len(years) != 3:
        raise PhaseReportError(
            f"{company}: the workbook prints three revenue years, the ledger has {len(years)}"
        )
    for prior_end, next_end in itertools.pairwise(years):
        next_start = _canonical(revenue[next_end]).period_start
        if next_start != prior_end + timedelta(days=1):
            raise PhaseReportError(f"{company}: revenue periods are not contiguous")
    revenue_fact = _canonical(revenue[years[0]])
    currency = revenue_fact.currency
    if currency is None:
        raise PhaseReportError(f"{company}: revenue is not a currency quantity")

    checks: list[Check] = []
    for index in range(1, 3):
        column = COLUMNS[index]
        stored = calc.percent_change(
            _q(sheet.revenue[index - 1], Unit.CURRENCY, currency),
            _q(sheet.revenue[index], Unit.CURRENCY, currency),
        )
        recomputed = calc.percent_change(
            _fact_q(_canonical(revenue[years[index - 1]])),
            _fact_q(_canonical(revenue[years[index]])),
        )
        checks.append(
            _ratio_check(
                company=company,
                name=f"revenue growth {_fiscal_year(years[index])}",
                inputs=_ids(revenue[years[index - 1]]) + _ids(revenue[years[index]]),
                stored=stored,
                recomputed=recomputed,
                source=(
                    f"{sheet.name} Market!{column}10 (formula {sheet.formulas[f'{column}10']})"
                ),
            )
        )

    for index, year in enumerate(years):
        column = COLUMNS[index]
        for metric, rows, label in (
            ("EBIT", ebit, "EBIT margin"),
            ("net income", net_income, "net margin"),
        ):
            if year not in rows:
                continue
            numerator = sheet.ebit[index] if metric == "EBIT" else sheet.net_income[index]
            stored = calc.share(
                _q(numerator, Unit.CURRENCY, currency),
                _q(sheet.revenue[index], Unit.CURRENCY, currency),
            )
            recomputed = calc.share(
                _fact_q(_canonical(rows[year])),
                _fact_q(_canonical(revenue[year])),
            )
            row_number = "11" if metric == "EBIT" else "12"
            checks.append(
                _ratio_check(
                    company=company,
                    name=f"{label} {_fiscal_year(year)}",
                    inputs=_ids(rows[year]) + _ids(revenue[year]),
                    stored=stored,
                    recomputed=recomputed,
                    source=(
                        f"{sheet.name} Market!{column}{row_number} "
                        f"(formula {sheet.formulas[f'{column}{row_number}']})"
                    ),
                )
            )

    periods = Decimal(len(years) - 1)
    stored_cagr = calc.cagr(
        _q(sheet.revenue[0], Unit.CURRENCY, currency),
        _q(sheet.revenue[-1], Unit.CURRENCY, currency),
        periods,
    )
    recomputed_cagr = calc.cagr(
        _fact_q(_canonical(revenue[years[0]])),
        _fact_q(_canonical(revenue[years[-1]])),
        periods,
    )
    checks.append(
        _ratio_check(
            company=company,
            name=f"revenue CAGR {_fiscal_year(years[0])}-{_fiscal_year(years[-1])}",
            inputs=_ids(revenue[years[0]]) + _ids(revenue[years[-1]]),
            stored=stored_cagr,
            recomputed=recomputed_cagr,
            source=f"{sheet.name} Market!B13 (formula {sheet.formulas['B13']})",
        )
    )

    for index, value in sheet.capex:
        year = years[index]
        if year not in capex:
            continue
        stored = calc.share(
            _q(value, Unit.CURRENCY, currency),
            _q(sheet.revenue[index], Unit.CURRENCY, currency),
        )
        recomputed = calc.share(
            _fact_q(_canonical(capex[year])),
            _fact_q(_canonical(revenue[year])),
        )
        checks.append(
            _ratio_check(
                company=company,
                name=f"capex/revenue {_fiscal_year(year)}",
                inputs=_ids(capex[year]) + _ids(revenue[year]),
                stored=stored,
                recomputed=recomputed,
                source=(
                    f"{sheet.name} Market!{COLUMNS[index]}9/"
                    f"{COLUMNS[index]}6 (printed inputs, no formula row)"
                ),
            )
        )
    return checks


def _identity_checks(
    facts: tuple[Fact, ...],
    periods: dict[tuple[UUID, str, date], tuple[Fact, ...]],
) -> list[Check]:
    checks: list[Check] = []
    for (engagement_id, metric_id, period_end), group in sorted(
        periods.items(),
        key=lambda item: (_label(item[0][0]), item[0][2], item[0][1]),
    ):
        company = _label(engagement_id)
        year = _fiscal_year(period_end)
        if metric_id == "ebit" and (engagement_id, "revenue", period_end) in periods:
            revenue = periods[(engagement_id, "revenue", period_end)]
            checks.append(
                _bound_check(
                    company=company,
                    name=f"EBIT <= revenue: {year}",
                    inputs=_ids(group) + _ids(revenue),
                    value=_fact_q(_canonical(group)),
                    bound=_fact_q(_canonical(revenue)),
                    source="stored facts (identity)",
                    lower=False,
                    strict=False,
                )
            )
        if (
            metric_id == "gross_profit"
            and (
                engagement_id,
                "revenue",
                period_end,
            )
            in periods
        ):
            revenue = periods[(engagement_id, "revenue", period_end)]
            checks.append(
                _bound_check(
                    company=company,
                    name=f"gross profit <= revenue: {year}",
                    inputs=_ids(group) + _ids(revenue),
                    value=_fact_q(_canonical(group)),
                    bound=_fact_q(_canonical(revenue)),
                    source="stored facts (identity)",
                    lower=False,
                    strict=False,
                )
            )

    for key, group in sorted(
        _series(facts).items(),
        key=lambda item: (
            _label(item[0].engagement_id),
            item[0].metric_id,
            str(item[0]),
        ),
    ):
        fact = _canonical(group)
        company = _label(key.engagement_id)
        if fact.metric_id == "headcount" and fact.unit is Unit.COUNT:
            checks.append(
                _bound_check(
                    company=company,
                    name=f"headcount > 0: {fact.instant}",
                    inputs=_ids(group),
                    value=_fact_q(fact),
                    bound=_q(Decimal(0), Unit.COUNT),
                    source="stored facts (identity)",
                    lower=True,
                    strict=True,
                )
            )
        if fact.metric_id == "capex":
            end = fact.period_end
            if end is None:
                raise PhaseReportError(f"{fact.fact_id}: capex has no period end")
            checks.append(
                _bound_check(
                    company=company,
                    name=f"capex sign (positive spend): {_fiscal_year(end)}",
                    inputs=_ids(group),
                    value=_fact_q(fact),
                    bound=_q(Decimal(0), fact.unit, fact.currency),
                    source="stored facts (cash-flow convention: spend stored positive)",
                    lower=True,
                    strict=False,
                )
            )
    return checks


def _formula_problems(company: str, sheet: PrintedSheet) -> tuple[str, ...]:
    return tuple(
        f"{company}: {sheet.name} Market!{coordinate} prints "
        f"{sheet.formulas[coordinate]!r}, expected {expected!r}"
        for coordinate, expected in EXPECTED_FORMULAS.items()
        if sheet.formulas[coordinate] != expected
    )


def _measure(
    facts: tuple[Fact, ...],
    *,
    registry: MetricRegistry | None = None,
    workbooks: dict[UUID, Path] | None = None,
) -> PhaseReport:
    registry = default_registry(published_at=SEEDED_AT) if registry is None else registry
    workbooks = WORKBOOKS if workbooks is None else workbooks
    approved = _approved(facts)
    periods = _by_period(approved)
    series = _series(approved)

    checks: list[Check] = []
    problems: list[str] = []
    for engagement_id, path in workbooks.items():
        company = _label(engagement_id)
        rows = {
            metric: {
                key[2]: group
                for key, group in periods.items()
                if key[0] == engagement_id and key[1] == metric
            }
            for metric in ("revenue", "ebit", "net_income", "capex")
        }
        if not rows["revenue"]:
            continue
        sheet = _read_workbook(path)
        problems.extend(_formula_problems(company, sheet))
        checks.extend(
            _printed_checks(
                company,
                sheet,
                rows["revenue"],
                rows["ebit"],
                rows["net_income"],
                rows["capex"],
            )
        )
    checks.extend(_identity_checks(approved, periods))

    cases = detect_conflicts(approved, registry)
    unresolved = unresolved_cases(cases, ())
    duplicates = [group for group in series.values() if len(group) > 1]
    agreeing = sum(
        1
        for group in duplicates
        if within_tolerance(
            min(fact.value for fact in group), max(fact.value for fact in group), EXACT
        )
    )

    return PhaseReport(
        approved_total=len(approved),
        registry_version=registry.version,
        facts=approved,
        digest=_digest(approved),
        facts_by_company=tuple(
            sorted(Counter(_label(fact.engagement_id) for fact in approved).items())
        ),
        facts_by_metric=tuple(sorted(Counter(fact.metric_id for fact in approved).items())),
        checks=tuple(checks),
        gaps=GAPS,
        cases=cases,
        unresolved=unresolved,
        duplicate_series=len(duplicates),
        singleton_series=len(series) - len(duplicates),
        agreeing_duplicates=agreeing,
        formula_problems=tuple(problems),
    )


def _num(value: Decimal, unit: Unit) -> str:
    if unit is Unit.PERCENT:
        return f"{value:.4f}"
    if unit is Unit.RATIO:
        return f"{value:.6f}"
    return f"{value:,.0f}"


def _signed(value: Decimal, unit: Unit) -> str:
    if unit is Unit.PERCENT:
        return f"{value:+.4f}"
    if unit is Unit.RATIO:
        return f"{value:+.6f}"
    return f"{value:+,.0f}"


def _ids_text(inputs: tuple[UUID, ...]) -> str:
    return ", ".join(str(fact_id)[:8] for fact_id in inputs)


def _cell(text: str) -> str:
    return text.replace("|", r"\|")


def _conflict_key(case: ConflictCase) -> str:
    key = case.key
    period = key.instant.isoformat() if key.instant else f"{key.period_start} to {key.period_end}"
    return f"{_label(key.engagement_id)} | `{key.metric_id}` | {period}"


def _render(report: PhaseReport, generated: datetime) -> str:
    passed = sum(1 for check in report.checks if check.passed)
    by_id = {fact.fact_id: fact for fact in report.facts}
    lines = [
        "# P2-18 — Phase 2 arithmetic gate",
        "",
        f"Generated {generated.isoformat()} by `scripts/p2_phase_report.py`. Source: every",
        "approved row in the live `cddw_dev` fact table, re-read at run time.",
        f"Registry v{report.registry_version} was published {SEEDED_AT.isoformat()}. The",
        "connection URL is not recorded. This run wrote no fact, action or journal row.",
        "",
        f"**Approved facts:** {report.approved_total}",
        "",
        "**Input fingerprint** (sha256 over the sorted `fact_id|value` lines):",
        "",
        f"`{report.digest}`",
        "",
        "A changed value changes this hash, so the report pins the input it measured.",
        "",
        "## Facts by company and metric",
        "",
        "| Company | Facts |",
        "|---|---:|",
    ]
    for company, count in report.facts_by_company:
        lines.append(f"| {company} | {count} |")
    lines.append(f"| **Total** | **{sum(count for _, count in report.facts_by_company)}** |")
    lines += ["", "| Metric | Facts |", "|---|---:|"]
    for metric, count in report.facts_by_metric:
        lines.append(f"| `{metric}` | {count} |")

    lines += [
        "",
        "## Checks",
        "",
        f"Ran **{len(report.checks)}** arithmetic checks: {passed} passed, "
        f"{len(report.checks) - passed} failed. Math errors: **{report.math_errors}**.",
        "The Source column names the artefact each figure is compared against; identity",
        "rows compare two stored facts and name no artefact.",
        "",
        "| Check | Inputs | Stored | Recomputed | Delta | Tolerance | Pass | Source |",
        "|---|---|---:|---:|---:|---:|---|---|",
    ]
    for check in report.checks:
        lines.append(
            f"| {_cell(check.company)} — {_cell(check.check)} | "
            f"{_ids_text(check.inputs)} | "
            f"{_num(check.stored, check.unit)} | "
            f"{_num(check.recomputed, check.unit)} | "
            f"{_signed(check.delta, check.unit)} | "
            f"{check.tolerance} | "
            f"{'pass' if check.passed else 'FAIL'} | "
            f"{_cell(check.source)} |"
        )
    if not report.checks:
        lines.append("| — | — | — | — | — | — | — | No check applied |")

    lines += [
        "",
        "Inputs are 8-character fact-id prefixes; the fingerprint above covers the full ids.",
        "Percent rows are percentage points; ratio rows are 0-1. For an upper-bound row",
        "the delta is the headroom (bound minus value); for a lower-bound row it is the",
        "margin above the bound.",
        "",
        "Capex/revenue is compared for FY2026 only: the Intuit workbook prints a capex cell",
        "for that year alone. FY2024 and FY2025 capex are stored, but no phase artefact",
        "prints their ratio, so no comparison is claimed for them.",
        "",
        "## P2-16 recipes instantiated",
        "",
        "| Recipe | Instantiated as | Rows |",
        "|---|---|---:|",
    ]
    growth_rows = sum(1 for check in report.checks if "growth" in check.check)
    margin_rows = sum(1 for check in report.checks if "net margin" in check.check)
    cagr_rows = sum(1 for check in report.checks if "CAGR" in check.check)
    lines += [
        f"| `revenue_yoy_growth` | Revenue growth between stored years | {growth_rows} |",
        f"| `net_margin` | Net income / revenue per stored year | {margin_rows} |",
        f"| `cagr_ten_per_cent` | CAGR over the contiguous revenue span | {cagr_rows} |",
        "| `tolerance_zero_identity` | Duplicate series agreeing at tolerance 0 | "
        f"{report.agreeing_duplicates} |",
        "| everything else | Listed in the not-computable table below | 0 |",
        "",
        "## Not computable",
        "",
        '"TBD" is not used here: each row names the missing metric.',
        "",
        "| Identity | Missing evidence | Reason |",
        "|---|---|---|",
    ]
    for gap in report.gaps:
        lines.append(f"| {_cell(gap.identity)} | {_cell(gap.missing)} | {_cell(gap.reason)} |")

    lines += [
        "",
        "## Conflicts",
        "",
        "`detect_conflicts` over the same approved facts, registry "
        f"v{report.registry_version}. **{len(report.cases)} case(s); "
        f"{len(report.unresolved)} unresolved.**",
        "",
        f"{report.duplicate_series} series carry two facts (a page fact and an XBRL fact);",
        f"{report.agreeing_duplicates} of them agree exactly at tolerance 0, so they are",
        f"agreeing duplicates and not conflicts. {report.singleton_series} series carry a",
        "single fact and cannot collide. No resolution is recorded because no case exists.",
        "",
        "| Key | Kind | Case id | Facts | Values | Resolution |",
        "|---|---|---|---|---|---|",
    ]
    if report.cases:
        for case in report.cases:
            values = ", ".join(str(by_id[fact_id].value) for fact_id in case.fact_ids)
            lines.append(
                f"| {_conflict_key(case)} | {case.kind.value} | `{case.case_id}` | "
                f"{_ids_text(case.fact_ids)} | {values} | none recorded |"
            )
    else:
        lines.append("| — | — | — | — | — | No case raised |")

    if report.formula_problems:
        lines += ["", "## Formula drift", ""]
        lines += [f"- {_cell(problem)}" for problem in report.formula_problems]

    lines += [
        "",
        "## What these numbers do not prove",
        "",
        "- The arithmetic is internal consistency plus agreement with the two printed",
        "  workbooks' input cells. It does not prove a filing is right; M1-M3 (P1-22)",
        "  carry the evidence side.",
        "- The workbook comparison reads the printed operands of live formulas, not cached",
        "  values. Excel has not recalculated the workbooks for this run.",
        "- Sage ratios that need revenue, gross margin anywhere, EBITDA, net debt, segments,",
        "  market size and churn are absent for the reasons named above, not passed.",
        "- These numbers cover the three-company demo set, not the 200-page reference set;",
        "  D1 remains open.",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args(argv)

    facts = PgFactStore().all()
    approved = _approved(facts)
    if len(approved) != EXPECTED_FACTS:
        print(
            f"REFUSED: {len(approved)} approved facts, expected {EXPECTED_FACTS}; no report written"
        )
        return 2

    report = _measure(facts)
    try:
        text = _render(report, datetime.now(UTC))
    except PhaseReportError as error:
        print(f"FAILED: {error}")
        return 1
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(text, encoding="utf-8")

    try:
        target = args.out.relative_to(ROOT).as_posix()
    except ValueError:
        target = args.out.as_posix()
    print(
        f"CHECKS {len(report.checks)} | MATH ERRORS {report.math_errors} | "
        f"UNRESOLVED CASES {len(report.unresolved)} | "
        f"NOT COMPUTABLE {len(report.gaps)} -> {target}"
    )
    for check in report.checks:
        if not check.passed:
            print(
                f"MATH ERROR: {check.company} — {check.check}: "
                f"stored {check.stored} vs recomputed {check.recomputed}"
            )
    for problem in report.formula_problems:
        print(f"MATH ERROR: {problem}")
    for case_id in report.unresolved:
        print(f"UNRESOLVED: {case_id}")
    return 0 if report.math_errors == 0 and not report.unresolved else 1


if __name__ == "__main__":
    raise SystemExit(main())
