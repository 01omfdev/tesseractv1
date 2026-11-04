from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from decimal import Decimal
from enum import StrEnum
from typing import TYPE_CHECKING, Self
from uuid import NAMESPACE_URL, UUID, uuid5

from pydantic import BaseModel, ConfigDict, Field, model_validator

from cddw.source_ledger.conflicts import ConflictKey, series_key
from cddw.source_ledger.enums import ExtractionMethod, FactStatus, Unit
from cddw.source_ledger.models import Fact

from .tolerance import within_tolerance

if TYPE_CHECKING:
    from .registry import MetricRegistry

_LIVE_STATUSES = frozenset({FactStatus.PROPOSED, FactStatus.VERIFIED, FactStatus.APPROVED})
_PAGE_METHODS = frozenset({ExtractionMethod.TABLE, ExtractionMethod.TEXT, ExtractionMethod.VLM})
_COMPARABLE = frozenset({"agree", "disagree"})


class ReconciliationOutcome(StrEnum):
    AGREE = "agree"
    DISAGREE = "disagree"
    UNIT_MISMATCH = "unit_mismatch"
    CURRENCY_MISMATCH = "currency_mismatch"


class SourceReconciliation(BaseModel):
    """One series compared across the tagged (XBRL) and page (PDF-derived) sources."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    reconciliation_id: UUID
    key: ConflictKey
    outcome: ReconciliationOutcome
    tagged_fact_ids: tuple[UUID, ...] = Field(min_length=1)
    page_fact_ids: tuple[UUID, ...] = Field(min_length=1)
    tagged_values: tuple[Decimal, ...] = Field(min_length=1)
    page_values: tuple[Decimal, ...] = Field(min_length=1)
    tolerance_pct: Decimal = Field(ge=0, le=100)
    unit: Unit | None = None
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    max_difference_pct: Decimal | None = Field(default=None, ge=0)
    detail: str = Field(min_length=1)

    @model_validator(mode="after")
    def _shape(self) -> Self:
        comparable = self.outcome.value in _COMPARABLE
        if comparable and (self.unit is None or self.max_difference_pct is None):
            raise ValueError("a comparable reconciliation needs a unit and a difference")
        if not comparable and self.max_difference_pct is not None:
            raise ValueError("an incomparable reconciliation has no difference")
        if self.currency is not None and self.unit is not Unit.CURRENCY:
            raise ValueError("only a currency reconciliation carries a currency code")
        return self


def _difference_pct(left: Decimal, right: Decimal) -> Decimal:
    if left == right:
        return Decimal("0")
    denominator = max(abs(left), abs(right))
    if denominator == 0:
        return Decimal("0")
    return abs(left - right) * 100 / denominator


def _reconciliation_id(key: ConflictKey) -> UUID:
    parts = ":".join(str(part) for part in key.sort_tuple())
    return uuid5(NAMESPACE_URL, f"cddw:reconciliation:{parts}")


def _sorted_ids(facts: list[Fact]) -> tuple[UUID, ...]:
    return tuple(sorted((fact.fact_id for fact in facts), key=str))


def _sorted_values(facts: list[Fact]) -> tuple[Decimal, ...]:
    return tuple(sorted(fact.value for fact in facts))


def _record(
    key: ConflictKey,
    outcome: ReconciliationOutcome,
    tagged: list[Fact],
    page: list[Fact],
    *,
    tolerance: Decimal,
    unit: Unit | None,
    currency: str | None,
    max_difference_pct: Decimal | None,
    detail: str,
) -> SourceReconciliation:
    return SourceReconciliation(
        reconciliation_id=_reconciliation_id(key),
        key=key,
        outcome=outcome,
        tagged_fact_ids=_sorted_ids(tagged),
        page_fact_ids=_sorted_ids(page),
        tagged_values=_sorted_values(tagged),
        page_values=_sorted_values(page),
        tolerance_pct=tolerance,
        unit=unit,
        currency=currency,
        max_difference_pct=max_difference_pct,
        detail=detail,
    )


def reconcile_sources(
    facts: Iterable[Fact], registry: MetricRegistry
) -> tuple[SourceReconciliation, ...]:
    """Compare XBRL facts with page-derived facts on the same series (P2-08).

    Only live statuses are considered. Manual facts are excluded: a human-entered
    value is not a second source. One record is emitted per series that has both
    sides; its id is stable across re-runs, so the report is idempotent.
    """
    groups: dict[ConflictKey, list[Fact]] = defaultdict(list)
    for fact in facts:
        if fact.status not in _LIVE_STATUSES:
            continue
        if fact.extraction_method is not ExtractionMethod.XBRL and (
            fact.extraction_method not in _PAGE_METHODS
        ):
            continue
        groups[series_key(fact)].append(fact)

    records: list[SourceReconciliation] = []
    for key, group in groups.items():
        tagged = [fact for fact in group if fact.extraction_method is ExtractionMethod.XBRL]
        page = [fact for fact in group if fact.extraction_method is not ExtractionMethod.XBRL]
        if not tagged or not page:
            continue
        metric = registry.get(key.metric_id)
        tolerance = metric.tolerance_pct

        if any(left.unit != right.unit for left in tagged for right in page):
            units = sorted({fact.unit.value for fact in tagged + page})
            records.append(
                _record(
                    key,
                    ReconciliationOutcome.UNIT_MISMATCH,
                    tagged,
                    page,
                    tolerance=tolerance,
                    unit=None,
                    currency=None,
                    max_difference_pct=None,
                    detail=f"units {', '.join(units)} are not comparable",
                )
            )
            continue

        if tagged[0].unit is Unit.CURRENCY and any(
            left.currency != right.currency for left in tagged for right in page
        ):
            currencies = sorted(
                {fact.currency for fact in tagged + page if fact.currency is not None}
            )
            records.append(
                _record(
                    key,
                    ReconciliationOutcome.CURRENCY_MISMATCH,
                    tagged,
                    page,
                    tolerance=tolerance,
                    unit=Unit.CURRENCY,
                    currency=None,
                    max_difference_pct=None,
                    detail=f"currencies {', '.join(currencies)} are not comparable",
                )
            )
            continue

        differences = [
            _difference_pct(left.value, right.value) for left in tagged for right in page
        ]
        max_difference = max(differences)
        beyond = any(
            not within_tolerance(left.value, right.value, tolerance)
            for left in tagged
            for right in page
        )
        unit = tagged[0].unit
        currency = tagged[0].currency if unit is Unit.CURRENCY else None
        if beyond:
            outcome = ReconciliationOutcome.DISAGREE
            detail = f"max difference {max_difference}% exceeds tolerance {tolerance}%"
        else:
            outcome = ReconciliationOutcome.AGREE
            detail = f"{len(tagged)} xbrl and {len(page)} page facts agree within {tolerance}%"
        records.append(
            _record(
                key,
                outcome,
                tagged,
                page,
                tolerance=tolerance,
                unit=unit,
                currency=currency,
                max_difference_pct=max_difference,
                detail=detail,
            )
        )

    return tuple(sorted(records, key=lambda record: str(record.reconciliation_id)))

# Type guard for cross-source validation
if source_data is None:
    return []
