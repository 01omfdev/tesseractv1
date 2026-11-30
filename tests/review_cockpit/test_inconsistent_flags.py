from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError

from cddw.analysis.seed import default_registry
from cddw.review_cockpit import (
    Claim,
    ClaimFlag,
    FlagKind,
    inconsistent_figures_flags,
    new_claim,
    unsupported_claim_flags,
)
from cddw.source_ledger import Basis, ExtractionMethod, Fact, FactStatus, Unit

NOW = datetime(2026, 11, 21, 9, 0, tzinfo=UTC)
CLIENT = UUID(int=2)
ENGAGEMENT = UUID(int=3)
REGISTRY = default_registry(published_at=NOW)
SECTIONS = ("executive_summary", "market_overview", "revenue_analysis")


def fact(
    value: str,
    *,
    metric_id: str = "revenue",
    basis: Basis = Basis.REPORTED,
    period_start: date | None = date(2024, 1, 1),
    period_end: date | None = date(2024, 12, 31),
    unit: Unit = Unit.CURRENCY,
    currency: str | None = "USD",
    **overrides: object,
) -> Fact:
    data: dict[str, object] = {
        "fact_id": uuid4(),
        "client_id": CLIENT,
        "engagement_id": ENGAGEMENT,
        "entity_id": UUID(int=4),
        "metric_id": metric_id,
        "registry_version": 1,
        "period_start": period_start,
        "period_end": period_end,
        "value": Decimal(value),
        "unit": unit,
        "scale": 1,
        "currency": currency,
        "basis": basis,
        "source_doc_id": UUID(int=5),
        "source_locator": "ixbrl:test:Series|d-2024-01-01-2024-12-31|USD|1",
        "extraction_method": ExtractionMethod.XBRL,
        "extractor_version": "test-0",
        "created_at": NOW,
        "created_by": "tester",
    }
    data.update(overrides)
    return Fact.model_validate(data)


def claim(sentence: str, *sources: Fact, section_id: str = SECTIONS[0]) -> Claim:
    return new_claim(
        client_id=CLIENT,
        engagement_id=ENGAGEMENT,
        section_id=section_id,
        assertion=sentence,
        fact_ids=[source.fact_id for source in sources],
        created_at=NOW,
        created_by="analyst",
    )


def ledger(*records: Fact) -> dict[UUID, Fact]:
    return {record.fact_id: record for record in records}


def test_two_sections_with_different_values_flag_each_other() -> None:
    first_fact = fact("1000")
    second_fact = fact("1200")
    first = claim("Revenue reached 1,000 in 2024.", first_fact, section_id=SECTIONS[0])
    second = claim("Revenue reached 1,200 in 2024.", second_fact, section_id=SECTIONS[1])

    flags = inconsistent_figures_flags([first, second], ledger(first_fact, second_fact), REGISTRY)

    assert len(flags) == 2
    assert {flag.kind for flag in flags} == {FlagKind.INCONSISTENT_FIGURES}
    assert {flag.claim_id for flag in flags} == {first.claim_id, second.claim_id}
    assert {flag.related_claim_id for flag in flags} == {first.claim_id, second.claim_id}
    assert len({flag.detail for flag in flags}) == 1
    assert flags[0].detail == (
        "revenue differs across sections (executive_summary vs market_overview): "
        "values 1000 currency and 1200 currency"
    )


def test_values_within_the_metric_tolerance_agree() -> None:
    first_fact = fact("1000", metric_id="market_size", basis=Basis.ESTIMATE)
    second_fact = fact("1200", metric_id="market_size", basis=Basis.ESTIMATE)
    first = claim("The market reached 1,000 in 2024.", first_fact, section_id=SECTIONS[0])
    second = claim("The market reached 1,200 in 2024.", second_fact, section_id=SECTIONS[1])
    assert (
        inconsistent_figures_flags([first, second], ledger(first_fact, second_fact), REGISTRY) == ()
    )


def test_values_beyond_the_metric_tolerance_disagree() -> None:
    first_fact = fact("1000", metric_id="market_size", basis=Basis.ESTIMATE)
    second_fact = fact("1500", metric_id="market_size", basis=Basis.ESTIMATE)
    first = claim("The market reached 1,000 in 2024.", first_fact, section_id=SECTIONS[0])
    second = claim("The market reached 1,500 in 2024.", second_fact, section_id=SECTIONS[1])
    flags = inconsistent_figures_flags([first, second], ledger(first_fact, second_fact), REGISTRY)
    assert len(flags) == 2


def test_two_claims_in_one_section_are_not_across_sections() -> None:
    first_fact = fact("1000")
    second_fact = fact("1200")
    first = claim("Revenue reached 1,000 in 2024.", first_fact)
    second = claim("Revenue reached 1,200 in 2024.", second_fact)
    assert (
        inconsistent_figures_flags([first, second], ledger(first_fact, second_fact), REGISTRY) == ()
    )


