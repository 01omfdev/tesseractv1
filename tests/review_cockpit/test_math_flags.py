from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError

from cddw.review_cockpit import (
    ArithmeticAssertion,
    ArithmeticKind,
    Claim,
    ClaimFlag,
    FlagKind,
    check_assertion,
    math_not_reconciled_flags,
    new_claim,
)
from cddw.source_ledger import Basis, ExtractionMethod, Fact, Unit

NOW = datetime(2026, 11, 21, 9, 0, tzinfo=UTC)
CLIENT = UUID(int=2)
ENGAGEMENT = UUID(int=3)
SECTION = "market_overview"
SENTENCE = "Total revenue reached 1,234 million dollars."
OTHER_SENTENCE = "Cost of sales reached 300 million dollars."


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


def claim(
    sentence: str,
    facts: tuple[Fact, ...],
    assertions: tuple[ArithmeticAssertion, ...] = (),
    **overrides: object,
) -> Claim:
    return new_claim(
        client_id=CLIENT,
        engagement_id=ENGAGEMENT,
        section_id=SECTION,
        assertion=sentence,
        fact_ids=[source.fact_id for source in facts],
        math=assertions,
        created_at=NOW,
        created_by="analyst",
        **overrides,  # type: ignore[arg-type]
    )


def sum_assertion(stated: str, tolerance: str = "0") -> ArithmeticAssertion:
    return ArithmeticAssertion(
        kind=ArithmeticKind.SUM,
        fact_ids=(_parts.fact_id, _costs.fact_id),
        stated=Decimal(stated),
        tolerance=Decimal(tolerance),
    )


def change_assertion(stated: str, tolerance: str = "0") -> ArithmeticAssertion:
    return ArithmeticAssertion(
        kind=ArithmeticKind.PERCENT_CHANGE,
        fact_ids=(_start.fact_id, _end.fact_id),
        stated=Decimal(stated),
        tolerance=Decimal(tolerance),
    )


def cagr_assertion(stated: str, tolerance: str = "0.000001") -> ArithmeticAssertion:
    return ArithmeticAssertion(
        kind=ArithmeticKind.CAGR,
        fact_ids=(_start.fact_id, _end.fact_id),
        stated=Decimal(stated),
        tolerance=Decimal(tolerance),
        periods=2,
    )


_parts = fact("1000", metric_id="revenue")
_costs = fact("234", metric_id="revenue")
_start = fact("1000", metric_id="revenue")
_end = fact("1250", metric_id="revenue")


def ledger(*records: Fact) -> dict[UUID, Fact]:
    return {record.fact_id: record for record in records}


def test_a_consistent_sum_yields_no_flag() -> None:
    record = claim(SENTENCE, (_parts, _costs), (sum_assertion("1234"),))
    assert math_not_reconciled_flags([record], ledger(_parts, _costs)) == ()


def test_a_sum_inside_its_tolerance_passes() -> None:
    record = claim(SENTENCE, (_parts, _costs), (sum_assertion("1234.4", "0.5"),))
    assert math_not_reconciled_flags([record], ledger(_parts, _costs)) == ()


def test_a_sum_beyond_its_tolerance_is_flagged() -> None:
    record = claim(SENTENCE, (_parts, _costs), (sum_assertion("1200"),))
    (flag,) = math_not_reconciled_flags([record], ledger(_parts, _costs))
    assert flag.kind is FlagKind.MATH_DOES_NOT_RECONCILE
    assert flag.claim_id == record.claim_id
    assert flag.assertion_index == 0
    assert flag.detail == "sum re-derives as 1234, the claim states 1200"


def test_a_consistent_percentage_change_yields_no_flag() -> None:
    record = claim(SENTENCE, (_start, _end), (change_assertion("25"),))
    assert math_not_reconciled_flags([record], ledger(_start, _end)) == ()


def test_a_percentage_change_beyond_its_tolerance_is_flagged() -> None:
    record = claim(SENTENCE, (_start, _end), (change_assertion("20"),))
    (flag,) = math_not_reconciled_flags([record], ledger(_start, _end))
    assert flag.detail == "percent_change re-derives as 25, the claim states 20"


def test_a_consistent_cagr_yields_no_flag() -> None:
    end = fact("1210", metric_id="revenue")
    assertion = ArithmeticAssertion(
        kind=ArithmeticKind.CAGR,
        fact_ids=(_start.fact_id, end.fact_id),
        stated=Decimal("10"),
        tolerance=Decimal("0.000001"),
        periods=2,
    )
    record = claim(SENTENCE, (_start, end), (assertion,))
    assert math_not_reconciled_flags([record], ledger(_start, end)) == ()


def test_a_cagr_beyond_its_tolerance_is_flagged() -> None:
    record = claim(SENTENCE, (_start, _end), (cagr_assertion("25"),))
    (flag,) = math_not_reconciled_flags([record], ledger(_start, _end))
    assert flag.kind is FlagKind.MATH_DOES_NOT_RECONCILE


def test_an_operand_missing_from_the_ledger_is_flagged() -> None:
    record = claim(SENTENCE, (_parts, _costs), (sum_assertion("1234"),))
    (flag,) = math_not_reconciled_flags([record], ledger(_parts))
    assert "cannot be checked" in flag.detail
    assert "not in the ledger" in flag.detail


