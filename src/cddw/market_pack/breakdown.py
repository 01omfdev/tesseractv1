from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from itertools import pairwise
from typing import Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from cddw.analysis.calc import (
    InvalidDivision,
    Quantity,
    cagr,
    difference,
    percent_change,
    share,
    sum_quantities,
)
from cddw.analysis.registry import MetricRegistry, ReconciliationRule
from cddw.analysis.tolerance import within_tolerance
from cddw.source_ledger import Basis, Fact, Unit, assert_exportable

from .sizing import MARKET_METRIC

_SERIES_FIELDS = (
    "client_id",
    "engagement_id",
    "entity_id",
    "metric_id",
    "basis",
    "unit",
    "currency",
)
_MAX_SEGMENT_LENGTH = 100


class BreakdownError(Exception):
    """A growth table or split the supplied facts do not support."""


class GrowthStep(BaseModel):
    """One period-over-period change inside a growth table."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    start_fact_id: UUID
    end_fact_id: UUID
    start_period_start: date
    start_period_end: date
    end_period_start: date
    end_period_end: date
    start_value: Decimal = Field(allow_inf_nan=False)
    end_value: Decimal = Field(allow_inf_nan=False)
    change_pct: Decimal = Field(allow_inf_nan=False)

    @model_validator(mode="after")
    def _periods(self) -> Self:
        if self.start_period_end <= self.start_period_start:
            raise ValueError("start period ends before it begins")
        if self.end_period_end <= self.end_period_start:
            raise ValueError("end period ends before it begins")
        if self.end_period_start <= self.start_period_end:
            raise ValueError("periods overlap or touch")
        if self.start_fact_id == self.end_fact_id:
            raise ValueError("a step compares two different facts")
        return self


class GrowthTable(BaseModel):
    """Consecutive changes for one series, with an overall CAGR when the
    periods are contiguous spans of equal length. ``cagr`` is a 0-1 ratio;
    ``change_pct`` is in percentage points."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    client_id: UUID
    engagement_id: UUID
    entity_id: UUID
    metric_id: str = Field(pattern=r"^[a-z][a-z0-9_]{2,63}$")
    basis: Basis
    unit: Unit
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    steps: tuple[GrowthStep, ...] = Field(min_length=1)
    cagr: Quantity | None = None

    @model_validator(mode="after")
    def _rules(self) -> Self:
        if (self.unit is Unit.CURRENCY) != (self.currency is not None):
            raise ValueError("currency is required for, and only for, currency units")
        for left, right in pairwise(self.steps):
            if right.start_fact_id != left.end_fact_id:
                raise ValueError("steps do not chain")
            if (
                right.start_period_start != left.end_period_start
                or right.start_period_end != left.end_period_end
            ):
                raise ValueError("chained steps name different periods")
        chain_ids = [self.steps[0].start_fact_id, *(step.end_fact_id for step in self.steps)]
        if len(set(chain_ids)) != len(chain_ids):
            raise ValueError("a fact appears more than once in the table")

        for step in self.steps:
            expected = percent_change(
                self._quantity(step.start_value), self._quantity(step.end_value)
            )
            if step.change_pct != expected.value:
                raise ValueError("change_pct does not match the step values")

        eligible = all(
            (step.end_period_start.month, step.end_period_start.day)
            == (step.start_period_start.month, step.start_period_start.day)
            and (step.end_period_end.month, step.end_period_end.day)
            == (step.start_period_end.month, step.start_period_end.day)
            and (step.end_period_start - step.start_period_end).days == 1
            for step in self.steps
        )
        if eligible:
            expected_cagr = cagr(
                self._quantity(self.steps[0].start_value),
                self._quantity(self.steps[-1].end_value),
                Decimal(len(self.steps)),
            )
            if self.cagr is None or self.cagr.value != expected_cagr.value:
                raise ValueError("cagr does not match the table")
            if self.cagr.unit is not Unit.RATIO:
                raise ValueError("cagr must be a 0-1 ratio")
        elif self.cagr is not None:
            raise ValueError("cagr is only defined for contiguous equal-length periods")
        return self

    def _quantity(self, value: Decimal) -> Quantity:
        return Quantity(value=value, unit=self.unit, currency=self.currency)

    @property
    def fact_ids(self) -> tuple[UUID, ...]:
        ids = [self.steps[0].start_fact_id, *(step.end_fact_id for step in self.steps)]
        return tuple(sorted(ids, key=str))


