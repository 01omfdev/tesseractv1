from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest
from pydantic import ValidationError

from cddw.analysis.registry import (
    MetricDefinition,
    MetricRegistry,
    PeriodType,
    ReconciliationRule,
    RegistryError,
    SourceTier,
    UnknownMetric,
    publish,
)
from cddw.analysis.seed import DEFAULT_METRICS, default_registry
from cddw.source_ledger.enums import Basis, Unit

NOW = datetime(2026, 11, 21, 12, 0, tzinfo=UTC)


def metric(**overrides: object) -> MetricDefinition:
    data: dict[str, object] = {
        "metric_id": "test_metric",
        "name": "Test metric",
        "definition": "A metric used by the tests only.",
        "unit": Unit.CURRENCY,
        "period_type": PeriodType.DURATION,
        "allowed_bases": (Basis.REPORTED,),
        "allowed_sources": (SourceTier.FILING,),
        "tolerance_pct": Decimal("0"),
        "reconciliation_rule": ReconciliationRule.TOLERANCE,
        "owner": "founder",
    }
    data.update(overrides)
    return MetricDefinition.model_validate(data)


def registry(**overrides: object) -> MetricRegistry:
    data: dict[str, object] = {
        "version": 1,
        "published_at": NOW,
        "published_by": "founder",
        "note": "test registry",
        "metrics": DEFAULT_METRICS,
    }
    data.update(overrides)
    return MetricRegistry.model_validate(data)


def test_seed_registry_has_thirteen_unique_metrics() -> None:
    reg = default_registry(published_at=NOW)
    ids = [definition.metric_id for definition in reg.metrics]
    assert reg.version == 1
    assert len(ids) == 13
    assert len(set(ids)) == 13


def test_lookup() -> None:
    reg = default_registry(published_at=NOW)
    assert reg.get("revenue").unit is Unit.CURRENCY
    assert "revenue" in reg
    assert "not_a_metric" not in reg


def test_unknown_metric_raises() -> None:
    with pytest.raises(UnknownMetric):
        default_registry(published_at=NOW).get("not_a_metric")


def test_duplicate_metric_ids_rejected() -> None:
    with pytest.raises(ValidationError, match="duplicate metric_id"):
        registry(metrics=(metric(), metric()))


def test_identity_requires_zero_tolerance() -> None:
    with pytest.raises(ValidationError, match="tolerance must be 0"):
        metric(reconciliation_rule=ReconciliationRule.IDENTITY, tolerance_pct=Decimal("1"))


@pytest.mark.parametrize("tolerance", ["-1", "101"])
def test_tolerance_bounds(tolerance: str) -> None:
    with pytest.raises(ValidationError):
        metric(tolerance_pct=Decimal(tolerance))


def test_duplicate_bases_rejected() -> None:
    with pytest.raises(ValidationError, match="must not repeat"):
        metric(allowed_bases=(Basis.REPORTED, Basis.REPORTED))


def test_duplicate_sources_rejected() -> None:
    with pytest.raises(ValidationError, match="must not repeat"):
        metric(allowed_sources=(SourceTier.FILING, SourceTier.FILING))


def test_empty_bases_rejected() -> None:
    with pytest.raises(ValidationError):
        metric(allowed_bases=())


def test_confidence_is_not_a_metric() -> None:
    with pytest.raises(ValidationError, match="sort key"):
        metric(metric_id="confidence_score")


def test_definition_must_be_one_line() -> None:
    with pytest.raises(ValidationError, match="single sentence"):
        metric(definition="First line.\nSecond line.")


def test_registry_timestamp_must_be_aware() -> None:
    with pytest.raises(ValidationError, match="timezone-aware"):
        registry(published_at=datetime(2026, 11, 21, 12, 0))


def test_registry_requires_metrics() -> None:
    with pytest.raises(ValidationError):
        registry(metrics=())


def test_publish_bumps_version_and_carries_forward() -> None:
    reg = default_registry(published_at=NOW)
    updated = metric(
        metric_id="revenue",
        name="Revenue",
        definition="Total revenue recognised in the period, restated for comparability.",
        tolerance_pct=Decimal("1"),
    )
    published = publish(
        reg,
        (updated,),
        note="loosen revenue reconciliation",
        published_by="founder",
        published_at=NOW,
    )
    assert published.version == 2
    assert published.get("revenue").tolerance_pct == Decimal("1")
    assert published.get("capex") == reg.get("capex")
    assert len(published.metrics) == len(reg.metrics)


def test_publish_does_not_mutate_the_previous_version() -> None:
    reg = default_registry(published_at=NOW)
    publish(
        reg,
        (
            metric(
                metric_id="revenue",
                name="Revenue",
                definition="Total revenue recognised in the period, restated for comparability.",
                tolerance_pct=Decimal("1"),
            ),
        ),
        note="loosen revenue reconciliation",
        published_by="founder",
        published_at=NOW,
    )
    assert reg.version == 1
    assert reg.get("revenue").tolerance_pct == Decimal("0")


def test_publish_rejects_duplicate_updates() -> None:
    with pytest.raises(RegistryError, match="duplicate"):
        publish(
            default_registry(published_at=NOW),
            (metric(), metric()),
            note="bad update",
            published_by="founder",
            published_at=NOW,
        )


def test_registry_is_frozen() -> None:
    reg = default_registry(published_at=NOW)
    with pytest.raises(ValidationError):
        reg.version = 2


def test_json_roundtrip() -> None:
    reg = default_registry(published_at=NOW)
    assert MetricRegistry.model_validate_json(reg.model_dump_json()) == reg
