from __future__ import annotations

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from cddw.analysis.registry import (
    MetricRegistry,
    PeriodType,
    SourceTier,
    UnknownMetric,
)
from cddw.analysis.seed import default_registry
from cddw.competitor_teardown.dimensions import (
    DEFAULT_DIMENSIONS,
    CompetitorDimension,
    CompetitorDimensionSet,
    SourceNotAllowed,
    default_dimension_set,
    resolve_dimension,
    resolve_dimension_set,
)
from cddw.source_ledger import Unit

NOW = datetime(2026, 11, 21, 9, 0, tzinfo=UTC)
REGISTRY = default_registry(published_at=NOW)
DIMENSIONS = default_dimension_set(published_at=NOW)


def dimension(**overrides: object) -> CompetitorDimension:
    data: dict[str, object] = {
        "dimension_id": "revenue",
        "metric_id": "revenue",
        "label": "Revenue",
        "allowed_sources": (SourceTier.XBRL, SourceTier.FILING),
    }
    data.update(overrides)
    return CompetitorDimension.model_validate(data)


def dimension_set(**overrides: object) -> CompetitorDimensionSet:
    data: dict[str, object] = {
        "version": 1,
        "published_at": NOW,
        "published_by": "founder",
        "note": "Test set.",
        "dimensions": DEFAULT_DIMENSIONS,
    }
    data.update(overrides)
    return CompetitorDimensionSet.model_validate(data)


def test_default_set_has_eight_dimensions() -> None:
    assert len(DIMENSIONS.dimensions) == 8
    assert DIMENSIONS.version == 1
    assert DIMENSIONS.published_at == NOW
    assert DIMENSIONS.published_by == "founder"


def test_default_set_lookup() -> None:
    assert "revenue" in DIMENSIONS
    assert "EBITDA" not in DIMENSIONS
    assert DIMENSIONS.get("ebitda").label == "EBITDA"
    with pytest.raises(KeyError):
        DIMENSIONS.get("confidence")


def test_every_dimension_resolves() -> None:
    resolved = resolve_dimension_set(DIMENSIONS, REGISTRY)
    assert len(resolved) == 8
    assert tuple(item.dimension_id for item in resolved) == tuple(
        item.dimension_id for item in DIMENSIONS.dimensions
    )


def test_units_come_from_the_metric() -> None:
    resolved = {item.dimension_id: item for item in resolve_dimension_set(DIMENSIONS, REGISTRY)}
    currency = {
        "revenue",
        "gross_profit",
        "ebitda",
        "net_income",
        "capex",
        "net_debt",
        "order_backlog",
    }
    for dimension_id in currency:
        assert resolved[dimension_id].unit is Unit.CURRENCY
    assert resolved["headcount"].unit is Unit.COUNT


def test_period_types_come_from_the_metric() -> None:
    resolved = {item.dimension_id: item for item in resolve_dimension_set(DIMENSIONS, REGISTRY)}
    for dimension_id in ("revenue", "gross_profit", "ebitda", "net_income", "capex"):
        assert resolved[dimension_id].period_type is PeriodType.DURATION
    for dimension_id in ("net_debt", "headcount", "order_backlog"):
        assert resolved[dimension_id].period_type is PeriodType.INSTANT


def test_resolution_carries_bases_tolerance_and_registry_version() -> None:
    resolved = resolve_dimension(DIMENSIONS.get("revenue"), REGISTRY)
    metric = REGISTRY.get("revenue")
    assert resolved.allowed_bases == metric.allowed_bases
    assert resolved.tolerance_pct == metric.tolerance_pct
    assert resolved.reconciliation_rule is metric.reconciliation_rule
    assert resolved.registry_version == REGISTRY.version


def test_revenue_narrows_away_news() -> None:
    metric = REGISTRY.get("revenue")
    resolved = resolve_dimension(DIMENSIONS.get("revenue"), REGISTRY)
    assert SourceTier.NEWS in metric.allowed_sources
    assert SourceTier.NEWS not in resolved.allowed_sources
    assert resolved.allowed_sources == DIMENSIONS.get("revenue").allowed_sources


def test_every_default_source_is_allowed_by_its_metric() -> None:
    for item in DIMENSIONS.dimensions:
        metric = REGISTRY.get(item.metric_id)
        for tier in item.allowed_sources:
            assert tier in metric.allowed_sources


def test_resolution_is_deterministic() -> None:
    assert resolve_dimension_set(DIMENSIONS, REGISTRY) == resolve_dimension_set(
        DIMENSIONS, REGISTRY
    )


