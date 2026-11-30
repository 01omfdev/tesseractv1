from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from pydantic import ValidationError

from cddw.analysis.changes import (
    ChangeKind,
    FieldChange,
    MetricChange,
    RegistryChange,
    RegistryChangeRefused,
    change_registry,
    render_amendment,
    verify_change,
)
from cddw.analysis.registry import (
    MetricDefinition,
    MetricRegistry,
    PeriodType,
    ReconciliationRule,
    RegistryError,
    SourceTier,
    publish,
)
from cddw.analysis.seed import default_registry
from cddw.source_ledger.enums import Basis, Unit

NOW = datetime(2026, 11, 21, 12, 0, tzinfo=UTC)
CHANGED_ON = date(2026, 11, 21)
NOTE = "Capex tolerance widened after auditing rounding in filed tables."


def base_registry() -> MetricRegistry:
    return default_registry(published_at=datetime(2026, 11, 1, 9, 0, tzinfo=UTC))


def capex_update(registry: MetricRegistry, tolerance: str = "0.5") -> MetricDefinition:
    return registry.get("capex").model_copy(update={"tolerance_pct": Decimal(tolerance)})


def apply_change(
    registry: MetricRegistry,
    updates: tuple[MetricDefinition, ...],
    *,
    note: str = NOTE,
    published_at: datetime = NOW,
    changed_on: date = CHANGED_ON,
) -> tuple[RegistryChange, MetricRegistry]:
    return change_registry(
        registry,
        updates,
        changed_on=changed_on,
        note=note,
        published_by="founder",
        published_at=published_at,
    )


def ebitda_margin() -> MetricDefinition:
    return MetricDefinition(
        metric_id="ebitda_margin",
        name="EBITDA margin",
        definition="EBITDA as a percentage of revenue for the period.",
        unit=Unit.PERCENT,
        period_type=PeriodType.DURATION,
        allowed_bases=(Basis.REPORTED,),
        allowed_sources=(SourceTier.FILING,),
        tolerance_pct=Decimal("0"),
        reconciliation_rule=ReconciliationRule.TOLERANCE,
        owner="founder",
    )


def cells(row: str) -> list[str]:
    out, current, index = [], [], 0
    while index < len(row):
        char = row[index]
        if char == "\\" and index + 1 < len(row):
            current.append(row[index : index + 2])
            index += 2
            continue
        if char == "|":
            out.append("".join(current))
            current = []
        else:
            current.append(char)
        index += 1
    out.append("".join(current))
    return out[1:-1]


def test_update_publishes_a_version_and_records_the_diff() -> None:
    registry = base_registry()
    record, candidate = apply_change(registry, (capex_update(registry),))
    assert candidate.version == 2
    assert record.registry_before == 1
    assert record.registry_after == 2
    assert record.changed_on == CHANGED_ON
    assert len(record.changes) == 1
    change = record.changes[0]
    assert change.metric_id == "capex"
    assert change.kind is ChangeKind.UPDATED
    assert change.fields == (FieldChange(field="tolerance_pct", before="0", after="0.5"),)
    assert candidate.get("capex").tolerance_pct == Decimal("0.5")


def test_untouched_metrics_carry_forward_unchanged() -> None:
    registry = base_registry()
    _, candidate = apply_change(registry, (capex_update(registry),))
    for metric in registry.metrics:
        if metric.metric_id == "capex":
            continue
        assert candidate.get(metric.metric_id) == metric


def test_change_id_is_deterministic() -> None:
    registry = base_registry()
    first, _ = apply_change(registry, (capex_update(registry),))
    second, _ = apply_change(registry, (capex_update(registry),))
    assert first.change_id == second.change_id


def test_change_id_depends_on_the_note() -> None:
    registry = base_registry()
    first, _ = apply_change(registry, (capex_update(registry),))
    second, _ = apply_change(
        registry,
        (capex_update(registry),),
        note="Capex tolerance widened because of table rounding in filings.",
    )
    assert first.change_id != second.change_id


