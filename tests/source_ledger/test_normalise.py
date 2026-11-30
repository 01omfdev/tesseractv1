from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from cddw.analysis.registry import PeriodType
from cddw.source_ledger import (
    NormalisationError,
    NormalisedNumber,
    NormalisedPeriod,
    Unit,
    normalise_currency,
    normalise_number,
    normalise_period,
)

# --- numbers ---------------------------------------------------------------


def test_plain_integer_keeps_scale_one() -> None:
    number = normalise_number("1234", unit=Unit.COUNT)
    assert number == NormalisedNumber(value=Decimal("1234"), scale=1, unit=Unit.COUNT)


def test_us_thousands_and_cents() -> None:
    assert normalise_number("1,234,567", unit=Unit.COUNT).value == Decimal("1234567")
    assert normalise_number("1,234.56", unit=Unit.CURRENCY, currency="USD").value == Decimal(
        "1234.56"
    )


def test_continental_separators() -> None:
    assert normalise_number("1.234,56", unit=Unit.CURRENCY, currency="EUR").value == Decimal(
        "1234.56"
    )
    assert normalise_number("12,5", unit=Unit.PERCENT).value == Decimal("12.5")


@pytest.mark.parametrize("text", ["1,23,4", "1,2345", "1.234.567"])
def test_ambiguous_separators_are_refused(text: str) -> None:
    with pytest.raises(NormalisationError, match="ambiguous"):
        normalise_number(text, unit=Unit.COUNT)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("(1,234)", Decimal("-1234")),
        ("1,234-", Decimal("-1234")),
        ("\u22121,234", Decimal("-1234")),
        ("  1\u00a0234 ", Decimal("1234")),
    ],
)
def test_negatives_and_unicode_spaces(text: str, expected: Decimal) -> None:
    assert normalise_number(text, unit=Unit.COUNT).value == expected


def test_double_negative_is_refused() -> None:
    with pytest.raises(NormalisationError, match="double negative"):
        normalise_number("(1,234)-", unit=Unit.COUNT)


def test_scale_word_multiplies_and_is_reported() -> None:
    million = normalise_number("1,234 million", unit=Unit.CURRENCY, currency="USD")
    assert million.value == Decimal("1234000000")
    assert million.scale == 1_000_000
    assert normalise_number("1.5bn", unit=Unit.COUNT).value == Decimal("1500000000")


def test_explicit_scale_may_restate_the_suffix() -> None:
    assert normalise_number("1,234 million", unit=Unit.COUNT, scale=1_000_000).scale == 1_000_000


def test_explicit_scale_contradicting_the_suffix_is_refused() -> None:
    with pytest.raises(NormalisationError, match="contradicts"):
        normalise_number("1,234 million", unit=Unit.COUNT, scale=1_000)


def test_currency_symbol_supplies_the_code() -> None:
    number = normalise_number("£1,234", unit=Unit.CURRENCY)
    assert number.currency == "GBP"
    assert number.value == Decimal("1234")
    assert normalise_number("US$5m", unit=Unit.CURRENCY).currency == "USD"


def test_currency_prefix_contradicting_the_supplied_code_is_refused() -> None:
    with pytest.raises(NormalisationError, match="contradicts the supplied"):
        normalise_number("£1,234", unit=Unit.CURRENCY, currency="USD")


def test_currency_mark_on_a_non_currency_unit_is_refused() -> None:
    with pytest.raises(NormalisationError, match="non-currency unit"):
        normalise_number("£1,234", unit=Unit.COUNT)


def test_currency_unit_without_a_code_is_refused() -> None:
    with pytest.raises(NormalisationError, match="needs a currency code"):
        normalise_number("1,234", unit=Unit.CURRENCY)


def test_percent_sign_is_consumed_only_on_percent_units() -> None:
    number = normalise_number("12.5%", unit=Unit.PERCENT)
    assert number.value == Decimal("12.5")
    assert number.unit is Unit.PERCENT
    with pytest.raises(NormalisationError, match="non-percent unit"):
        normalise_number("12.5%", unit=Unit.COUNT)


def test_number_result_enforces_currency_shape() -> None:
    with pytest.raises(ValueError, match="only currency-unit"):
        NormalisedNumber(value=Decimal("1"), scale=1, unit=Unit.COUNT, currency="USD")


def test_normalise_currency_accepts_codes_and_unambiguous_symbols() -> None:
    assert normalise_currency("usd") == "USD"
    assert normalise_currency(" usd ") == "USD"
    assert normalise_currency("€") == "EUR"


@pytest.mark.parametrize("text", ["$", "¥", "XYZ"])
def test_normalise_currency_refuses_ambiguous_or_unknown_marks(text: str) -> None:
    with pytest.raises(NormalisationError):
        normalise_currency(text)


# --- periods ---------------------------------------------------------------


def test_instant_parses_the_point_in_time() -> None:
    assert normalise_period("as at 31 December 2024", period_type=PeriodType.INSTANT) == (
        NormalisedPeriod(instant=date(2024, 12, 31))
    )
    assert normalise_period("2024-12-31", period_type=PeriodType.INSTANT).instant == date(
        2024, 12, 31
    )


def test_instant_refuses_a_span() -> None:
    with pytest.raises(NormalisationError, match="not an instant date"):
        normalise_period("FY2024", period_type=PeriodType.INSTANT)


@pytest.mark.parametrize(
    ("text", "start", "end"),
    [
        ("FY2024", date(2024, 1, 1), date(2024, 12, 31)),
        ("fiscal year 2024", date(2024, 1, 1), date(2024, 12, 31)),
        ("2024", date(2024, 1, 1), date(2024, 12, 31)),
        ("H1 2024", date(2024, 1, 1), date(2024, 6, 30)),
        ("h2 2024", date(2024, 7, 1), date(2024, 12, 31)),
        ("Q3 2024", date(2024, 7, 1), date(2024, 9, 30)),
        ("q1 2024", date(2024, 1, 1), date(2024, 3, 31)),
        ("year ended 31 December 2024", date(2024, 1, 1), date(2024, 12, 31)),
        ("12 months ended 29 February 2024", date(2023, 3, 1), date(2024, 2, 29)),
    ],
)
def test_duration_shapes(text: str, start: date, end: date) -> None:
    assert normalise_period(text, period_type=PeriodType.DURATION) == NormalisedPeriod(
        period_start=start, period_end=end
    )


def test_bare_date_never_becomes_a_duration() -> None:
    with pytest.raises(NormalisationError, match="duration needs an explicit range"):
        normalise_period("31 December 2024", period_type=PeriodType.DURATION)


@pytest.mark.parametrize(
    "text", ["0 months ended 31 December 2024", "25 months ended 31 December 2024"]
)
def test_impossible_durations_are_refused(text: str) -> None:
    with pytest.raises(NormalisationError, match="not a supported duration"):
        normalise_period(text, period_type=PeriodType.DURATION)


def test_unrecognised_period_is_refused() -> None:
    with pytest.raises(NormalisationError, match="unrecognised period"):
        normalise_period("last year", period_type=PeriodType.DURATION)


def test_period_model_refuses_mixed_shape_and_inverted_range() -> None:
    with pytest.raises(ValueError, match="never both"):
        NormalisedPeriod(instant=date(2024, 1, 1), period_start=date(2024, 1, 1))
    with pytest.raises(ValueError, match="precedes"):
        NormalisedPeriod(period_start=date(2024, 12, 31), period_end=date(2024, 1, 1))
    with pytest.raises(ValueError, match="both endpoints"):
        NormalisedPeriod(period_start=date(2024, 1, 1))
