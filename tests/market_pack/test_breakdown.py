from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError

from cddw.analysis.calc import CurrencyMismatch, InvalidDivision, Quantity
from cddw.analysis.registry import (
    MetricDefinition,
    MetricRegistry,
    PeriodType,
    ReconciliationRule,
    SourceTier,
    UnknownMetric,
)
from cddw.analysis.seed import default_registry
from cddw.market_pack.breakdown import (
    BreakdownError,
    GrowthStep,
    GrowthTable,
    SegmentMix,
    SegmentShare,
    growth_table,
    market_share,
    segment_mix,
)
from cddw.source_ledger import (
    Basis,
    ExportBlocked,
    ExtractionMethod,
    Fact,
    FactStatus,
    Unit,
)

NOW = datetime(2026, 11, 21, 9, 0, tzinfo=UTC)
REGISTRY = default_registry(published_at=NOW)
FULL_YEAR = {
    2020: (date(2020, 1, 1), date(2020, 12, 31)),
    2021: (date(2021, 1, 1), date(2021, 12, 31)),
    2022: (date(2022, 1, 1), date(2022, 12, 31)),
    2023: (date(2023, 1, 1), date(2023, 12, 31)),
}
PERIOD_2024 = (date(2024, 1, 1), date(2024, 12, 31))


def fact(value: str, **overrides: object) -> Fact:
    period = overrides.pop("period", PERIOD_2024)
    defaults: dict[str, object] = {
        "fact_id": uuid4(),
        "client_id": UUID(int=2),
        "engagement_id": UUID(int=3),
        "entity_id": UUID(int=4),
        "metric_id": "revenue",
        "registry_version": 1,
        "period_start": period[0],  # type: ignore[index]
        "period_end": period[1],  # type: ignore[index]
        "value": Decimal(value),
        "unit": Unit.CURRENCY,
        "scale": 1_000_000,
        "currency": "USD",
        "basis": Basis.REPORTED,
        "source_doc_id": UUID(int=5),
        "source_page": None,
        "source_locator": "us-gaap:Revenues|test",
        "quote": None,
        "quote_char_start": None,
        "quote_char_end": None,
        "bbox": None,
        "extraction_method": ExtractionMethod.XBRL,
        "extractor_version": "test-0",
        "verified_locator_resolves": True,
        "status": FactStatus.APPROVED,
        "created_at": NOW,
        "created_by": "tester",
    }
    defaults.update(overrides)
    return Fact.model_validate(defaults)


def year(value: str, periods: list[int], **overrides: object) -> Fact:
    return fact(value, period=FULL_YEAR[periods[0]], **overrides)


def market(value: str, **overrides: object) -> Fact:
    data: dict[str, object] = {"metric_id": "market_size", "basis": Basis.ESTIMATE}
    data.update(overrides)
    return fact(value, **data)


def tolerance_registry(tolerance: str) -> MetricRegistry:
    metric = MetricDefinition(
        metric_id="revenue",
        name="Revenue",
        definition="Total revenue recognised in the period.",
        unit=Unit.CURRENCY,
        period_type=PeriodType.DURATION,
        allowed_bases=(Basis.REPORTED,),
        allowed_sources=(SourceTier.XBRL,),
        tolerance_pct=Decimal(tolerance),
        reconciliation_rule=ReconciliationRule.TOLERANCE,
        owner="founder",
    )
    return MetricRegistry(
        version=1,
        published_at=NOW,
        published_by="founder",
        note="Tolerance test registry.",
        metrics=(metric,),
    )


def three_year_growth() -> GrowthTable:
    return growth_table(
        [
            year("100", [2020]),
            year("110", [2021]),
            year("132", [2022]),
        ]
    )


def test_growth_of_two_periods() -> None:
    table = growth_table([year("100", [2020]), year("110", [2021])])
    assert len(table.steps) == 1
    step = table.steps[0]
    assert step.start_value == Decimal("100")
    assert step.end_value == Decimal("110")
    assert step.change_pct == Decimal("10")
    assert step.start_period_end == FULL_YEAR[2020][1]
    assert step.end_period_end == FULL_YEAR[2021][1]
    assert table.cagr is not None
    assert abs(table.cagr.value - Decimal("0.1")) < Decimal("1E-24")
    assert table.cagr.unit is Unit.RATIO
    assert table.basis is Basis.REPORTED
    assert table.currency == "USD"


