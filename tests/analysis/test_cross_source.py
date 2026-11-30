from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError

from cddw.analysis.cross_source import (
    ReconciliationOutcome,
    SourceReconciliation,
    reconcile_sources,
)
from cddw.analysis.registry import UnknownMetric
from cddw.analysis.seed import default_registry
from cddw.source_ledger import (
    Basis,
    BBox,
    ExtractionMethod,
    Fact,
    FactStatus,
    Unit,
)

NOW = datetime(2026, 11, 21, 9, 0, tzinfo=UTC)
REGISTRY = default_registry(published_at=NOW)
PERIOD = (date(2024, 1, 1), date(2024, 12, 31))
LOCATOR = "us-gaap:Revenues|d-2024-01-01-2024-12-31|USD|0000000001-24-000001"


def make_fact(**overrides: object) -> Fact:
    defaults: dict[str, object] = {
        "fact_id": uuid4(),
        "client_id": UUID(int=2),
        "engagement_id": UUID(int=3),
        "entity_id": UUID(int=4),
        "metric_id": "revenue",
        "registry_version": 1,
        "period_start": PERIOD[0],
        "period_end": PERIOD[1],
        "value": Decimal("1000"),
        "unit": Unit.CURRENCY,
        "scale": 1_000_000,
        "currency": "USD",
        "basis": Basis.REPORTED,
        "source_doc_id": UUID(int=5),
        "source_page": 1,
        "quote": "Revenue 1,234",
        "quote_char_start": 0,
        "quote_char_end": 13,
        "bbox": BBox(x0=1, y0=2, x1=3, y1=4),
        "extraction_method": ExtractionMethod.TEXT,
        "extractor_version": "test-0",
        "created_at": NOW,
        "created_by": "tester",
    }
    defaults.update(overrides)
    return Fact.model_validate(defaults)


def make_xbrl(**overrides: object) -> Fact:
    data: dict[str, object] = {
        "source_page": None,
        "source_locator": LOCATOR,
        "quote": None,
        "quote_char_start": None,
        "quote_char_end": None,
        "bbox": None,
        "extraction_method": ExtractionMethod.XBRL,
    }
    data.update(overrides)
    return make_fact(**data)


def market_size(**overrides: object) -> Fact:
    data: dict[str, object] = {
        "metric_id": "market_size",
        "basis": Basis.ESTIMATE,
        "value": Decimal("70"),
    }
    data.update(overrides)
    return make_fact(**data)


def test_tagged_and_page_agree() -> None:
    tagged = make_xbrl()
    page = make_fact()
    records = reconcile_sources([tagged, page], REGISTRY)
    assert len(records) == 1
    record = records[0]
    assert record.outcome is ReconciliationOutcome.AGREE
    assert record.tagged_fact_ids == (tagged.fact_id,)
    assert record.page_fact_ids == (page.fact_id,)
    assert record.tagged_values == (Decimal("1000"),)
    assert record.page_values == (Decimal("1000"),)
    assert record.max_difference_pct == Decimal("0")
    assert record.unit is Unit.CURRENCY
    assert record.currency == "USD"
    assert record.tolerance_pct == Decimal("0")


def test_identity_metric_disagrees_on_one_unit_of_value() -> None:
    records = reconcile_sources(
        [make_xbrl(value=Decimal("1000")), make_fact(value=Decimal("1001"))], REGISTRY
    )
    assert len(records) == 1
    assert records[0].outcome is ReconciliationOutcome.DISAGREE
    assert records[0].max_difference_pct is not None
    assert records[0].max_difference_pct > 0
    assert "exceeds tolerance 0%" in records[0].detail


def test_exactly_at_tolerance_agrees() -> None:
    records = reconcile_sources(
        [
            make_xbrl(metric_id="market_size", basis=Basis.ESTIMATE, value=Decimal("70")),
            market_size(value=Decimal("100")),
        ],
        REGISTRY,
    )
    assert len(records) == 1
    assert records[0].outcome is ReconciliationOutcome.AGREE
    assert records[0].max_difference_pct == Decimal("30")


def test_beyond_tolerance_disagrees() -> None:
    records = reconcile_sources(
        [
            make_xbrl(metric_id="market_size", basis=Basis.ESTIMATE, value=Decimal("70")),
            market_size(value=Decimal("101")),
        ],
        REGISTRY,
    )
    assert len(records) == 1
    assert records[0].outcome is ReconciliationOutcome.DISAGREE


def test_tolerance_comes_from_the_metric() -> None:
    revenue = reconcile_sources(
        [make_xbrl(value=Decimal("70")), make_fact(value=Decimal("100"))], REGISTRY
    )
    assert revenue[0].outcome is ReconciliationOutcome.DISAGREE
    assert revenue[0].tolerance_pct == Decimal("0")
    estimate = reconcile_sources(
        [
            make_xbrl(metric_id="market_size", basis=Basis.ESTIMATE, value=Decimal("70")),
            market_size(value=Decimal("100")),
        ],
        REGISTRY,
    )
    assert estimate[0].outcome is ReconciliationOutcome.AGREE
    assert estimate[0].tolerance_pct == Decimal("30")


def test_unit_mismatch_is_incomparable() -> None:
    tagged = make_xbrl()
    page = make_fact(unit=Unit.COUNT, currency=None)
    records = reconcile_sources([tagged, page], REGISTRY)
    assert len(records) == 1
    record = records[0]
    assert record.outcome is ReconciliationOutcome.UNIT_MISMATCH
    assert record.unit is None
    assert record.currency is None
    assert record.max_difference_pct is None
    assert "count, currency" in record.detail