def test_adding_a_metric_is_recorded_as_added() -> None:
    registry = base_registry()
    record, candidate = apply_change(registry, (ebitda_margin(),))
    assert candidate.get("ebitda_margin") == ebitda_margin()
    change = record.changes[0]
    assert change.metric_id == "ebitda_margin"
    assert change.kind is ChangeKind.ADDED
    assert change.fields == ()


def test_regression_passes_for_a_genuine_change() -> None:
    registry = base_registry()
    record, candidate = apply_change(registry, (capex_update(registry),))
    report = verify_change(record, registry, candidate)
    assert report.passed is True
    assert report.failures == ()
    assert any(check.name == "dated entry" for check in report.checks)


def test_empty_updates_are_refused() -> None:
    with pytest.raises(RegistryChangeRefused, match="at least one metric"):
        apply_change(base_registry(), ())


def test_short_note_is_refused() -> None:
    registry = base_registry()
    with pytest.raises(RegistryChangeRefused, match="at least 20 characters"):
        apply_change(registry, (capex_update(registry),), note="too short")


def test_note_of_exactly_twenty_characters_is_accepted() -> None:
    registry = base_registry()
    record, _ = apply_change(registry, (capex_update(registry),), note="x" * 20)
    assert record.note == "x" * 20


def test_multiline_note_is_refused() -> None:
    registry = base_registry()
    with pytest.raises(RegistryChangeRefused, match="single line"):
        apply_change(registry, (capex_update(registry),), note=NOTE + "\nsecond line")


def test_naive_published_at_is_refused() -> None:
    registry = base_registry()
    with pytest.raises(RegistryChangeRefused, match="timezone-aware"):
        apply_change(
            registry,
            (capex_update(registry),),
            published_at=datetime(2026, 11, 21, 12, 0),
        )


def test_change_date_must_match_the_snapshot_date() -> None:
    registry = base_registry()
    with pytest.raises(RegistryChangeRefused, match="must be the snapshot date"):
        apply_change(
            registry,
            (capex_update(registry),),
            changed_on=date(2026, 11, 20),
        )


def test_an_update_that_changes_nothing_is_refused() -> None:
    registry = base_registry()
    with pytest.raises(RegistryChangeRefused, match="changes nothing"):
        apply_change(registry, (registry.get("capex"),))


def test_duplicate_updates_are_refused() -> None:
    registry = base_registry()
    with pytest.raises(RegistryError, match="duplicate metric_id"):
        apply_change(
            registry,
            (capex_update(registry), capex_update(registry, "0.6")),
        )


def test_verify_flags_a_date_disagreement() -> None:
    registry = base_registry()
    record, candidate = apply_change(registry, (capex_update(registry),))
    tampered = record.model_copy(update={"changed_on": date(2026, 11, 22)})
    report = verify_change(tampered, registry, candidate)
    assert {check.name for check in report.failures} == {"dated entry"}


def test_verify_flags_a_version_mismatch() -> None:
    registry = base_registry()
    record, candidate = apply_change(registry, (capex_update(registry),))
    tampered = record.model_copy(update={"registry_after": 3})
    report = verify_change(tampered, registry, candidate)
    assert {check.name for check in report.failures} == {"version step"}


def test_verify_flags_a_deleted_metric() -> None:
    registry = base_registry()
    record, candidate = apply_change(registry, (capex_update(registry),))
    pruned = MetricRegistry(
        version=candidate.version,
        published_at=NOW,
        published_by="founder",
        note=NOTE,
        metrics=tuple(metric for metric in candidate.metrics if metric.metric_id != "churn"),
    )
    report = verify_change(record, registry, pruned)
    assert "no deleted metrics" in {check.name for check in report.failures}


def test_verify_flags_an_unrecorded_change() -> None:
    registry = base_registry()
    record, candidate = apply_change(registry, (capex_update(registry),))
    changed = tuple(
        metric.model_copy(update={"definition": "Total revenue recognised, restated."})
        if metric.metric_id == "revenue"
        else metric
        for metric in candidate.metrics
    )
    mutated = MetricRegistry(
        version=candidate.version,
        published_at=NOW,
        published_by="founder",
        note=NOTE,
        metrics=changed,
    )
    report = verify_change(record, registry, mutated)
    revenue = [check for check in report.failures if check.name == "metric revenue"]
    assert len(revenue) == 1
    assert revenue[0].detail == "unrecorded change"