def test_growth_of_three_periods() -> None:
    table = three_year_growth()
    assert [step.change_pct for step in table.steps] == [Decimal("10"), Decimal("20")]
    assert table.cagr is not None
    assert table.cagr.value.quantize(Decimal("1E-9")) == Decimal("0.148912529")
    assert table.steps[0].end_fact_id == table.steps[1].start_fact_id


def test_growth_is_order_independent() -> None:
    facts = [year("100", [2020]), year("110", [2021]), year("132", [2022])]
    assert growth_table(facts) == growth_table(list(reversed(facts)))


def test_growth_of_counts_keeps_unit() -> None:
    table = growth_table(
        [
            year("80", [2020], unit=Unit.COUNT, currency=None),
            year("100", [2021], unit=Unit.COUNT, currency=None),
        ]
    )
    assert table.unit is Unit.COUNT
    assert table.currency is None
    assert table.steps[0].change_pct == Decimal("25")
    assert table.cagr is not None


def test_growth_decline() -> None:
    table = growth_table([year("100", [2020]), year("50", [2021])])
    assert table.steps[0].change_pct == Decimal("-50")
    assert table.cagr is not None
    assert abs(table.cagr.value - Decimal("-0.5")) < Decimal("1E-24")


def test_unequal_periods_have_no_cagr() -> None:
    table = growth_table(
        [
            year("100", [2020]),
            fact("110", period=(date(2021, 1, 1), date(2021, 6, 30))),
        ]
    )
    assert table.steps[0].change_pct == Decimal("10")
    assert table.cagr is None


def test_a_gap_year_has_no_cagr() -> None:
    table = growth_table([year("100", [2020]), year("121", [2022])])
    assert table.cagr is None


def test_growth_needs_two_periods() -> None:
    with pytest.raises(BreakdownError, match="at least two periods"):
        growth_table([year("100", [2020])])


def test_growth_refuses_an_instant() -> None:
    with pytest.raises(BreakdownError, match="duration period"):
        growth_table(
            [
                year("100", [2020]),
                fact("110", period=(None, None), instant=date(2021, 12, 31)),
            ]
        )


def test_growth_refuses_a_proposed_fact() -> None:
    with pytest.raises(ExportBlocked, match="not published"):
        growth_table(
            [
                year("100", [2020]),
                year(
                    "110",
                    [2021],
                    status=FactStatus.PROPOSED,
                    verified_locator_resolves=None,
                ),
            ]
        )


@pytest.mark.parametrize(
    "change",
    [
        {"metric_id": "gross_profit"},
        {"basis": Basis.ADJUSTED},
        {"currency": "EUR"},
        {"entity_id": UUID(int=9)},
    ],
)
def test_growth_refuses_a_different_series(change: dict[str, object]) -> None:
    with pytest.raises(BreakdownError, match="differs from the series"):
        growth_table([year("100", [2020]), year("110", [2021], **change)])


def test_growth_refuses_overlapping_periods() -> None:
    with pytest.raises(BreakdownError, match="overlaps"):
        growth_table(
            [
                year("100", [2020]),
                fact("110", period=(date(2020, 6, 1), date(2021, 5, 31))),
            ]
        )


def test_growth_refuses_a_duplicate_period() -> None:
    with pytest.raises(BreakdownError, match="overlaps"):
        growth_table([year("100", [2020]), year("110", [2020])])


def test_growth_refuses_a_zero_start() -> None:
    with pytest.raises(InvalidDivision, match="non-zero starting value"):
        growth_table([year("0", [2020]), year("10", [2021])])


def _growth_payload() -> dict[str, object]:
    return three_year_growth().model_dump()


def test_model_refuses_a_forged_change() -> None:
    payload = _growth_payload()
    payload["steps"][0]["change_pct"] = Decimal("11")  # type: ignore[index]
    with pytest.raises(ValidationError, match="change_pct does not match"):
        GrowthTable.model_validate(payload)


