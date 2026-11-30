from __future__ import annotations

from decimal import Decimal
from uuid import UUID

import pytest
from pydantic import ValidationError

from cddw.review_cockpit import ArithmeticAssertion, ArithmeticKind

ONE = UUID(int=201)
TWO = UUID(int=202)
THREE = UUID(int=203)


def assertion(**overrides: object) -> ArithmeticAssertion:
    data: dict[str, object] = {
        "kind": ArithmeticKind.SUM,
        "fact_ids": (ONE, TWO),
        "stated": Decimal("1234"),
        "tolerance": Decimal("0"),
    }
    data.update(overrides)
    return ArithmeticAssertion.model_validate(data)


def test_a_sum_carries_no_period_count() -> None:
    with pytest.raises(ValidationError, match="sum carries no period"):
        assertion(periods=3)


def test_a_sum_accepts_more_than_two_operands() -> None:
    record = assertion(fact_ids=(ONE, TWO, THREE))
    assert len(record.fact_ids) == 3


def test_an_assertion_needs_two_operands() -> None:
    with pytest.raises(ValidationError, match="at least 2"):
        assertion(fact_ids=(ONE,))


def test_a_percentage_change_needs_exactly_two_facts() -> None:
    with pytest.raises(ValidationError, match="exactly two"):
        assertion(kind=ArithmeticKind.PERCENT_CHANGE, fact_ids=(ONE, TWO, THREE))


def test_a_percentage_change_carries_no_period_count() -> None:
    with pytest.raises(ValidationError, match="percentage change carries no period"):
        assertion(kind=ArithmeticKind.PERCENT_CHANGE, periods=2)


def test_a_cagr_needs_its_period_count() -> None:
    with pytest.raises(ValidationError, match="CAGR assertion needs its period count"):
        assertion(kind=ArithmeticKind.CAGR)


def test_a_cagr_accepts_a_period_count() -> None:
    record = assertion(kind=ArithmeticKind.CAGR, periods=2)
    assert record.periods == 2


def test_a_period_count_must_be_positive() -> None:
    with pytest.raises(ValidationError):
        assertion(kind=ArithmeticKind.CAGR, periods=0)


def test_operands_must_not_repeat() -> None:
    with pytest.raises(ValidationError, match="must not repeat"):
        assertion(fact_ids=(ONE, ONE))


def test_a_tolerance_cannot_be_negative() -> None:
    with pytest.raises(ValidationError):
        assertion(tolerance=Decimal("-1"))


def test_an_unknown_kind_is_refused() -> None:
    with pytest.raises(ValidationError):
        assertion(kind="average")


def test_an_extra_field_is_refused() -> None:
    with pytest.raises(ValidationError):
        assertion(rounding="half_up")


def test_a_recorded_assertion_is_frozen() -> None:
    record = assertion()
    with pytest.raises(ValidationError):
        record.stated = Decimal("1")  # type: ignore[misc]
