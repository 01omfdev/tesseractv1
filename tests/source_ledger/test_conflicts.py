from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

import pytest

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
from cddw.source_ledger.conflicts import ConflictKind, detect_conflicts

NOW = datetime(2026, 11, 21, 9, 0, tzinfo=UTC)
REGISTRY = default_registry(published_at=NOW)
PERIOD = (date(2024, 1, 1), date(2024, 12, 31))
ENTITY = UUID(int=4)


def make_fact(**overrides: object) -> Fact:
    defaults: dict[str, object] = {
        "fact_id": uuid4(),
        "client_id": UUID(int=2),
        "engagement_id": UUID(int=3),
        "entity_id": ENTITY,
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


def market_size(**overrides: object) -> Fact:
    data: dict[str, object] = {
        "metric_id": "market_size",
        "basis": Basis.ESTIMATE,
        "value": Decimal("70"),
    }
    data.update(overrides)
    return make_fact(**data)


def test_identical_values_do_not_conflict() -> None:
    assert detect_conflicts([make_fact(), make_fact()], REGISTRY) == ()


def test_value_conflict_is_a_case() -> None:
    left = make_fact(value=Decimal("1000"))
    right = make_fact(value=Decimal("1200"))
    cases = detect_conflicts([left, right], REGISTRY)
    assert len(cases) == 1
    case = cases[0]
    assert case.kind is ConflictKind.VALUE
    assert set(case.fact_ids) == {left.fact_id, right.fact_id}
    assert case.key.entity_id == ENTITY
    assert case.key.metric_id == "revenue"
    assert case.tolerance_pct == 0
    assert "1000" in case.detail and "1200" in case.detail


def test_exactly_at_tolerance_is_not_a_conflict() -> None:
    facts = [market_size(value=Decimal("70")), market_size(value=Decimal("100"))]
    assert detect_conflicts(facts, REGISTRY) == ()


def test_beyond_tolerance_is_a_conflict() -> None:
    cases = detect_conflicts(
        [market_size(value=Decimal("70")), market_size(value=Decimal("101"))], REGISTRY
    )
    assert len(cases) == 1
    assert cases[0].tolerance_pct == Decimal("30")
    assert "tolerance 30" in cases[0].detail


def test_registry_tolerance_is_what_is_applied() -> None:
    within = detect_conflicts(
        [market_size(value=Decimal("100")), market_size(value=Decimal("120"))], REGISTRY
    )
    strict = detect_conflicts(
        [make_fact(value=Decimal("100")), make_fact(value=Decimal("120"))], REGISTRY
    )
    assert within == ()
    assert len(strict) == 1


def test_different_basis_is_a_different_series() -> None:
    reported = make_fact(basis=Basis.REPORTED, value=Decimal("1000"))
    adjusted = make_fact(basis=Basis.ADJUSTED, value=Decimal("1500"))
    assert detect_conflicts([reported, adjusted], REGISTRY) == ()


def test_different_period_is_a_different_series() -> None:
    first = make_fact()
    second = make_fact(period_start=date(2023, 1, 1), period_end=date(2023, 12, 31))
    assert detect_conflicts([first, second], REGISTRY) == ()


def test_period_versus_instant_is_a_different_series() -> None:
    period = make_fact(value=Decimal("1000"))
    instant = make_fact(
        value=Decimal("2000"), period_start=None, period_end=None, instant=date(2024, 12, 31)
    )
    assert detect_conflicts([period, instant], REGISTRY) == ()


def test_different_entity_is_a_different_series() -> None:
    assert detect_conflicts([make_fact(), make_fact(entity_id=UUID(int=9))], REGISTRY) == ()


def test_tenancy_is_never_crossed() -> None:
    mine = make_fact()
    other_engagement = make_fact(engagement_id=UUID(int=33))
    other_client = make_fact(client_id=UUID(int=22))
    assert detect_conflicts([mine, other_engagement, other_client], REGISTRY) == ()


def test_different_currency_is_incomparable() -> None:
    usd = make_fact(currency="USD")
    eur = make_fact(currency="EUR")
    cases = detect_conflicts([usd, eur], REGISTRY)
    assert len(cases) == 1
    assert cases[0].kind is ConflictKind.CURRENCY
    assert "USD" in cases[0].detail and "EUR" in cases[0].detail


def test_different_unit_is_incomparable() -> None:
    money = make_fact(unit=Unit.CURRENCY, value=Decimal("1000"))
    count = make_fact(unit=Unit.COUNT, currency=None, value=Decimal("12"))
    cases = detect_conflicts([money, count], REGISTRY)
    assert len(cases) == 1
    assert cases[0].kind is ConflictKind.UNIT
    assert "currency" in cases[0].detail and "count" in cases[0].detail


@pytest.mark.parametrize(
    "status", [FactStatus.SUPERSEDED, FactStatus.REJECTED, FactStatus.OVERRIDDEN]
)
def test_resolved_facts_are_not_compared(status: FactStatus) -> None:
    live = make_fact(value=Decimal("1000"))
    resolved = make_fact(
        value=Decimal("9999"),
        status=status,
        verified_quote_on_page=True,
        verified_bbox_contains=True,
    )
    assert detect_conflicts([live, resolved], REGISTRY) == ()


def test_a_fact_is_not_compared_with_itself() -> None:
    fact = make_fact()
    assert detect_conflicts([fact, fact], REGISTRY) == ()


def test_one_case_per_series_and_kind() -> None:
    low = make_fact(value=Decimal("1000"))
    high_one = make_fact(value=Decimal("1300"))
    high_two = make_fact(value=Decimal("1300"))
    cases = detect_conflicts([low, high_one, high_two], REGISTRY)
    assert len(cases) == 1
    assert set(cases[0].fact_ids) == {low.fact_id, high_one.fact_id, high_two.fact_id}


def test_unit_and_currency_cases_can_coexist() -> None:
    usd = make_fact(currency="USD")
    eur = make_fact(currency="EUR")
    count = make_fact(unit=Unit.COUNT, currency=None)
    kinds = {case.kind for case in detect_conflicts([usd, eur, count], REGISTRY)}
    assert kinds == {ConflictKind.UNIT, ConflictKind.CURRENCY}


def test_detection_is_deterministic() -> None:
    facts = [make_fact(value=Decimal("1000")), make_fact(value=Decimal("1300"))]
    first = detect_conflicts(facts, REGISTRY)
    assert detect_conflicts(facts, REGISTRY) == first
    assert detect_conflicts(list(reversed(facts)), REGISTRY) == first


def test_unknown_metric_is_loud() -> None:
    with pytest.raises(UnknownMetric):
        detect_conflicts(
            [make_fact(metric_id="made_up_metric"), make_fact(metric_id="made_up_metric")],
            REGISTRY,
        )