def test_model_refuses_a_forged_cagr() -> None:
    payload = _growth_payload()
    payload["cagr"] = Quantity(value=Decimal("0.5"), unit=Unit.RATIO)
    with pytest.raises(ValidationError, match="cagr does not match"):
        GrowthTable.model_validate(payload)


def test_model_refuses_a_cagr_in_points() -> None:
    payload = _growth_payload()
    assert payload["cagr"] is not None
    value = payload["cagr"]["value"]  # type: ignore[index]
    payload["cagr"] = Quantity(value=value, unit=Unit.PERCENT)
    with pytest.raises(ValidationError, match="0-1 ratio"):
        GrowthTable.model_validate(payload)


def test_model_refuses_a_missing_cagr() -> None:
    payload = _growth_payload()
    payload["cagr"] = None
    with pytest.raises(ValidationError, match="cagr does not match"):
        GrowthTable.model_validate(payload)


def test_model_refuses_a_broken_chain() -> None:
    payload = _growth_payload()
    payload["steps"][1]["start_fact_id"] = uuid4()  # type: ignore[index]
    with pytest.raises(ValidationError, match="steps do not chain"):
        GrowthTable.model_validate(payload)


def test_model_refuses_cagr_on_uneven_periods() -> None:
    table = growth_table(
        [
            year("100", [2020]),
            fact("110", period=(date(2021, 1, 1), date(2021, 6, 30))),
        ]
    )
    payload = table.model_dump()
    payload["cagr"] = Quantity(value=Decimal("0.1"), unit=Unit.RATIO)
    with pytest.raises(ValidationError, match="only defined for contiguous"):
        GrowthTable.model_validate(payload)


def test_step_refuses_touching_periods() -> None:
    with pytest.raises(ValidationError, match="overlap or touch"):
        GrowthStep(
            start_fact_id=uuid4(),
            end_fact_id=uuid4(),
            start_period_start=date(2020, 1, 1),
            start_period_end=date(2020, 12, 31),
            end_period_start=date(2020, 12, 31),
            end_period_end=date(2021, 12, 31),
            start_value=Decimal("1"),
            end_value=Decimal("2"),
            change_pct=Decimal("100"),
        )


def test_segment_mix_reconciles_an_identity() -> None:
    total = fact("1000")
    mix = segment_mix(
        total,
        [("Enterprise", fact("600")), ("SMB", fact("400"))],
        registry=REGISTRY,
    )
    assert mix.sum_value == Decimal("1000")
    assert mix.difference == Decimal("0")
    assert mix.reconciled is True
    assert mix.rule is ReconciliationRule.IDENTITY
    assert mix.tolerance_pct == Decimal("0")
    assert [segment.share_pct for segment in mix.segments] == [Decimal("60"), Decimal("40")]
    assert mix.total_fact_id == total.fact_id


def test_segment_mix_records_a_shortfall() -> None:
    mix = segment_mix(
        fact("1000"),
        [("Enterprise", fact("600")), ("SMB", fact("390"))],
        registry=REGISTRY,
    )
    assert mix.sum_value == Decimal("990")
    assert mix.difference == Decimal("-10")
    assert mix.reconciled is False
    assert mix.segments[1].share_pct == Decimal("39")


def test_segment_mix_records_an_excess() -> None:
    mix = segment_mix(
        fact("1000"),
        [("Enterprise", fact("600")), ("SMB", fact("420"))],
        registry=REGISTRY,
    )
    assert mix.difference == Decimal("20")
    assert mix.reconciled is False


def test_identity_refuses_a_rounding_gap() -> None:
    mix = segment_mix(
        fact("1000"),
        [("Enterprise", fact("600")), ("SMB", fact("400.001"))],
        registry=REGISTRY,
    )
    assert mix.difference == Decimal("0.001")
    assert mix.reconciled is False


def test_segment_mix_of_an_estimate_is_not_checked() -> None:
    total = market("1000")
    mix = segment_mix(
        total,
        [("North", market("400")), ("South", market("600"))],
        registry=REGISTRY,
    )
    assert mix.rule is ReconciliationRule.NONE
    assert mix.reconciled is None
    assert [segment.share_pct for segment in mix.segments] == [Decimal("40"), Decimal("60")]


