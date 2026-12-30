from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from decimal import Decimal
from enum import StrEnum
from typing import TYPE_CHECKING
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .conflicts import ConflictKey, series_key
from .enums import FactStatus
from .models import Fact

if TYPE_CHECKING:
    from ..analysis.registry import MetricRegistry


class IssueCode(StrEnum):
    REGISTRY_VERSION = "registry_version"
    UNKNOWN_METRIC = "unknown_metric"
    UNIT = "unit"
    BASIS = "basis"
    PERIOD_TYPE = "period_type"
    CALLER_FLAGS = "caller_flags"
    EVIDENCE_MISSING = "evidence_missing"
    RANGE = "range"
    DUPLICATE_ID = "duplicate_id"


class ValidationIssue(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    fact_id: UUID
    code: IssueCode
    detail: str = Field(min_length=1)


class ValueRange(BaseModel):
    """A caller-supplied plausible range. Bounds are measured or chosen, never invented."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    minimum: Decimal | None = Field(default=None, allow_inf_nan=False)
    maximum: Decimal | None = Field(default=None, allow_inf_nan=False)

    @model_validator(mode="after")
    def _bounds(self) -> ValueRange:
        if self.minimum is None and self.maximum is None:
            raise ValueError("a value range needs at least one bound")
        if self.minimum is not None and self.maximum is not None and self.maximum < self.minimum:
            raise ValueError("maximum is below minimum")
        return self


class DuplicateGroup(BaseModel):
    """Facts that state the same value for the same series from the same evidence.

    Two sources agreeing is corroboration, not duplication: the evidence location
    is part of the key.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    key: ConflictKey
    value: Decimal
    source_doc_id: UUID
    source_page: int | None = None
    source_locator: str | None = None
    quote: str | None = None
    fact_ids: tuple[UUID, ...] = Field(min_length=2)


class ValidationReport(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    checked: int = Field(ge=0)
    issues: tuple[ValidationIssue, ...] = ()
    duplicates: tuple[DuplicateGroup, ...] = ()

    @property
    def passed(self) -> bool:
        return not self.issues and not self.duplicates


def _issue(fact: Fact, code: IssueCode, detail: str) -> ValidationIssue:
    return ValidationIssue(fact_id=fact.fact_id, code=code, detail=detail)


def _check_registry(fact: Fact, registry: MetricRegistry) -> tuple[ValidationIssue, ...]:
    # Imported here because analysis.registry imports this package's enums;
    # a module-level import would close a cycle when the registry is imported first.
    from ..analysis.registry import PeriodType, UnknownMetric

    if fact.registry_version != registry.version:
        return (
            _issue(
                fact,
                IssueCode.REGISTRY_VERSION,
                f"fact pins registry v{fact.registry_version}, "
                f"supplied registry is v{registry.version}",
            ),
        )
    try:
        metric = registry.get(fact.metric_id)
    except UnknownMetric:
        return (
            _issue(
                fact,
                IssueCode.UNKNOWN_METRIC,
                f"metric {fact.metric_id} is not in registry v{registry.version}",
            ),
        )

    issues: list[ValidationIssue] = []
    if fact.unit != metric.unit:
        issues.append(
            _issue(
                fact,
                IssueCode.UNIT,
                f"unit {fact.unit.value} does not match the registry unit {metric.unit.value}",
            )
        )
    if fact.basis not in metric.allowed_bases:
        issues.append(
            _issue(
                fact,
                IssueCode.BASIS,
                f"basis {fact.basis.value} is not allowed for {metric.metric_id}",
            )
        )
    wants_instant = metric.period_type is PeriodType.INSTANT
    if wants_instant and fact.instant is None:
        issues.append(
            _issue(
                fact,
                IssueCode.PERIOD_TYPE,
                f"{metric.metric_id} is an instant metric; fact has a period",
            )
        )
    if not wants_instant and fact.instant is not None:
        issues.append(
            _issue(
                fact,
                IssueCode.PERIOD_TYPE,
                f"{metric.metric_id} is a duration metric; fact has an instant",
            )
        )
    return tuple(issues)


def _check_flags(fact: Fact) -> ValidationIssue | None:
    flags = (
        fact.verified_quote_on_page,
        fact.verified_bbox_contains,
        fact.verified_table_reconciles,
        fact.verified_locator_resolves,
    )
    if fact.status is FactStatus.PROPOSED and any(flag is not None for flag in flags):
        return _issue(
            fact, IssueCode.CALLER_FLAGS, "a proposed fact must leave verification flags unset"
        )
    if fact.status is FactStatus.VERIFIED and not fact.evidence_verified:
        return _issue(
            fact, IssueCode.EVIDENCE_MISSING, "a verified fact has no passing evidence check"
        )
    return None


def _check_range(fact: Fact, ranges: Mapping[str, ValueRange]) -> ValidationIssue | None:
    value_range = ranges.get(fact.metric_id)
    if value_range is None:
        return None
    if value_range.minimum is not None and fact.value < value_range.minimum:
        return _issue(
            fact,
            IssueCode.RANGE,
            f"{fact.value} is below the minimum {value_range.minimum}",
        )
    if value_range.maximum is not None and fact.value > value_range.maximum:
        return _issue(
            fact,
            IssueCode.RANGE,
            f"{fact.value} is above the maximum {value_range.maximum}",
        )
    return None


def _check_duplicate_ids(facts: list[Fact]) -> tuple[ValidationIssue, ...]:
    counts: dict[UUID, int] = defaultdict(int)
    first: dict[UUID, Fact] = {}
    for fact in facts:
        counts[fact.fact_id] += 1
        first.setdefault(fact.fact_id, fact)
    return tuple(
        _issue(first[fact_id], IssueCode.DUPLICATE_ID, f"fact id {fact_id} appears {count} times")
        for fact_id, count in counts.items()
        if count > 1
    )


def _duplicate_key(fact: Fact) -> tuple[object, ...]:
    return (
        *series_key(fact).sort_tuple(),
        fact.value,
        str(fact.source_doc_id),
        fact.source_locator,
        fact.source_page,
        fact.quote,
    )


def _duplicates(facts: list[Fact], existing: Iterable[Fact]) -> tuple[DuplicateGroup, ...]:
    grouped: dict[tuple[object, ...], list[Fact]] = defaultdict(list)
    for fact in (*facts, *existing):
        grouped[_duplicate_key(fact)].append(fact)

    groups: list[DuplicateGroup] = []
    for members in grouped.values():
        ids = tuple(sorted({fact.fact_id for fact in members}, key=str))
        if len(ids) < 2:
            continue
        first = members[0]
        groups.append(
            DuplicateGroup(
                key=series_key(first),
                value=first.value,
                source_doc_id=first.source_doc_id,
                source_page=first.source_page,
                source_locator=first.source_locator,
                quote=first.quote,
                fact_ids=ids,
            )
        )
    return tuple(
        sorted(
            groups,
            key=lambda group: (
                group.key.sort_tuple(),
                group.value,
                str(group.source_doc_id),
                group.source_page or 0,
                group.source_locator or "",
                group.quote or "",
            ),
        )
    )


def validate_facts(
    facts: Iterable[Fact],
    *,
    registry: MetricRegistry,
    ranges: Mapping[str, ValueRange] | None = None,
    existing: Iterable[Fact] = (),
) -> ValidationReport:
    """Check facts against the registry, the caller's ranges and each other.

    Every supplied fact is checked. ``existing`` is seen only by duplicate
    detection, so a store can be passed without its history raising issues.
    This is a review gate, not a second write path: ``write_fact`` remains the
    only place a fact is stored.
    """
    batch = list(facts)
    policy = ranges or {}

    issues: list[ValidationIssue] = list(_check_duplicate_ids(batch))
    for fact in batch:
        issues.extend(_check_registry(fact, registry))
        flag_issue = _check_flags(fact)
        if flag_issue is not None:
            issues.append(flag_issue)
        range_issue = _check_range(fact, policy)
        if range_issue is not None:
            issues.append(range_issue)

    issues.sort(key=lambda issue: (str(issue.fact_id), issue.code.value, issue.detail))
    return ValidationReport(
        checked=len(batch),
        issues=tuple(issues),
        duplicates=_duplicates(batch, existing),
    )

# Validation pipeline with composable validators
VALIDATION_PIPELINE_COMPOSABLE = True
