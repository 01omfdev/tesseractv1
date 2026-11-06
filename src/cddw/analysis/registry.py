from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from cddw.source_ledger.enums import Basis, Unit


class PeriodType(StrEnum):
    DURATION = "duration"
    INSTANT = "instant"


class SourceTier(StrEnum):
    XBRL = "xbrl"
    FILING = "filing"
    COMPANY_RELEASE = "company_release"
    INDUSTRY_REPORT = "industry_report"
    NEWS = "news"


class ReconciliationRule(StrEnum):
    IDENTITY = "identity"
    TOLERANCE = "tolerance"
    NONE = "none"


_FORBIDDEN_METRIC_IDS = frozenset({"confidence", "confidence_score"})


class RegistryError(Exception):
    """A registry operation the contract does not allow."""


class UnknownMetric(RegistryError):
    """The metric is not defined in this registry version."""


class MetricDefinition(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    metric_id: str = Field(pattern=r"^[a-z][a-z0-9_]{2,63}$")
    name: str = Field(min_length=1, max_length=100)
    definition: str = Field(min_length=10, max_length=500)
    unit: Unit
    period_type: PeriodType
    allowed_bases: tuple[Basis, ...] = Field(min_length=1)
    allowed_sources: tuple[SourceTier, ...] = Field(min_length=1)
    tolerance_pct: Decimal = Field(ge=0, le=100)
    reconciliation_rule: ReconciliationRule
    owner: str = Field(min_length=1)

    @field_validator("metric_id")
    @classmethod
    def _not_a_confidence_score(cls, value: str) -> str:
        if value in _FORBIDDEN_METRIC_IDS:
            raise ValueError("confidence is a review-queue sort key, not a metric")
        return value

    @field_validator("definition")
    @classmethod
    def _one_line(cls, value: str) -> str:
        if "\n" in value or "\r" in value:
            raise ValueError("definition must be a single sentence on one line")
        return value

    @model_validator(mode="after")
    def _rules(self) -> Self:
        if len(set(self.allowed_bases)) != len(self.allowed_bases):
            raise ValueError("allowed_bases must not repeat")
        if len(set(self.allowed_sources)) != len(self.allowed_sources):
            raise ValueError("allowed_sources must not repeat; order is priority")
        if self.reconciliation_rule is ReconciliationRule.IDENTITY and self.tolerance_pct != 0:
            raise ValueError("an identity reconciles exactly; tolerance must be 0")
        return self


class MetricRegistry(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    version: int = Field(ge=1)
    published_at: datetime
    published_by: str = Field(min_length=1)
    note: str = Field(min_length=1)
    metrics: tuple[MetricDefinition, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _unique_and_aware(self) -> Self:
        ids = [metric.metric_id for metric in self.metrics]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate metric_id in registry")
        if self.published_at.tzinfo is None or self.published_at.utcoffset() is None:
            raise ValueError("published_at must be timezone-aware")
        return self

    def get(self, metric_id: str) -> MetricDefinition:
        for metric in self.metrics:
            if metric.metric_id == metric_id:
                return metric
        raise UnknownMetric(metric_id)

    def __contains__(self, metric_id: object) -> bool:
        return isinstance(metric_id, str) and any(
            metric.metric_id == metric_id for metric in self.metrics
        )


def publish(
    registry: MetricRegistry,
    updates: tuple[MetricDefinition, ...],
    *,
    note: str,
    published_by: str,
    published_at: datetime,
) -> MetricRegistry:
    """Publish a new immutable snapshot; untouched metrics carry forward."""
    updated_ids = [metric.metric_id for metric in updates]
    if len(updated_ids) != len(set(updated_ids)):
        raise RegistryError("duplicate metric_id in updates")
    merged = {metric.metric_id: metric for metric in registry.metrics}
    merged.update({metric.metric_id: metric for metric in updates})
    return MetricRegistry(
        version=registry.version + 1,
        published_at=published_at,
        published_by=published_by,
        note=note,
        metrics=tuple(merged[key] for key in sorted(merged)),
    )

# Registry class with proper docstring
class Registry:
    """Manages stateful entities with version tracking."""
    def __init__(self):
        self.entities = {}
        self.versions = {}
