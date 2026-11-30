from __future__ import annotations

from decimal import Decimal

import pytest
from pydantic import ValidationError

from cddw.analysis.calc import (
    CalculationError,
    CurrencyMismatch,
    InvalidDivision,
    Quantity,
    UnitMismatch,
    cagr,
    difference,
    percent_change,
    proportion,
    share,
    sum_quantities,
)
from cddw.source_ledger.enums import Unit


def money(value: str, currency: str = "USD") -> Quantity:
    return Quantity(value=Decimal(value), unit=Unit.CURRENCY, currency=currency)


def count(value: str) -> Quantity:
    return Quantity(value=Decimal(value), unit=Unit.COUNT)


def close(actual: Decimal, expected: str, places: str = "1E-28") -> bool:
    return abs(actual - Decimal(expected)) < Decimal(places)


def test_currency_quantity_round_trip() -> None:
    item = money("1234.56")
    assert item.value == Decimal("1234.56")
    assert item.unit is Unit.CURRENCY
    assert item.currency == "USD"


@pytest.mark.parametrize(
    "data",
    [
        {"value": "1", "unit": Unit.CURRENCY},
        {"value": "1", "unit": Unit.CURRENCY, "currency": "usd"},
        {"value": "1", "unit": Unit.CURRENCY, "currency": "US"},
        {"value": "1", "unit": Unit.COUNT, "currency": "USD"},
        {"value": "1", "unit": Unit.PERCENT, "currency": "EUR"},
        {"value": "1", "unit": Unit.COUNT, "extra": 1},
    ],
)
def test_bad_quantities_are_refused(data: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        Quantity.model_validate(data)


@pytest.mark.parametrize("bad", ["Infinity", "-Infinity", "NaN"])
def test_non_finite_values_are_refused(bad: str) -> None:
    with pytest.raises(ValidationError):
        Quantity(value=Decimal(bad), unit=Unit.COUNT)


def test_quantity_is_frozen() -> None:
    item = count("5")
    with pytest.raises(ValidationError):
        item.value = Decimal("6")


def test_sum_is_decimal_exact() -> None:
    total = sum_quantities([money("0.1"), money("0.2")])
    assert total.value == Decimal("0.3")
    assert total.currency == "USD"


def test_sum_of_counts_keeps_unit() -> None:
    total = sum_quantities([count("2"), count("3"), count("5")])
    assert total.value == Decimal("10")
    assert total.unit is Unit.COUNT
    assert total.currency is None


def test_sum_needs_a_value() -> None:
    with pytest.raises(CalculationError, match="at least one value"):
        sum_quantities([])


def test_sum_refuses_mixed_units() -> None:
    with pytest.raises(UnitMismatch, match="currency and count"):
        sum_quantities([money("1"), count("1")])


def test_sum_refuses_mixed_currencies() -> None:
    with pytest.raises(CurrencyMismatch, match="USD and EUR"):
        sum_quantities([money("1", "USD"), money("1", "EUR")])


def test_sum_is_order_deterministic() -> None:
    values = [money("10"), money("-3.5"), money("2.25")]
    first = sum_quantities(values)
    assert first.value == Decimal("8.75")
    assert first == sum_quantities(list(values))


def test_difference_of_currency() -> None:
    gross = difference(money("1000"), money("400"))
    assert gross.value == Decimal("600")
    assert gross.currency == "USD"


def test_difference_refuses_mixed_units() -> None:
    with pytest.raises(UnitMismatch, match="cannot subtract count from currency"):
        difference(money("1000"), count("400"))


def test_difference_refuses_mixed_currencies() -> None:
    with pytest.raises(CurrencyMismatch, match="cannot subtract EUR from USD"):
        difference(money("1000", "USD"), money("400", "EUR"))


def test_proportion_scales_a_currency_amount() -> None:
    part = proportion(money("1000"), Decimal("0.15"))
    assert part.value == Decimal("150.00")
    assert part.unit is Unit.CURRENCY
    assert part.currency == "USD"


def test_proportion_of_counts_keeps_unit() -> None:
    part = proportion(count("80"), Decimal("0.25"))
    assert part.value == Decimal("20.00")
    assert part.unit is Unit.COUNT
    assert part.currency is None


def test_proportion_bounds() -> None:
    assert proportion(money("100"), Decimal("0")).value == Decimal("0")
    assert proportion(money("100"), Decimal("1")).value == Decimal("100")


@pytest.mark.parametrize("ratio", ["-0.01", "1.01", "2"])
def test_proportion_refuses_a_ratio_outside_zero_to_one(ratio: str) -> None:
    with pytest.raises(CalculationError, match="between 0 and 1"):
        proportion(money("100"), Decimal(ratio))


@pytest.mark.parametrize("ratio", ["NaN", "Infinity"])
def test_proportion_refuses_a_non_finite_ratio(ratio: str) -> None:
    with pytest.raises(CalculationError, match="finite ratio"):
        proportion(money("100"), Decimal(ratio))


def test_share_in_percentage_points() -> None:
    part = share(money("25"), money("200"))
    assert part.value == Decimal("12.5")
    assert part.unit is Unit.PERCENT
    assert part.currency is None


def test_share_of_counts() -> None:
    part = share(count("1"), count("3"))
    assert part.unit is Unit.PERCENT
    assert part.value.quantize(Decimal("1E-10")) == Decimal("33.3333333333")


def test_share_refuses_zero_denominator() -> None:
    with pytest.raises(InvalidDivision, match="non-zero denominator"):
        share(money("5"), money("0"))


def test_share_refuses_negative_denominator() -> None:
    with pytest.raises(InvalidDivision, match="positive denominator"):
        share(money("5"), money("-10"))


def test_share_refuses_mixed_units() -> None:
    with pytest.raises(UnitMismatch):
        share(money("5"), count("10"))


def test_share_refuses_mixed_currencies() -> None:
    with pytest.raises(CurrencyMismatch):
        share(money("5", "USD"), money("10", "EUR"))


def test_percent_change_positive() -> None:
    change = percent_change(money("100"), money("110"))
    assert close(change.value, "10")
    assert change.unit is Unit.PERCENT


def test_percent_change_negative() -> None:
    change = percent_change(money("110"), money("100"))
    assert change.value.quantize(Decimal("1E-9")) == Decimal("-9.090909091")


def test_percent_change_refuses_zero_start() -> None:
    with pytest.raises(InvalidDivision, match="non-zero starting value"):
        percent_change(money("0"), money("10"))


def test_percent_change_refuses_mixed_units() -> None:
    with pytest.raises(UnitMismatch):
        percent_change(count("1"), money("2"))


def test_cagr_two_years() -> None:
    rate = cagr(money("100"), money("121"), Decimal(2))
    assert close(rate.value, "0.1")
    assert rate.unit is Unit.RATIO


def test_cagr_three_years() -> None:
    rate = cagr(money("100"), money("133.1"), Decimal(3))
    assert close(rate.value, "0.1")


def test_cagr_known_rri_value() -> None:
    # Excel RRI(10, 100, 200) = 0.071773462536293...
    rate = cagr(money("100"), money("200"), Decimal(10))
    assert rate.value.quantize(Decimal("1E-9")) == Decimal("0.071773463")


def test_cagr_decline() -> None:
    rate = cagr(money("100"), money("50"), Decimal(1))
    assert close(rate.value, "-0.5")


def test_cagr_to_zero_is_minus_one() -> None:
    rate = cagr(money("100"), money("0"), Decimal(5))
    assert rate.value == Decimal("-1")


def test_cagr_fractional_periods() -> None:
    # 100 -> 110 over half a period compounds to 1.1**2 - 1.
    rate = cagr(money("100"), money("110"), Decimal("0.5"))
    assert close(rate.value, "0.21")


def test_cagr_flat_is_exactly_zero() -> None:
    rate = cagr(money("100"), money("100"), Decimal(4))
    assert rate.value == Decimal("0")


def test_cagr_reproduces_the_end_value() -> None:
    rate = cagr(money("100"), money("121"), Decimal(2))
    compounded = (1 + rate.value) ** 2 * Decimal(100)
    assert close(compounded, "121", places="1E-24")


@pytest.mark.parametrize(
    ("start", "end", "periods", "message"),
    [
        ("100", "121", "0", "positive number of periods"),
        ("100", "121", "-2", "positive number of periods"),
        ("0", "121", "2", "positive starting value"),
        ("-100", "121", "2", "positive starting value"),
        ("100", "-1", "2", "negative ending value"),
    ],
)
def test_cagr_refusals(start: str, end: str, periods: str, message: str) -> None:
    with pytest.raises(InvalidDivision, match=message):
        cagr(money(start), money(end), Decimal(periods))


def test_cagr_refuses_mixed_currencies() -> None:
    with pytest.raises(CurrencyMismatch):
        cagr(money("100", "USD"), money("121", "EUR"), Decimal(2))


def test_cagr_refuses_mixed_units() -> None:
    with pytest.raises(UnitMismatch):
        cagr(count("100"), money("121"), Decimal(2))