def test_citing_one_fact_twice_is_consistent() -> None:
    shared = fact("1000")
    first = claim("Revenue reached 1,000 in 2024.", shared, section_id=SECTIONS[0])
    second = claim("Revenue was 1,000 in 2024.", shared, section_id=SECTIONS[1])
    assert inconsistent_figures_flags([first, second], ledger(shared), REGISTRY) == ()


def test_a_different_period_is_a_different_series() -> None:
    first_fact = fact("1000")
    second_fact = fact("1200", period_start=date(2023, 1, 1), period_end=date(2023, 12, 31))
    first = claim("Revenue reached 1,000 in 2024.", first_fact, section_id=SECTIONS[0])
    second = claim("Revenue reached 1,200 in 2023.", second_fact, section_id=SECTIONS[1])
    assert (
        inconsistent_figures_flags([first, second], ledger(first_fact, second_fact), REGISTRY) == ()
    )


def test_a_different_basis_is_a_different_series() -> None:
    reported = fact("1000")
    adjusted = fact("1200", basis=Basis.ADJUSTED)
    first = claim("Reported revenue reached 1,000.", reported, section_id=SECTIONS[0])
    second = claim("Adjusted revenue reached 1,200.", adjusted, section_id=SECTIONS[1])
    assert inconsistent_figures_flags([first, second], ledger(reported, adjusted), REGISTRY) == ()


def test_a_different_metric_is_a_different_series() -> None:
    revenue = fact("1000")
    capex = fact("1200", metric_id="capex")
    first = claim("Revenue reached 1,000 in 2024.", revenue, section_id=SECTIONS[0])
    second = claim("Capex reached 1,200 in 2024.", capex, section_id=SECTIONS[1])
    assert inconsistent_figures_flags([first, second], ledger(revenue, capex), REGISTRY) == ()


def test_mixed_units_disagree() -> None:
    money = fact("1000")
    count = fact("1000", unit=Unit.COUNT, currency=None)
    first = claim("Revenue reached 1,000 in 2024.", money, section_id=SECTIONS[0])
    second = claim("Headcount reached 1,000 in 2024.", count, section_id=SECTIONS[1])
    flags = inconsistent_figures_flags([first, second], ledger(money, count), REGISTRY)
    assert len(flags) == 2
    assert "units count and currency" in flags[0].detail


def test_mixed_currencies_disagree() -> None:
    dollars = fact("1000")
    pounds = fact("1000", currency="GBP")
    first = claim("Revenue reached 1,000 in 2024.", dollars, section_id=SECTIONS[0])
    second = claim("Revenue reached 1,000 in 2024.", pounds, section_id=SECTIONS[1])
    flags = inconsistent_figures_flags([first, second], ledger(dollars, pounds), REGISTRY)
    assert len(flags) == 2
    assert "currencies GBP and USD" in flags[0].detail


def test_a_cited_fact_missing_from_the_ledger_is_ignored() -> None:
    stored = fact("1000")
    absent = fact("1200")
    first = claim("Revenue reached 1,000 in 2024.", stored, section_id=SECTIONS[0])
    second = claim("Revenue reached 1,200 in 2024.", absent, section_id=SECTIONS[1])
    assert inconsistent_figures_flags([first, second], ledger(stored), REGISTRY) == ()


def test_a_rejected_fact_cited_in_the_draft_still_disagrees() -> None:
    current = fact("1000")
    rejected = fact("1200", status=FactStatus.REJECTED)
    first = claim("Revenue reached 1,000 in 2024.", current, section_id=SECTIONS[0])
    second = claim("Revenue reached 1,200 in 2024.", rejected, section_id=SECTIONS[1])
    flags = inconsistent_figures_flags([first, second], ledger(current, rejected), REGISTRY)
    assert len(flags) == 2


def test_three_sections_flag_every_pair() -> None:
    records = [fact("1000"), fact("1100"), fact("1200")]
    claims = [
        claim(f"Revenue reached {value} in 2024.", record, section_id=section)
        for value, record, section in zip(
            ("1,000", "1,100", "1,200"), records, SECTIONS, strict=True
        )
    ]
    flags = inconsistent_figures_flags(claims, ledger(*records), REGISTRY)
    assert len(flags) == 6
    assert {flag.claim_id for flag in flags} == {record_claim.claim_id for record_claim in claims}
    for record_claim in claims:
        own = [flag for flag in flags if flag.claim_id == record_claim.claim_id]
        assert len(own) == 2
        assert all(flag.related_claim_id != record_claim.claim_id for flag in own)


def test_detection_is_independent_of_input_order() -> None:
    first_fact = fact("1000")
    second_fact = fact("1200")
    first = claim("Revenue reached 1,000 in 2024.", first_fact, section_id=SECTIONS[0])
    second = claim("Revenue reached 1,200 in 2024.", second_fact, section_id=SECTIONS[1])
    facts = ledger(first_fact, second_fact)
    assert inconsistent_figures_flags([first, second], facts, REGISTRY) == (
        inconsistent_figures_flags([second, first], facts, REGISTRY)
    )


