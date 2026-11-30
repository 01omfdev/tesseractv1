from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError

from cddw.review_cockpit import (
    ClaimFlag,
    FlagKind,
    new_claim,
    number_without_source_flags,
    unsupported_claim_flags,
)
from cddw.source_ledger import Basis, ExtractionMethod, Fact, Unit

NOW = datetime(2026, 11, 21, 9, 0, tzinfo=UTC)
CLIENT = UUID(int=2)
ENGAGEMENT = UUID(int=3)
SECTION = "market_overview"
MONEY = "The market reached $1.2 billion in 2024."


def fact(
    value: str,
    *,
    unit: Unit = Unit.CURRENCY,
    currency: str | None = "USD",
    **overrides: object,
) -> Fact:
    data: dict[str, object] = {
        "fact_id": uuid4(),
        "client_id": CLIENT,
        "engagement_id": ENGAGEMENT,
        "entity_id": UUID(int=4),
        "metric_id": "market_size",
        "registry_version": 1,
        "period_start": date(2024, 1, 1),
        "period_end": date(2024, 12, 31),
        "value": Decimal(value),
        "unit": unit,
        "scale": 1,
        "currency": currency,
        "basis": Basis.ESTIMATE,
        "source_doc_id": UUID(int=5),
        "source_locator": "ixbrl:test:MarketSize|d-2024-01-01-2024-12-31|USD|1",
        "extraction_method": ExtractionMethod.XBRL,
        "extractor_version": "test-0",
        "created_at": NOW,
        "created_by": "tester",
    }
    data.update(overrides)
    return Fact.model_validate(data)


def claim(assertion: str, *sources: Fact, **overrides: object):  # type: ignore[no-untyped-def]
    data: dict[str, object] = {
        "client_id": CLIENT,
        "engagement_id": ENGAGEMENT,
        "section_id": SECTION,
        "assertion": assertion,
        "fact_ids": tuple(source.fact_id for source in sources),
        "created_at": NOW,
        "created_by": "analyst",
    }
    data.update(overrides)
    return new_claim(**data)  # type: ignore[arg-type]


def test_a_rounded_figure_is_supported() -> None:
    source = fact("1234000000")
    record = claim(MONEY, source)
    assert number_without_source_flags([record], {source.fact_id: source}) == ()


def test_a_figure_outside_the_band_is_flagged() -> None:
    source = fact("1000000000")
    record = claim(MONEY, source)
    (flag,) = number_without_source_flags([record], {source.fact_id: source})
    assert flag.kind is FlagKind.NUMBER_WITHOUT_SOURCE
    assert flag.token == "$1.2 billion"
    assert flag.char_start == MONEY.index("$1.2")
    assert flag.detail == "$1.2 billion has no matching fact"


def test_the_rounding_band_is_inclusive() -> None:
    sentence = "The market reached $1.25 billion in 2024."
    inside = fact("1255000000")
    outside = fact("1255000001")
    assert number_without_source_flags([claim(sentence, inside)], {inside.fact_id: inside}) == ()
    (flag,) = number_without_source_flags([claim(sentence, outside)], {outside.fact_id: outside})
    assert flag.token == "$1.25 billion"


def test_a_rate_needs_a_percent_fact() -> None:
    sentence = "The margin reached 12% in 2024."
    counts = fact("12", unit=Unit.COUNT, currency=None)
    rates = fact("12", unit=Unit.PERCENT, currency=None)
    assert number_without_source_flags([claim(sentence, rates)], {rates.fact_id: rates}) == ()
    (flag,) = number_without_source_flags([claim(sentence, counts)], {counts.fact_id: counts})
    assert flag.token == "12%"


def test_a_currency_needs_the_same_currency() -> None:
    sentence = "Profit reached £350m in 2024."
    euros = fact("350000000", currency="EUR")
    pounds = fact("350000000", currency="GBP")
    assert number_without_source_flags([claim(sentence, pounds)], {pounds.fact_id: pounds}) == ()
    (flag,) = number_without_source_flags([claim(sentence, euros)], {euros.fact_id: euros})
    assert flag.token == "£350m"


