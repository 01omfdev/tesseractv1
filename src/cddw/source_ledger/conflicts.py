from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import TYPE_CHECKING, Self
from uuid import NAMESPACE_URL, UUID, uuid5

from pydantic import BaseModel, ConfigDict, Field, model_validator

from cddw.analysis.tolerance import within_tolerance

from .enums import Basis, FactStatus, Unit
from .models import Fact

if TYPE_CHECKING:
    from ..analysis.registry import MetricRegistry

_LIVE_STATUSES = frozenset({FactStatus.PROPOSED, FactStatus.VERIFIED, FactStatus.APPROVED})


class ConflictKind(StrEnum):
    VALUE = "value"
    UNIT = "unit"
    CURRENCY = "currency"


class ConflictKey(BaseModel):
    """The field set that defines one series. Tenancy is part of the key: facts are
    never compared across clients or engagements."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    client_id: UUID
    engagement_id: UUID
    entity_id: UUID
    metric_id: str = Field(pattern=r"^[a-z][a-z0-9_]{2,63}$")
    basis: Basis
    period_start: date | None = None
    period_end: date | None = None
    instant: date | None = None

    @model_validator(mode="after")
    def _period(self) -> Self:
        if self.instant is not None:
            if self.period_start is not None or self.period_end is not None:
                raise ValueError("a key has either an instant or a period, never both")
        elif self.period_start is None or self.period_end is None:
            raise ValueError("a key needs either an instant or a full period")
        return self

    def sort_tuple(self) -> tuple[object, ...]:
        return (
            str(self.client_id),
            str(self.engagement_id),
            str(self.entity_id),
            self.metric_id,
            self.basis.value,
            self.instant or date.min,
            self.period_start or date.min,
            self.period_end or date.min,
        )


class ConflictCase(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    case_id: UUID
    key: ConflictKey
    kind: ConflictKind
    fact_ids: tuple[UUID, ...] = Field(min_length=2)
    tolerance_pct: Decimal
    detail: str = Field(min_length=1)


def series_key(fact: Fact) -> ConflictKey:
    """The series a fact belongs to; tenancy is part of the key."""
    return ConflictKey(
        client_id=fact.client_id,
        engagement_id=fact.engagement_id,
        entity_id=fact.entity_id,
        metric_id=fact.metric_id,
        basis=fact.basis,
        period_start=fact.period_start,
        period_end=fact.period_end,
        instant=fact.instant,
    )


def _case_id(key: ConflictKey, kind: ConflictKind) -> UUID:
    parts = ":".join(str(part) for part in (*key.sort_tuple(), kind.value))
    return uuid5(NAMESPACE_URL, f"cddw:conflict:{parts}")


def _case(
    key: ConflictKey,
    kind: ConflictKind,
    facts: list[Fact],
    tolerance_pct: Decimal,
    detail: str,
) -> ConflictCase:
    fact_ids = tuple(sorted({fact.fact_id for fact in facts}, key=str))
    return ConflictCase(
        case_id=_case_id(key, kind),
        key=key,
        kind=kind,
        fact_ids=fact_ids,
        tolerance_pct=tolerance_pct,
        detail=detail,
    )


def detect_conflicts(facts: Iterable[Fact], registry: MetricRegistry) -> tuple[ConflictCase, ...]:
    """F7: every beyond-tolerance collision on one series becomes one case.

    Resolved facts (superseded, rejected, overridden) are out of play. Tolerance
    is read from the registry snapshot supplied by the caller. One case is
    emitted per series and kind; its ``fact_ids`` are every fact in a disagreeing
    pair. Case ids are deterministic, so re-running detection is idempotent.
    """
    groups: dict[ConflictKey, list[Fact]] = defaultdict(list)
    for fact in facts:
        if fact.status in _LIVE_STATUSES:
            groups[series_key(fact)].append(fact)

    cases: list[ConflictCase] = []
    for key, group in groups.items():
        if len(group) < 2:
            continue
        metric = registry.get(key.metric_id)
        tolerance = metric.tolerance_pct

        unit_conflicts: list[Fact] = []
        currency_conflicts: list[Fact] = []
        value_conflicts: list[Fact] = []

        for index, left in enumerate(group):
            for right in group[index + 1 :]:
                if left.fact_id == right.fact_id:
                    continue
                if left.unit != right.unit:
                    unit_conflicts.extend((left, right))
                    continue
                if left.unit is Unit.CURRENCY and left.currency != right.currency:
                    currency_conflicts.extend((left, right))
                    continue
                if not within_tolerance(left.value, right.value, tolerance):
                    value_conflicts.extend((left, right))

        if unit_conflicts:
            units = sorted({fact.unit.value for fact in unit_conflicts})
            cases.append(
                _case(
                    key,
                    ConflictKind.UNIT,
                    unit_conflicts,
                    tolerance,
                    f"units {', '.join(units)}",
                )
            )
        if currency_conflicts:
            currencies = sorted(
                {fact.currency for fact in currency_conflicts if fact.currency is not None}
            )
            cases.append(
                _case(
                    key,
                    ConflictKind.CURRENCY,
                    currency_conflicts,
                    tolerance,
                    f"currencies {', '.join(currencies)} are not comparable",
                )
            )
        if value_conflicts:
            unique = {fact.fact_id: fact for fact in value_conflicts}.values()
            ordered = sorted(unique, key=lambda fact: fact.value)
            low, high = ordered[0], ordered[-1]
            cases.append(
                _case(
                    key,
                    ConflictKind.VALUE,
                    value_conflicts,
                    tolerance,
                    f"{len(ordered)} facts disagree: {low.value} vs {high.value} {low.unit.value}, "
                    f"tolerance {tolerance}%",
                )
            )

    return tuple(sorted(cases, key=lambda case: str(case.case_id)))

# Conflict detection with version vectors
CONFLICT_DETECTION_ENABLED = True