def test_mixed_currencies_cannot_be_summed() -> None:
    pounds = fact("234", metric_id="revenue", currency="GBP")
    assertion = ArithmeticAssertion(
        kind=ArithmeticKind.SUM,
        fact_ids=(_parts.fact_id, pounds.fact_id),
        stated=Decimal("1234"),
        tolerance=Decimal("0"),
    )
    record = claim(SENTENCE, (_parts, pounds), (assertion,))
    (flag,) = math_not_reconciled_flags([record], ledger(_parts, pounds))
    assert flag.detail == "sum cannot be checked: cannot combine USD and GBP"


def test_mixed_units_cannot_be_divided() -> None:
    headcount = fact("500", unit=Unit.COUNT, currency=None, metric_id="employees")
    assertion = ArithmeticAssertion(
        kind=ArithmeticKind.PERCENT_CHANGE,
        fact_ids=(_parts.fact_id, headcount.fact_id),
        stated=Decimal("25"),
        tolerance=Decimal("0"),
    )
    record = claim(SENTENCE, (_parts, headcount), (assertion,))
    (flag,) = math_not_reconciled_flags([record], ledger(_parts, headcount))
    assert flag.detail == "percent_change cannot be checked: cannot divide currency by count"


def test_a_zero_start_is_flagged_not_divided() -> None:
    zero = fact("0", metric_id="revenue")
    assertion = ArithmeticAssertion(
        kind=ArithmeticKind.PERCENT_CHANGE,
        fact_ids=(zero.fact_id, _end.fact_id),
        stated=Decimal("25"),
        tolerance=Decimal("0"),
    )
    record = claim(SENTENCE, (zero, _end), (assertion,))
    (flag,) = math_not_reconciled_flags([record], ledger(zero, _end))
    assert "non-zero starting value" in flag.detail


def test_each_assertion_gets_its_own_flag() -> None:
    good = sum_assertion("1234")
    bad = change_assertion("20")
    record = claim(SENTENCE, (_parts, _costs, _start, _end), (good, bad))
    (flag,) = math_not_reconciled_flags([record], ledger(_parts, _costs, _start, _end))
    assert flag.assertion_index == 1


def test_two_flagged_assertions_get_two_ids() -> None:
    record = claim(
        SENTENCE,
        (_parts, _costs, _start, _end),
        (sum_assertion("1200"), change_assertion("20")),
    )
    flags = math_not_reconciled_flags([record], ledger(_parts, _costs, _start, _end))
    assert len(flags) == 2
    assert len({flag.flag_id for flag in flags}) == 2
    assert {flag.assertion_index for flag in flags} == {0, 1}


def test_a_claim_without_assertions_yields_nothing() -> None:
    record = claim(SENTENCE, (_parts, _costs))
    assert math_not_reconciled_flags([record], ledger(_parts, _costs)) == ()


def test_detection_is_independent_of_input_order() -> None:
    first = claim(SENTENCE, (_parts, _costs), (sum_assertion("1200"),))
    second = claim(OTHER_SENTENCE, (_parts,), ())
    facts = ledger(_parts, _costs)
    assert math_not_reconciled_flags([first, second], facts) == math_not_reconciled_flags(
        [second, first], facts
    )


def test_repeating_a_claim_does_not_repeat_the_flags() -> None:
    record = claim(SENTENCE, (_parts, _costs), (sum_assertion("1200"),))
    facts = ledger(_parts, _costs)
    assert math_not_reconciled_flags([record, record], facts) == math_not_reconciled_flags(
        [record], facts
    )


def test_check_assertion_reports_none_for_a_consistent_statement() -> None:
    record = claim(SENTENCE, (_parts, _costs), (sum_assertion("1234"),))
    assert check_assertion(record.claim_id, 0, record.math[0], ledger(_parts, _costs)) is None


def test_the_pinned_flag_id_is_stable_across_machines() -> None:
    record = claim(SENTENCE, (_parts, _costs), (sum_assertion("1200"),))
    (flag,) = math_not_reconciled_flags([record], ledger(_parts, _costs))
    assert str(flag.flag_id) == "22889a2c-dfbb-52f4-b529-5b721cf1b17f"


def test_a_maths_flag_cannot_carry_a_numeric_token() -> None:
    record = claim(SENTENCE, (_parts, _costs), (sum_assertion("1200"),))
    (flag,) = math_not_reconciled_flags([record], ledger(_parts, _costs))
    with pytest.raises(ValidationError, match="carries no numeric token"):
        ClaimFlag(
            flag_id=flag.flag_id,
            claim_id=flag.claim_id,
            kind=flag.kind,
            detail=flag.detail,
            assertion_index=flag.assertion_index,
            token="1,234",
        )


def test_a_maths_flag_must_name_its_assertion() -> None:
    record = claim(SENTENCE, (_parts, _costs), (sum_assertion("1200"),))
    (flag,) = math_not_reconciled_flags([record], ledger(_parts, _costs))
    with pytest.raises(ValidationError, match="names the assertion"):
        ClaimFlag(
            flag_id=flag.flag_id,
            claim_id=flag.claim_id,
            kind=flag.kind,
            detail=flag.detail,
        )


def test_a_forged_maths_flag_index_is_refused() -> None:
    record = claim(SENTENCE, (_parts, _costs), (sum_assertion("1200"),))
    (flag,) = math_not_reconciled_flags([record], ledger(_parts, _costs))
    with pytest.raises(ValidationError, match="does not match"):
        ClaimFlag(
            flag_id=flag.flag_id,
            claim_id=flag.claim_id,
            kind=flag.kind,
            detail=flag.detail,
            assertion_index=4,
        )