def test_a_plain_figure_matches_any_unit() -> None:
    sentence = "The company had 1,200 employees in 2024."
    counts = fact("1200", unit=Unit.COUNT, currency=None)
    assert number_without_source_flags([claim(sentence, counts)], {counts.fact_id: counts}) == ()


def test_an_unlinked_fact_supplies_nothing() -> None:
    linked = fact("999")
    unlinked = fact("1000000000")
    record = claim(MONEY, linked)
    facts = {linked.fact_id: linked, unlinked.fact_id: unlinked}
    (flag,) = number_without_source_flags([record], facts)
    assert flag.token == "$1.2 billion"


def test_a_missing_linked_fact_supplies_nothing() -> None:
    record = claim(MONEY, fact("1000000000"))
    (flag,) = number_without_source_flags([record], {})
    assert flag.token == "$1.2 billion"


def test_a_claim_without_figures_yields_nothing() -> None:
    source = fact("1000000000")
    record = claim("The market grew strongly last year.", source)
    assert number_without_source_flags([record], {source.fact_id: source}) == ()


def test_two_identical_figures_get_two_flags() -> None:
    sentence = "Growth was 12% in 2024 and 12% in 2025."
    record = claim(sentence)
    flags = number_without_source_flags([record], {})
    assert len(flags) == 2
    assert [flag.token for flag in flags] == ["12%", "12%"]
    assert len({flag.flag_id for flag in flags}) == 2
    assert {flag.char_start for flag in flags} == {sentence.index("12%"), sentence.rindex("12%")}


def test_detection_is_independent_of_input_order() -> None:
    first = claim("Margin reached 12%.")
    second = claim("Profit reached £350m.", section_id="profit_analysis")
    assert number_without_source_flags([first, second], {}) == number_without_source_flags(
        [second, first], {}
    )


def test_repeating_a_claim_does_not_repeat_the_flags() -> None:
    record = claim("Margin reached 12%.")
    assert number_without_source_flags([record, record], {}) == number_without_source_flags(
        [record], {}
    )


def test_the_pinned_flag_id_is_stable_across_machines() -> None:
    source = fact("1000000000")
    (flag,) = number_without_source_flags([claim(MONEY, source)], {source.fact_id: source})
    assert str(flag.flag_id) == "093b58c7-7f64-58b6-9ccd-a1c0ce9d5ec6"


def test_a_number_flag_differs_from_the_unsupported_flag_of_the_same_claim() -> None:
    record = claim("Margin reached 12%.")
    number_flag = number_without_source_flags([record], {})[0]
    unsupported = unsupported_claim_flags([record])[0]
    assert number_flag.claim_id == unsupported.claim_id
    assert number_flag.flag_id != unsupported.flag_id


def test_a_number_flag_needs_its_token_and_offset() -> None:
    record = claim("Margin reached 12%.")
    flag = number_without_source_flags([record], {})[0]
    with pytest.raises(ValidationError, match="names the token"):
        ClaimFlag(
            flag_id=flag.flag_id,
            claim_id=flag.claim_id,
            kind=flag.kind,
            detail=flag.detail,
        )


def test_an_unsupported_flag_cannot_carry_a_token() -> None:
    record = claim("The market grew.")
    flag = unsupported_claim_flags([record])[0]
    with pytest.raises(ValidationError, match="carries no numeric token"):
        ClaimFlag(
            flag_id=flag.flag_id,
            claim_id=flag.claim_id,
            kind=flag.kind,
            detail=flag.detail,
            token="12%",
        )


def test_a_forged_number_flag_id_is_refused() -> None:
    record = claim("Margin reached 12%.")
    flag = number_without_source_flags([record], {})[0]
    with pytest.raises(ValidationError, match="does not match"):
        ClaimFlag(
            flag_id=uuid4(),
            claim_id=flag.claim_id,
            kind=flag.kind,
            detail=flag.detail,
            token=flag.token,
            char_start=flag.char_start,
        )