def test_currency_mismatch_is_incomparable() -> None:
    records = reconcile_sources([make_xbrl(currency="USD"), make_fact(currency="EUR")], REGISTRY)
    assert len(records) == 1
    record = records[0]
    assert record.outcome is ReconciliationOutcome.CURRENCY_MISMATCH
    assert record.unit is Unit.CURRENCY
    assert record.currency is None
    assert record.max_difference_pct is None
    assert "EUR, USD" in record.detail


def test_every_page_fact_is_compared() -> None:
    tagged = make_xbrl(value=Decimal("1000"))
    first = make_fact(value=Decimal("1000"))
    second = make_fact(value=Decimal("1100"))
    records = reconcile_sources([tagged, first, second], REGISTRY)
    assert len(records) == 1
    record = records[0]
    assert record.outcome is ReconciliationOutcome.DISAGREE
    assert set(record.page_fact_ids) == {first.fact_id, second.fact_id}
    assert record.page_values == (Decimal("1000"), Decimal("1100"))


def test_every_tagged_fact_is_compared() -> None:
    first = make_xbrl(value=Decimal("1000"))
    second = make_xbrl(value=Decimal("1000"))
    page = make_fact(value=Decimal("1000"))
    records = reconcile_sources([first, second, page], REGISTRY)
    assert len(records) == 1
    assert records[0].outcome is ReconciliationOutcome.AGREE
    assert set(records[0].tagged_fact_ids) == {first.fact_id, second.fact_id}


def test_one_sided_series_is_not_reported() -> None:
    assert reconcile_sources([make_xbrl()], REGISTRY) == ()
    assert reconcile_sources([make_fact()], REGISTRY) == ()


def test_manual_facts_are_not_a_second_source() -> None:
    tagged = make_xbrl()
    manual = make_fact(extraction_method=ExtractionMethod.MANUAL)
    assert reconcile_sources([tagged, manual], REGISTRY) == ()


def test_non_live_facts_are_out_of_play() -> None:
    tagged = make_xbrl()
    gone = make_fact(status=FactStatus.SUPERSEDED)
    assert reconcile_sources([tagged, gone], REGISTRY) == ()


def test_tenancy_separates_series() -> None:
    tagged = make_xbrl()
    other = make_fact(client_id=UUID(int=99))
    assert reconcile_sources([tagged, other], REGISTRY) == ()


def test_basis_separates_series() -> None:
    tagged = make_xbrl()
    adjusted = make_fact(basis=Basis.ADJUSTED)
    assert reconcile_sources([tagged, adjusted], REGISTRY) == ()


def test_period_shape_separates_series() -> None:
    tagged = make_xbrl()
    instant = make_fact(
        period_start=None,
        period_end=None,
        instant=date(2024, 12, 31),
    )
    assert reconcile_sources([tagged, instant], REGISTRY) == ()


def test_reconciliation_is_idempotent_and_order_independent() -> None:
    tagged = make_xbrl()
    page = make_fact()
    first = reconcile_sources([tagged, page], REGISTRY)
    second = reconcile_sources([page, tagged], REGISTRY)
    assert first == second
    assert first[0].reconciliation_id == second[0].reconciliation_id


def test_unknown_metric_is_refused() -> None:
    with pytest.raises(UnknownMetric):
        reconcile_sources(
            [
                make_xbrl(metric_id="unknown_metric"),
                make_fact(metric_id="unknown_metric"),
            ],
            REGISTRY,
        )


def test_zero_values_do_not_divide_by_zero() -> None:
    records = reconcile_sources(
        [make_xbrl(value=Decimal("0")), make_fact(value=Decimal("0"))], REGISTRY
    )
    assert records[0].outcome is ReconciliationOutcome.AGREE
    assert records[0].max_difference_pct == Decimal("0")
    disagree = reconcile_sources(
        [make_xbrl(value=Decimal("0")), make_fact(value=Decimal("1"))], REGISTRY
    )
    assert disagree[0].outcome is ReconciliationOutcome.DISAGREE
    assert disagree[0].max_difference_pct == Decimal("100")


def test_two_tagged_sources_are_not_reconciled() -> None:
    assert reconcile_sources([make_xbrl(), make_xbrl()], REGISTRY) == ()


def reconciliation(**overrides: object) -> SourceReconciliation:
    base = reconcile_sources([make_xbrl(), make_fact()], REGISTRY)[0]
    data = base.model_dump() | overrides
    return SourceReconciliation.model_validate(data)


def test_comparable_record_requires_a_unit() -> None:
    with pytest.raises(ValidationError, match="comparable reconciliation"):
        reconciliation(unit=None)


def test_comparable_record_requires_a_difference() -> None:
    with pytest.raises(ValidationError, match="comparable reconciliation"):
        reconciliation(max_difference_pct=None)


def test_incomparable_record_cannot_carry_a_difference() -> None:
    with pytest.raises(ValidationError, match="no difference"):
        reconciliation(
            outcome=ReconciliationOutcome.UNIT_MISMATCH,
            unit=None,
            max_difference_pct=Decimal("1"),
        )


def test_currency_only_on_currency_records() -> None:
    with pytest.raises(ValidationError, match="currency reconciliation"):
        reconciliation(unit=Unit.COUNT, currency="USD")
