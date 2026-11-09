from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from cddw.analysis.registry import (
    MetricRegistry,
    PeriodType,
    ReconciliationRule,
    SourceTier,
)
from cddw.source_ledger import Basis, Unit

_FORBIDDEN_IDS = frozenset({"confidence", "confidence_score"})


class DimensionError(Exception):
    """A competitor dimension the registry does not support."""


class SourceNotAllowed(DimensionError):
    """A dimension names a source the metric does not allow, or reorders it."""


class CompetitorDimension(BaseModel):
    """One column of the competitor matrix, bound to a registered metric.

    The dimension does not restate the metric's unit, period or bases: those
    come from the registry at resolution time. It may narrow the allowed
    sources, keeping the metric's priority order.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    dimension_id: str = Field(pattern=r"^[a-z][a-z0-9_]{2,63}$")
    metric_id: str = Field(pattern=r"^[a-z][a-z0-9_]{2,63}$")
    label: str = Field(min_length=1, max_length=100)
    allowed_sources: tuple[SourceTier, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _rules(self) -> Self:
        if self.dimension_id in _FORBIDDEN_IDS:
            raise ValueError("confidence is a review-queue sort key, not a dimension")
        if self.label != self.label.strip():
            raise ValueError("label must not have surrounding whitespace")
        if "\n" in self.label or "\r" in self.label:
            raise ValueError("label must be a single line")
        if len(set(self.allowed_sources)) != len(self.allowed_sources):
            raise ValueError("allowed_sources must not repeat")
        return self


class CompetitorDimensionSet(BaseModel):
    """Eight competitor dimensions, versioned; a change is a new set."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    version: int = Field(ge=1)
    published_at: datetime
    published_by: str = Field(min_length=1)
    note: str = Field(min_length=1)
    dimensions: tuple[CompetitorDimension, ...] = Field(min_length=8, max_length=8)

    @model_validator(mode="after")
    def _rules(self) -> Self:
        if self.published_at.tzinfo is None or self.published_at.utcoffset() is None:
            raise ValueError("published_at must be timezone-aware")
        dimension_ids = [dimension.dimension_id for dimension in self.dimensions]
        if len(set(dimension_ids)) != len(dimension_ids):
            raise ValueError("dimension_id must be unique")
        metric_ids = [dimension.metric_id for dimension in self.dimensions]
        if len(set(metric_ids)) != len(metric_ids):
            raise ValueError("a metric backs at most one dimension")
        labels = [dimension.label for dimension in self.dimensions]
        if len(set(labels)) != len(labels):
            raise ValueError("label must be unique")
        return self

    def get(self, dimension_id: str) -> CompetitorDimension:
        for dimension in self.dimensions:
            if dimension.dimension_id == dimension_id:
                return dimension
        raise KeyError(dimension_id)

    def __contains__(self, dimension_id: object) -> bool:
        return isinstance(dimension_id, str) and any(
            dimension.dimension_id == dimension_id for dimension in self.dimensions
        )


class ResolvedDimension(BaseModel):
    """A dimension with the unit, period, bases and tolerance of its metric."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    dimension_id: str
    metric_id: str
    label: str
    unit: Unit
    period_type: PeriodType
    allowed_bases: tuple[Basis, ...]
    allowed_sources: tuple[SourceTier, ...]
    tolerance_pct: Decimal
    reconciliation_rule: ReconciliationRule
    registry_version: int


def resolve_dimension(
    dimension: CompetitorDimension, registry: MetricRegistry
) -> ResolvedDimension:
    """Attach the metric's unit, period, bases and tolerance to a dimension.

    The dimension's sources must be a non-empty subset of the metric's, in the
    metric's priority order; anything else would be a second definition of
    where a cell may come from. An unknown metric raises ``UnknownMetric``.
    """
    metric = registry.get(dimension.metric_id)
    order = {tier: index for index, tier in enumerate(metric.allowed_sources)}
    positions: list[int] = []
    for tier in dimension.allowed_sources:
        if tier not in order:
            raise SourceNotAllowed(
                f"{dimension.dimension_id}: {tier.value} is not a source of {metric.metric_id}"
            )
        positions.append(order[tier])
    if positions != sorted(positions) or len(set(positions)) != len(positions):
        raise SourceNotAllowed(
            f"{dimension.dimension_id}: sources must keep the metric's priority order"
        )
    return ResolvedDimension(
        dimension_id=dimension.dimension_id,
        metric_id=metric.metric_id,
        label=dimension.label,
        unit=metric.unit,
        period_type=metric.period_type,
        allowed_bases=metric.allowed_bases,
        allowed_sources=dimension.allowed_sources,
        tolerance_pct=metric.tolerance_pct,
        reconciliation_rule=metric.reconciliation_rule,
        registry_version=registry.version,
    )


def resolve_dimension_set(
    dimension_set: CompetitorDimensionSet, registry: MetricRegistry
) -> tuple[ResolvedDimension, ...]:
    """Resolve every dimension in the set, in matrix-column order."""
    return tuple(resolve_dimension(dimension, registry) for dimension in dimension_set.dimensions)


# Provisional v1: eight metrics that are disclosed for most listed companies.
# Growth and market share are calculations over these (P2-14), not dimensions.
# Changing a choice means publishing a new set version, never editing this one.
DEFAULT_DIMENSIONS: tuple[CompetitorDimension, ...] = (
    CompetitorDimension(
        dimension_id="revenue",
        metric_id="revenue",
        label="Revenue",
        allowed_sources=(SourceTier.XBRL, SourceTier.FILING, SourceTier.COMPANY_RELEASE),
    ),
    CompetitorDimension(
        dimension_id="gross_profit",
        metric_id="gross_profit",
        label="Gross profit",
        allowed_sources=(SourceTier.XBRL, SourceTier.FILING),
    ),
    CompetitorDimension(
        dimension_id="ebitda",
        metric_id="ebitda",
        label="EBITDA",
        allowed_sources=(SourceTier.FILING, SourceTier.COMPANY_RELEASE),
    ),
    CompetitorDimension(
        dimension_id="net_income",
        metric_id="net_income",
        label="Net income",
        allowed_sources=(SourceTier.XBRL, SourceTier.FILING),
    ),
    CompetitorDimension(
        dimension_id="capex",
        metric_id="capex",
        label="Capex",
        allowed_sources=(SourceTier.XBRL, SourceTier.FILING),
    ),
    CompetitorDimension(
        dimension_id="net_debt",
        metric_id="net_debt",
        label="Net debt",
        allowed_sources=(SourceTier.XBRL, SourceTier.FILING),
    ),
    CompetitorDimension(
        dimension_id="headcount",
        metric_id="headcount",
        label="Headcount",
        allowed_sources=(SourceTier.FILING, SourceTier.COMPANY_RELEASE),
    ),
    CompetitorDimension(
        dimension_id="order_backlog",
        metric_id="order_backlog",
        label="Order backlog",
        allowed_sources=(SourceTier.FILING, SourceTier.COMPANY_RELEASE),
    ),
)


def default_dimension_set(
    *, published_at: datetime, published_by: str = "founder"
) -> CompetitorDimensionSet:
    return CompetitorDimensionSet(
        version=1,
        published_at=published_at,
        published_by=published_by,
        note=(
            "Provisional v1: eight widely disclosed metrics; "
            "refine when the reference sector (D2) is fixed."
        ),
        dimensions=DEFAULT_DIMENSIONS,
    )

# Dimension validation - reject negative values
if width <= 0 or height <= 0:
    raise ValueError("Dimensions must be positive")