def test_resolution_records_the_registry_version() -> None:
    second = MetricRegistry(
        version=2,
        published_at=NOW,
        published_by="founder",
        note="Second snapshot.",
        metrics=REGISTRY.metrics,
    )
    assert resolve_dimension(DIMENSIONS.get("revenue"), second).registry_version == 2


def test_resolution_does_not_mutate_inputs() -> None:
    before = DIMENSIONS
    resolve_dimension_set(DIMENSIONS, REGISTRY)
    assert before == DIMENSIONS


def test_unknown_metric_is_refused() -> None:
    with pytest.raises(UnknownMetric):
        resolve_dimension(dimension(metric_id="does_not_exist"), REGISTRY)


def test_a_source_the_metric_lacks_is_refused() -> None:
    with pytest.raises(SourceNotAllowed, match="not a source"):
        resolve_dimension(
            dimension(
                dimension_id="headcount",
                metric_id="headcount",
                label="Headcount",
                allowed_sources=(SourceTier.INDUSTRY_REPORT,),
            ),
            REGISTRY,
        )


def test_sources_must_keep_the_metric_priority_order() -> None:
    with pytest.raises(SourceNotAllowed, match="priority order"):
        resolve_dimension(
            dimension(allowed_sources=(SourceTier.FILING, SourceTier.XBRL)),
            REGISTRY,
        )


def test_a_subset_in_order_is_accepted() -> None:
    resolved = resolve_dimension(dimension(allowed_sources=(SourceTier.COMPANY_RELEASE,)), REGISTRY)
    assert resolved.allowed_sources == (SourceTier.COMPANY_RELEASE,)


def test_duplicate_sources_are_refused() -> None:
    with pytest.raises(ValidationError, match="must not repeat"):
        dimension(allowed_sources=(SourceTier.XBRL, SourceTier.XBRL))


def test_a_dimension_needs_a_source() -> None:
    with pytest.raises(ValidationError):
        dimension(allowed_sources=())


def test_confidence_is_not_a_dimension() -> None:
    with pytest.raises(ValidationError, match="review-queue sort key"):
        dimension(dimension_id="confidence")


def test_label_refuses_whitespace() -> None:
    with pytest.raises(ValidationError, match="surrounding whitespace"):
        dimension(label=" Revenue")


def test_label_must_be_one_line() -> None:
    with pytest.raises(ValidationError, match="single line"):
        dimension(label="Rev\nenue")


@pytest.mark.parametrize("count", [7, 9])
def test_a_set_needs_exactly_eight(count: int) -> None:
    dimensions = list(DEFAULT_DIMENSIONS)
    while len(dimensions) < count:
        index = len(dimensions)
        dimensions.append(
            CompetitorDimension(
                dimension_id=f"extra_{index}",
                metric_id=f"extra_{index}",
                label=f"Extra {index}",
                allowed_sources=(SourceTier.FILING,),
            )
        )
    with pytest.raises(ValidationError):
        dimension_set(dimensions=tuple(dimensions[:count]))


def test_dimension_ids_are_unique() -> None:
    dimensions = list(DEFAULT_DIMENSIONS)
    dimensions[1] = dimensions[1].model_copy(update={"dimension_id": "revenue"})
    with pytest.raises(ValidationError, match="dimension_id must be unique"):
        dimension_set(dimensions=tuple(dimensions))


def test_a_metric_backs_one_dimension() -> None:
    dimensions = list(DEFAULT_DIMENSIONS)
    dimensions[1] = dimensions[1].model_copy(update={"metric_id": "revenue"})
    with pytest.raises(ValidationError, match="at most one dimension"):
        dimension_set(dimensions=tuple(dimensions))


def test_labels_are_unique() -> None:
    dimensions = list(DEFAULT_DIMENSIONS)
    dimensions[1] = dimensions[1].model_copy(update={"label": "Revenue"})
    with pytest.raises(ValidationError, match="label must be unique"):
        dimension_set(dimensions=tuple(dimensions))


def test_set_timestamp_must_be_aware() -> None:
    with pytest.raises(ValidationError, match="timezone-aware"):
        dimension_set(published_at=datetime(2026, 11, 21, 9, 0))


def test_set_version_starts_at_one() -> None:
    with pytest.raises(ValidationError):
        dimension_set(version=0)


def test_set_needs_a_note() -> None:
    with pytest.raises(ValidationError):
        dimension_set(note="")


def test_a_set_missing_a_metric_is_refused() -> None:
    only_revenue = MetricRegistry(
        version=1,
        published_at=NOW,
        published_by="founder",
        note="One metric.",
        metrics=(REGISTRY.get("revenue"),),
    )
    with pytest.raises(UnknownMetric):
        resolve_dimension_set(DIMENSIONS, only_revenue)