def test_verify_flags_a_change_that_did_not_happen() -> None:
    registry = base_registry()
    record, candidate = apply_change(registry, (capex_update(registry),))
    fabricated = MetricChange(
        metric_id="revenue",
        kind=ChangeKind.UPDATED,
        fields=(FieldChange(field="unit", before="currency", after="count"),),
    )
    tampered = record.model_copy(update={"changes": (*record.changes, fabricated)})
    report = verify_change(tampered, registry, candidate)
    revenue = [check for check in report.failures if check.name == "metric revenue"]
    assert len(revenue) == 1
    assert revenue[0].detail == "recorded a change that did not happen"


def test_verify_flags_a_miscast_record() -> None:
    registry = base_registry()
    record, candidate = apply_change(registry, (capex_update(registry),))
    miscast = MetricChange(metric_id="capex", kind=ChangeKind.ADDED)
    tampered = record.model_copy(update={"changes": (miscast,)})
    report = verify_change(tampered, registry, candidate)
    assert "metric capex" in {check.name for check in report.failures}


def test_verify_flags_an_added_metric_without_a_record() -> None:
    registry = base_registry()
    record, _ = apply_change(registry, (capex_update(registry),))
    with_added = publish(
        registry,
        (ebitda_margin(),),
        note=NOTE,
        published_by="founder",
        published_at=NOW,
    )
    report = verify_change(record, registry, with_added)
    assert "metric ebitda_margin" in {check.name for check in report.failures}


def test_render_amendment_is_a_three_cell_row() -> None:
    registry = base_registry()
    record, candidate = apply_change(registry, (capex_update(registry),))
    report = verify_change(record, registry, candidate)
    row = render_amendment(record, report)
    parsed = cells(row)
    assert len(parsed) == 3
    assert parsed[0].strip() == "2026-11-21"
    assert "Registry v1 -> v2" in parsed[1]
    assert "capex: tolerance_pct 0 -> 0.5" in parsed[1]
    assert NOTE in parsed[1]
    assert str(record.change_id) in parsed[1]
    assert parsed[2].strip() == f"Regression run: {len(report.checks)} checks passed."


def test_render_amendment_escapes_pipes() -> None:
    registry = base_registry()
    note = "Capex | tolerance widened after review of tables."
    record, candidate = apply_change(registry, (capex_update(registry),), note=note)
    row = render_amendment(record, verify_change(record, registry, candidate))
    assert "\\|" in row
    assert len(cells(row)) == 3


def test_render_amendment_refuses_a_failed_report() -> None:
    registry = base_registry()
    record, candidate = apply_change(registry, (capex_update(registry),))
    report = verify_change(
        record.model_copy(update={"changed_on": date(2026, 11, 22)}), registry, candidate
    )
    with pytest.raises(ValueError, match="failed regression"):
        render_amendment(record, report)


def test_record_rejects_a_short_note() -> None:
    registry = base_registry()
    record, _ = apply_change(registry, (capex_update(registry),))
    data = record.model_dump() | {"note": "short"}
    with pytest.raises(ValidationError):
        RegistryChange.model_validate(data)


def test_record_rejects_a_multiline_note() -> None:
    registry = base_registry()
    record, _ = apply_change(registry, (capex_update(registry),))
    data = record.model_dump() | {"note": NOTE + "\nsecond line"}
    with pytest.raises(ValidationError, match="single line"):
        RegistryChange.model_validate(data)


def test_metric_change_kinds_require_the_right_fields() -> None:
    with pytest.raises(ValidationError, match="at least one changed field"):
        MetricChange(metric_id="capex", kind=ChangeKind.UPDATED)
    with pytest.raises(ValidationError, match="no before values"):
        MetricChange(
            metric_id="capex",
            kind=ChangeKind.ADDED,
            fields=(FieldChange(field="unit", before="", after="count"),),
        )
