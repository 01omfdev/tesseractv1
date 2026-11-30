from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from cddw.source_ledger.enums import Basis, Unit

from .registry import (
    MetricDefinition,
    MetricRegistry,
    PeriodType,
    ReconciliationRule,
    SourceTier,
)

_FINANCIALS = (SourceTier.XBRL, SourceTier.FILING)
_DISCLOSED = (SourceTier.FILING, SourceTier.COMPANY_RELEASE)


def _m(
    metric_id: str,
    name: str,
    definition: str,
    *,
    unit: Unit,
    period_type: PeriodType,
    bases: tuple[Basis, ...],
    sources: tuple[SourceTier, ...],
    tolerance: str,
    rule: ReconciliationRule,
) -> MetricDefinition:
    return MetricDefinition(
        metric_id=metric_id,
        name=name,
        definition=definition,
        unit=unit,
        period_type=period_type,
        allowed_bases=bases,
        allowed_sources=sources,
        tolerance_pct=Decimal(tolerance),
        reconciliation_rule=rule,
        owner="founder",
    )


# Provisional v1: generic definitions until the reference sector (D2) is fixed.
# Changing any definition means publishing a new registry version, never editing this one.
DEFAULT_METRICS: tuple[MetricDefinition, ...] = (
    _m(
        "revenue",
        "Revenue",
        "Total revenue recognised in the period under the stated accounting basis.",
        unit=Unit.CURRENCY,
        period_type=PeriodType.DURATION,
        bases=(Basis.REPORTED, Basis.ADJUSTED),
        sources=(SourceTier.XBRL, SourceTier.FILING, SourceTier.COMPANY_RELEASE, SourceTier.NEWS),
        tolerance="0",
        rule=ReconciliationRule.IDENTITY,
    ),
    _m(
        "gross_profit",
        "Gross profit",
        "Revenue less cost of sales for the period, as reported.",
        unit=Unit.CURRENCY,
        period_type=PeriodType.DURATION,
        bases=(Basis.REPORTED,),
        sources=_FINANCIALS,
        tolerance="0",
        rule=ReconciliationRule.IDENTITY,
    ),
    _m(
        "ebitda",
        "EBITDA",
        "Earnings before interest, tax, depreciation and amortisation on the stated basis.",
        unit=Unit.CURRENCY,
        period_type=PeriodType.DURATION,
        bases=(Basis.REPORTED, Basis.ADJUSTED),
        sources=_DISCLOSED,
        tolerance="0",
        rule=ReconciliationRule.IDENTITY,
    ),
    _m(
        "ebit",
        "EBIT",
        "Operating profit for the period, as reported.",
        unit=Unit.CURRENCY,
        period_type=PeriodType.DURATION,
        bases=(Basis.REPORTED,),
        sources=_FINANCIALS,
        tolerance="0",
        rule=ReconciliationRule.IDENTITY,
    ),
    _m(
        "net_income",
        "Net income",
        "Profit after tax attributable to the period, as reported.",
        unit=Unit.CURRENCY,
        period_type=PeriodType.DURATION,
        bases=(Basis.REPORTED,),
        sources=_FINANCIALS,
        tolerance="0",
        rule=ReconciliationRule.IDENTITY,
    ),
    _m(
        "capex",
        "Capital expenditure",
        "Cash spent on property, plant, equipment and capitalised intangibles in the period.",
        unit=Unit.CURRENCY,
        period_type=PeriodType.DURATION,
        bases=(Basis.REPORTED,),
        sources=_FINANCIALS,
        tolerance="0",
        rule=ReconciliationRule.TOLERANCE,
    ),
    _m(
        "working_capital",
        "Working capital",
        "Current assets less current liabilities at the period end, "
        "excluding cash and short-term debt.",
        unit=Unit.CURRENCY,
        period_type=PeriodType.INSTANT,
        bases=(Basis.REPORTED,),
        sources=_FINANCIALS,
        tolerance="0",
        rule=ReconciliationRule.TOLERANCE,
    ),
    _m(
        "net_debt",
        "Net debt",
        "Interest-bearing debt less cash and cash equivalents at the period end.",
        unit=Unit.CURRENCY,
        period_type=PeriodType.INSTANT,
        bases=(Basis.REPORTED,),
        sources=_FINANCIALS,
        tolerance="0",
        rule=ReconciliationRule.TOLERANCE,
    ),
    _m(
        "headcount",
        "Headcount",
        "Number of employees at the period end.",
        unit=Unit.COUNT,
        period_type=PeriodType.INSTANT,
        bases=(Basis.REPORTED,),
        sources=_DISCLOSED,
        tolerance="0",
        rule=ReconciliationRule.TOLERANCE,
    ),
    _m(
        "headcount_average",
        "Average headcount",
        "Average number of employees over the period.",
        unit=Unit.COUNT,
        period_type=PeriodType.DURATION,
        bases=(Basis.REPORTED,),
        sources=_DISCLOSED,
        tolerance="0",
        rule=ReconciliationRule.TOLERANCE,
    ),
    _m(
        "order_backlog",
        "Order backlog",
        "Value of orders received but not yet delivered at the period end.",
        unit=Unit.CURRENCY,
        period_type=PeriodType.INSTANT,
        bases=(Basis.REPORTED,),
        sources=_DISCLOSED,
        tolerance="0",
        rule=ReconciliationRule.TOLERANCE,
    ),
    _m(
        "churn",
        "Churn",
        "Share of customers lost over the period under the registry's stated cohort definition.",
        unit=Unit.PERCENT,
        period_type=PeriodType.DURATION,
        bases=(Basis.REPORTED,),
        sources=(SourceTier.FILING, SourceTier.COMPANY_RELEASE, SourceTier.INDUSTRY_REPORT),
        tolerance="0",
        rule=ReconciliationRule.TOLERANCE,
    ),
    _m(
        "market_size",
        "Market size",
        "Estimated annual revenue of the defined market, with the estimation method recorded.",
        unit=Unit.CURRENCY,
        period_type=PeriodType.DURATION,
        bases=(Basis.ESTIMATE,),
        sources=(SourceTier.INDUSTRY_REPORT, SourceTier.COMPANY_RELEASE, SourceTier.NEWS),
        tolerance="30",
        rule=ReconciliationRule.NONE,
    ),
)


def default_registry(*, published_at: datetime, published_by: str = "founder") -> MetricRegistry:
    return MetricRegistry(
        version=1,
        published_at=published_at,
        published_by=published_by,
        note="Provisional v1: generic definitions; refine when the reference sector (D2) is fixed.",
        metrics=DEFAULT_METRICS,
    )