def test_segment_mix_uses_the_metric_tolerance() -> None:
    registry = tolerance_registry("5")
    within = segment_mix(
        fact("1000"),
        [("Enterprise", fact("600")), ("SMB", fact("420"))],
        registry=registry,
    )
    beyond = segment_mix(
        fact("1000"),
        [("Enterprise", fact("600")), ("SMB", fact("460"))],
        registry=registry,
    )
    assert within.reconciled is True
    assert beyond.reconciled is False


def test_segment_mix_sorts_labels() -> None:
    names = [("SMB", fact("400")), ("Enterprise", fact("600"))]
    mix = segment_mix(fact("1000"), names, registry=REGISTRY)
    assert [segment.segment for segment in mix.segments] == ["Enterprise", "SMB"]


def _mix_payload() -> dict[str, object]:
    return segment_mix(
        fact("1000"),
        [("Enterprise", fact("600")), ("SMB", fact("400"))],
        registry=REGISTRY,
    ).model_dump()


def test_model_refuses_a_forged_share() -> None:
    payload = _mix_payload()
    payload["segments"][0]["share_pct"] = Decimal("59")  # type: ignore[index]
    with pytest.raises(ValidationError, match="share of Enterprise"):
        SegmentMix.model_validate(payload)


def test_model_refuses_a_forged_sum() -> None:
    payload = _mix_payload()
    payload["sum_value"] = Decimal("999")
    with pytest.raises(ValidationError, match="sum_value does not match"):
        SegmentMix.model_validate(payload)


def test_model_refuses_a_forged_difference() -> None:
    payload = _mix_payload()
    payload["difference"] = Decimal("1")
    with pytest.raises(ValidationError, match="difference does not match"):
        SegmentMix.model_validate(payload)


def test_model_refuses_a_forged_reconciliation() -> None:
    payload = segment_mix(
        fact("1000"),
        [("Enterprise", fact("600")), ("SMB", fact("390"))],
        registry=REGISTRY,
    ).model_dump()
    payload["reconciled"] = True
    with pytest.raises(ValidationError, match="reconciled does not match"):
        SegmentMix.model_validate(payload)


def test_model_refuses_a_reconciliation_for_a_none_rule() -> None:
    payload = segment_mix(
        market("1000"),
        [("North", market("400")), ("South", market("600"))],
        registry=REGISTRY,
    ).model_dump()
    payload["reconciled"] = True
    with pytest.raises(ValidationError, match="not reconciled"):
        SegmentMix.model_validate(payload)


def test_model_refuses_an_identity_with_a_tolerance() -> None:
    payload = _mix_payload()
    payload["tolerance_pct"] = Decimal("5")
    with pytest.raises(ValidationError, match="identity reconciles exactly"):
        SegmentMix.model_validate(payload)


def test_model_refuses_duplicate_labels() -> None:
    payload = _mix_payload()
    payload["segments"][1]["segment"] = "Enterprise"  # type: ignore[index]
    with pytest.raises(ValidationError, match="labels must be unique"):
        SegmentMix.model_validate(payload)


def test_segment_label_refuses_whitespace() -> None:
    with pytest.raises(ValidationError, match="surrounding whitespace"):
        SegmentShare(
            segment=" SMB",
            fact_id=uuid4(),
            value=Decimal("1"),
            share_pct=Decimal("1"),
        )


def test_segment_label_must_be_one_line() -> None:
    with pytest.raises(ValidationError, match="single line"):
        SegmentShare(
            segment="SMB\nEnterprise",
            fact_id=uuid4(),
            value=Decimal("1"),
            share_pct=Decimal("1"),
        )


@pytest.mark.parametrize("name", ["", "  ", "North\nSouth", "x" * 101])
def test_mix_refuses_an_invalid_label(name: str) -> None:
    with pytest.raises(BreakdownError):
        segment_mix(fact("1000"), [(name, fact("600"))], registry=REGISTRY)