def test_repeating_a_claim_does_not_repeat_the_flags() -> None:
    first_fact = fact("1000")
    second_fact = fact("1200")
    first = claim("Revenue reached 1,000 in 2024.", first_fact, section_id=SECTIONS[0])
    second = claim("Revenue reached 1,200 in 2024.", second_fact, section_id=SECTIONS[1])
    facts = ledger(first_fact, second_fact)
    once = inconsistent_figures_flags([first, second], facts, REGISTRY)
    assert inconsistent_figures_flags([first, second, first], facts, REGISTRY) == once


def test_each_related_claim_gets_its_own_flag_id() -> None:
    first_fact = fact("1000")
    second_fact = fact("1200")
    third_fact = fact("1400")
    first = claim("Revenue reached 1,000 in 2024.", first_fact, section_id=SECTIONS[0])
    second = claim("Revenue reached 1,200 in 2024.", second_fact, section_id=SECTIONS[1])
    third = claim("Revenue reached 1,400 in 2024.", third_fact, section_id=SECTIONS[2])
    flags = inconsistent_figures_flags(
        [first, second, third], ledger(first_fact, second_fact, third_fact), REGISTRY
    )
    own = [flag for flag in flags if flag.claim_id == first.claim_id]
    assert len(own) == 2
    assert {flag.related_claim_id for flag in own} == {second.claim_id, third.claim_id}
    assert len({flag.flag_id for flag in own}) == 2


def test_the_pinned_flag_id_is_stable_across_machines() -> None:
    first_fact = fact("1000")
    second_fact = fact("1200")
    first = claim("Revenue reached 1,000 in 2024.", first_fact, section_id=SECTIONS[0])
    second = claim("Revenue reached 1,200 in 2024.", second_fact, section_id=SECTIONS[1])
    flags = inconsistent_figures_flags([first, second], ledger(first_fact, second_fact), REGISTRY)
    assert str(flags[0].flag_id) == "093dc929-b506-5757-a851-17bae0259f07"


def test_an_inconsistent_flag_must_name_the_other_claim() -> None:
    first_fact = fact("1000")
    second_fact = fact("1200")
    first = claim("Revenue reached 1,000 in 2024.", first_fact, section_id=SECTIONS[0])
    second = claim("Revenue reached 1,200 in 2024.", second_fact, section_id=SECTIONS[1])
    (flag,) = inconsistent_figures_flags(
        [first, second], ledger(first_fact, second_fact), REGISTRY
    )[:1]
    with pytest.raises(ValidationError, match="names the other claim"):
        ClaimFlag(
            flag_id=flag.flag_id,
            claim_id=flag.claim_id,
            kind=flag.kind,
            detail=flag.detail,
        )


def test_an_inconsistent_flag_cannot_relate_a_claim_to_itself() -> None:
    first_fact = fact("1000")
    second_fact = fact("1200")
    first = claim("Revenue reached 1,000 in 2024.", first_fact, section_id=SECTIONS[0])
    second = claim("Revenue reached 1,200 in 2024.", second_fact, section_id=SECTIONS[1])
    (flag,) = inconsistent_figures_flags(
        [first, second], ledger(first_fact, second_fact), REGISTRY
    )[:1]
    with pytest.raises(ValidationError, match="two different claims"):
        ClaimFlag(
            flag_id=flag.flag_id,
            claim_id=flag.claim_id,
            kind=flag.kind,
            detail=flag.detail,
            related_claim_id=flag.claim_id,
        )


def test_an_unsupported_flag_cannot_carry_a_related_claim() -> None:
    record = claim("The market grew strongly.")
    flag = unsupported_claim_flags([record])[0]
    with pytest.raises(ValidationError, match="carries no related claim"):
        ClaimFlag(
            flag_id=flag.flag_id,
            claim_id=flag.claim_id,
            kind=flag.kind,
            detail=flag.detail,
            related_claim_id=uuid4(),
        )


def test_a_forged_inconsistent_flag_id_is_refused() -> None:
    first_fact = fact("1000")
    second_fact = fact("1200")
    first = claim("Revenue reached 1,000 in 2024.", first_fact, section_id=SECTIONS[0])
    second = claim("Revenue reached 1,200 in 2024.", second_fact, section_id=SECTIONS[1])
    (flag,) = inconsistent_figures_flags(
        [first, second], ledger(first_fact, second_fact), REGISTRY
    )[:1]
    with pytest.raises(ValidationError, match="does not match"):
        ClaimFlag(
            flag_id=uuid4(),
            claim_id=flag.claim_id,
            kind=flag.kind,
            detail=flag.detail,
            related_claim_id=flag.related_claim_id,
        )