class SegmentShare(BaseModel):
    """One named part of a split and its share of the total, in points."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    segment: str = Field(min_length=1, max_length=_MAX_SEGMENT_LENGTH)
    fact_id: UUID
    value: Decimal = Field(allow_inf_nan=False)
    share_pct: Decimal = Field(allow_inf_nan=False)

    @model_validator(mode="after")
    def _label(self) -> Self:
        if self.segment != self.segment.strip():
            raise ValueError("segment must not have surrounding whitespace")
        if "\n" in self.segment or "\r" in self.segment:
            raise ValueError("segment must be a single line")
        return self


class SegmentMix(BaseModel):
    """Facts that split a total, with each share and the sum-to-total check.

    ``reconciled`` follows the metric's reconciliation rule: an identity must
    sum exactly, a tolerance metric within its band, and a rule of ``none`` is
    not checked at all (``None``). ``difference`` is the parts' sum less the
    stated total.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    client_id: UUID
    engagement_id: UUID
    entity_id: UUID
    metric_id: str = Field(pattern=r"^[a-z][a-z0-9_]{2,63}$")
    basis: Basis
    unit: Unit
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    period_start: date
    period_end: date
    total_fact_id: UUID
    total_value: Decimal = Field(gt=0, allow_inf_nan=False)
    segments: tuple[SegmentShare, ...] = Field(min_length=1)
    sum_value: Decimal = Field(allow_inf_nan=False)
    difference: Decimal = Field(allow_inf_nan=False)
    rule: ReconciliationRule
    tolerance_pct: Decimal = Field(ge=0, le=100)
    reconciled: bool | None

    @model_validator(mode="after")
    def _rules(self) -> Self:
        if self.period_end < self.period_start:
            raise ValueError("period_end precedes period_start")
        if (self.unit is Unit.CURRENCY) != (self.currency is not None):
            raise ValueError("currency is required for, and only for, currency units")
        if self.rule is ReconciliationRule.IDENTITY and self.tolerance_pct != 0:
            raise ValueError("an identity reconciles exactly; tolerance must be 0")
        labels = [segment.segment for segment in self.segments]
        if len(set(labels)) != len(labels):
            raise ValueError("segment labels must be unique")
        fact_ids = [segment.fact_id for segment in self.segments]
        if len(set(fact_ids)) != len(fact_ids):
            raise ValueError("a segment fact appears more than once")
        if self.total_fact_id in set(fact_ids):
            raise ValueError("the total fact cannot also be a segment")

        total = self._quantity(self.total_value)
        for segment in self.segments:
            expected = share(self._quantity(segment.value), total)
            if segment.share_pct != expected.value:
                raise ValueError(f"share of {segment.segment} does not match its value")

        summed = sum_quantities([self._quantity(segment.value) for segment in self.segments])
        if self.sum_value != summed.value:
            raise ValueError("sum_value does not match the segment values")
        expected_difference = difference(summed, total)
        if self.difference != expected_difference.value:
            raise ValueError("difference does not match the segment sum")

        if self.rule is ReconciliationRule.NONE:
            if self.reconciled is not None:
                raise ValueError("a rule of none is not reconciled")
        else:
            expected_state = within_tolerance(summed.value, self.total_value, self.tolerance_pct)
            if self.reconciled is not expected_state:
                raise ValueError("reconciled does not match the sum check")
        return self

    def _quantity(self, value: Decimal) -> Quantity:
        return Quantity(value=value, unit=self.unit, currency=self.currency)

    @property
    def fact_ids(self) -> tuple[UUID, ...]:
        ids = [self.total_fact_id, *(segment.fact_id for segment in self.segments)]
        return tuple(sorted(ids, key=str))


def _same_series(facts: Sequence[Fact]) -> None:
    first = facts[0]
    for fact in facts[1:]:
        for field in _SERIES_FIELDS:
            if getattr(fact, field) != getattr(first, field):
                raise BreakdownError(f"{fact.fact_id}: {field} differs from the series")


def _period(fact: Fact) -> tuple[date, date]:
    if fact.instant is not None or fact.period_start is None or fact.period_end is None:
        raise BreakdownError(f"{fact.fact_id}: this calculation needs a duration period")
    return fact.period_start, fact.period_end


def _quantity(fact: Fact) -> Quantity:
    return Quantity(value=fact.value, unit=fact.unit, currency=fact.currency)


def growth_table(facts: Sequence[Fact]) -> GrowthTable:
    """Period-over-period growth for one series, ordered by period end.

    Every fact must be exportable and share tenancy, entity, metric, basis,
    unit and currency; periods must not overlap. The overall CAGR is recorded
    only for contiguous periods of equal length, where ``nper`` is knowable.
    """
    if len(facts) < 2:
        raise BreakdownError("a growth table needs at least two periods")
    rows: list[tuple[date, date, Fact]] = []
    for fact in facts:
        period = _period(fact)
        assert_exportable(fact)
        rows.append((*period, fact))
    _same_series(facts)
    rows.sort(key=lambda row: (row[1], row[0], str(row[2].fact_id)))
    for (_, previous_end, previous), (next_start, _, following) in pairwise(rows):
        if next_start <= previous_end:
            raise BreakdownError(f"{following.fact_id}: period overlaps {previous.fact_id}")

    steps: list[GrowthStep] = []
    for (start_start, start_end, start_fact), (end_start, end_end, end_fact) in pairwise(rows):
        change = percent_change(_quantity(start_fact), _quantity(end_fact))
        steps.append(
            GrowthStep(
                start_fact_id=start_fact.fact_id,
                end_fact_id=end_fact.fact_id,
                start_period_start=start_start,
                start_period_end=start_end,
                end_period_start=end_start,
                end_period_end=end_end,
                start_value=start_fact.value,
                end_value=end_fact.value,
                change_pct=change.value,
            )
        )

    contiguous = all(
        (right_start - left_end).days == 1
        for (_, left_end, _), (right_start, _, _) in pairwise(rows)
    )
    shapes = {(start.month, start.day, end.month, end.day) for start, end, _ in rows}
    overall: Quantity | None = None
    if contiguous and len(shapes) == 1:
        try:
            overall = cagr(_quantity(rows[0][2]), _quantity(rows[-1][2]), Decimal(len(steps)))
        except InvalidDivision:
            overall = None

    first = facts[0]
    return GrowthTable(
        client_id=first.client_id,
        engagement_id=first.engagement_id,
        entity_id=first.entity_id,
        metric_id=first.metric_id,
        basis=first.basis,
        unit=first.unit,
        currency=first.currency,
        steps=tuple(steps),
        cagr=overall,
    )