def test_mix_refuses_repeated_labels() -> None:
    with pytest.raises(BreakdownError, match="labels must be unique"):
        segment_mix(
            fact("1000"),
            [("SMB", fact("600")), ("SMB", fact("400"))],
            registry=REGISTRY,
        )


def test_mix_refuses_a_repeated_fact() -> None:
    part = fact("600")
    with pytest.raises(BreakdownError, match="appears more than once"):
        segment_mix(fact("1000"), [("A", part), ("B", part)], registry=REGISTRY)


def test_mix_refuses_the_total_as_a_part() -> None:
    total = fact("1000")
    with pytest.raises(BreakdownError, match="cannot also be a part"):
        segment_mix(total, [("All", total)], registry=REGISTRY)


def test_mix_refuses_a_part_from_another_period() -> None:
    with pytest.raises(BreakdownError, match="total's period"):
        segment_mix(
            fact("1000"),
            [("SMB", year("600", [2020]))],
            registry=REGISTRY,
        )


def test_mix_refuses_a_part_from_another_series() -> None:
    with pytest.raises(BreakdownError, match="differs from the series"):
        segment_mix(
            fact("1000"),
            [("SMB", fact("600", metric_id="gross_profit"))],
            registry=REGISTRY,
        )


def test_mix_refuses_an_unpublished_part() -> None:
    with pytest.raises(ExportBlocked, match="not published"):
        segment_mix(
            fact("1000"),
            [("SMB", fact("600", status=FactStatus.PROPOSED, verified_locator_resolves=None))],
            registry=REGISTRY,
        )


@pytest.mark.parametrize("total_value", ["0", "-1000"])
def test_mix_refuses_a_non_positive_total(total_value: str) -> None:
    with pytest.raises(BreakdownError, match="positive total"):
        segment_mix(fact(total_value), [("SMB", fact("600"))], registry=REGISTRY)


def test_mix_refuses_an_empty_split() -> None:
    with pytest.raises(BreakdownError, match="at least one part"):
        segment_mix(fact("1000"), [], registry=REGISTRY)


def test_mix_does_not_guess_an_unknown_metric() -> None:
    with pytest.raises(UnknownMetric):
        segment_mix(
            fact("1000", metric_id="order_backlog_value"),
            [("SMB", fact("600", metric_id="order_backlog_value"))],
            registry=REGISTRY,
        )


def test_market_share_in_points() -> None:
    part = market_share(fact("250"), market("1000"))
    assert part.value == Decimal("25")
    assert part.unit is Unit.PERCENT
    assert part.currency is None


def test_market_share_needs_the_same_period() -> None:
    with pytest.raises(BreakdownError, match="same period"):
        market_share(fact("250"), market("1000", period=FULL_YEAR[2020]))


def test_market_share_needs_revenue() -> None:
    with pytest.raises(BreakdownError, match="revenue fact"):
        market_share(fact("250", metric_id="gross_profit"), market("1000"))


def test_market_share_needs_a_market_size() -> None:
    with pytest.raises(BreakdownError, match="market-size fact"):
        market_share(fact("250"), fact("1000", metric_id="revenue"))


def test_market_share_needs_an_estimate() -> None:
    with pytest.raises(BreakdownError, match="is an estimate"):
        market_share(fact("250"), market("1000", basis=Basis.REPORTED))


def test_market_share_refuses_an_instant() -> None:
    with pytest.raises(BreakdownError, match="duration period"):
        market_share(
            fact("250", period=(None, None), instant=date(2024, 12, 31)),
            market("1000", period=(None, None), instant=date(2024, 12, 31)),
        )


def test_market_share_refuses_mixed_currencies() -> None:
    with pytest.raises(CurrencyMismatch):
        market_share(fact("250"), market("1000", currency="EUR"))


def test_market_share_refuses_an_unpublished_market() -> None:
    with pytest.raises(ExportBlocked):
        market_share(
            fact("250"),
            market(
                "1000",
                status=FactStatus.PROPOSED,
                verified_locator_resolves=None,
            ),
        )


def test_market_share_refuses_a_zero_market() -> None:
    with pytest.raises(InvalidDivision, match="non-zero denominator"):
        market_share(fact("250"), market("0"))