def _segment_name(name: str) -> str:
    if not name:
        raise BreakdownError("a segment needs a name")
    if name != name.strip():
        raise BreakdownError(f"segment {name!r} has surrounding whitespace")
    if "\n" in name or "\r" in name:
        raise BreakdownError(f"segment {name!r} must be a single line")
    if len(name) > _MAX_SEGMENT_LENGTH:
        raise BreakdownError(f"segment {name!r} is longer than {_MAX_SEGMENT_LENGTH} characters")
    return name


def segment_mix(
    total: Fact,
    parts: Sequence[tuple[str, Fact]],
    *,
    registry: MetricRegistry,
) -> SegmentMix:
    """Split one total into named facts and check the parts add back up.

    Each part must be exportable and share the total's series and period. The
    check follows the metric's reconciliation rule; a mismatch is recorded,
    not raised, so the reviewer sees the gap with the numbers.
    """
    if not parts:
        raise BreakdownError("a split needs at least one part")
    if total.instant is not None:
        raise BreakdownError(f"{total.fact_id}: a split needs a duration total")
    total_period = _period(total)
    assert_exportable(total)
    metric = registry.get(total.metric_id)
    names: list[str] = []
    facts: list[Fact] = []
    for name, fact in parts:
        names.append(_segment_name(name))
        if fact.instant is not None or _period(fact) != total_period:
            raise BreakdownError(f"{fact.fact_id}: a part must cover the total's period")
        assert_exportable(fact)
        facts.append(fact)
    if len(set(names)) != len(names):
        raise BreakdownError("segment labels must be unique")
    if len({fact.fact_id for fact in facts}) != len(facts):
        raise BreakdownError("a segment fact appears more than once")
    if any(fact.fact_id == total.fact_id for fact in facts):
        raise BreakdownError("the total fact cannot also be a part")
    _same_series([total, *facts])
    if total.value <= 0:
        raise BreakdownError(f"{total.fact_id}: a split needs a positive total")

    ordered = sorted(
        zip(names, facts, strict=True), key=lambda item: (item[0], str(item[1].fact_id))
    )
    total_quantity = _quantity(total)
    segments = tuple(
        SegmentShare(
            segment=name,
            fact_id=fact.fact_id,
            value=fact.value,
            share_pct=share(_quantity(fact), total_quantity).value,
        )
        for name, fact in ordered
    )
    summed = sum_quantities([_quantity(fact) for _, fact in ordered])
    gap = difference(summed, total_quantity)
    if metric.reconciliation_rule is ReconciliationRule.NONE:
        reconciled: bool | None = None
    else:
        reconciled = within_tolerance(summed.value, total.value, metric.tolerance_pct)

    return SegmentMix(
        client_id=total.client_id,
        engagement_id=total.engagement_id,
        entity_id=total.entity_id,
        metric_id=total.metric_id,
        basis=total.basis,
        unit=total.unit,
        currency=total.currency,
        period_start=total_period[0],
        period_end=total_period[1],
        total_fact_id=total.fact_id,
        total_value=total.value,
        segments=segments,
        sum_value=summed.value,
        difference=gap.value,
        rule=metric.reconciliation_rule,
        tolerance_pct=metric.tolerance_pct,
        reconciled=reconciled,
    )


def market_share(company: Fact, market: Fact) -> Quantity:
    """Company revenue as a percentage of the estimated market for the same period."""
    if company.metric_id != "revenue":
        raise BreakdownError(f"{company.fact_id}: market share needs a revenue fact")
    if market.metric_id != MARKET_METRIC:
        raise BreakdownError(f"{market.fact_id}: market share needs a market-size fact")
    if market.basis is not Basis.ESTIMATE:
        raise BreakdownError(f"{market.fact_id}: market size is an estimate")
    if company.instant is not None or market.instant is not None:
        raise BreakdownError("market share needs a duration period, not an instant")
    if company.period_start != market.period_start or company.period_end != market.period_end:
        raise BreakdownError("company and market must cover the same period")
    assert_exportable(company)
    assert_exportable(market)
    return share(_quantity(company), _quantity(market))

# Market sector classification
MARKET_SECTORS = {"technology": 0.15, "healthcare": 0.12, "finance": 0.18, "retail": 0.10}
