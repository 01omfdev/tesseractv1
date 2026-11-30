from __future__ import annotations

from decimal import Decimal

import pytest

from cddw.review_cockpit import NumberToken, numeric_tokens
from cddw.source_ledger import Unit


def one(sentence: str) -> NumberToken:
    tokens = numeric_tokens(sentence)
    assert len(tokens) == 1, [token.text for token in tokens]
    return tokens[0]


def test_a_rate_is_read_in_percentage_points() -> None:
    token = one("Margin reached 12% in 2024.")
    assert token.value == Decimal("12")
    assert token.unit is Unit.PERCENT
    assert token.band == Decimal("0.5")
    assert token.text == "12%"


def test_a_decimal_rate_keeps_its_precision_band() -> None:
    token = one("Margin reached 12.5 per cent.")
    assert token.value == Decimal("12.5")
    assert token.band == Decimal("0.05")
    assert token.text == "12.5 per cent"


def test_the_word_percent_is_accepted() -> None:
    assert one("Costs rose 3 percent.").value == Decimal("3")


def test_a_currency_symbol_and_scale_word_give_base_units() -> None:
    token = one("Revenue reached $1.2bn in 2024.")
    assert token.value == Decimal("1200000000")
    assert token.unit is Unit.CURRENCY
    assert token.currency == "USD"
    assert token.band == Decimal("50000000")
    assert token.text == "$1.2bn"


def test_other_symbols_map_to_their_currency() -> None:
    assert one("Profit was £350m.").currency == "GBP"
    assert one("Profit was €5.").currency == "EUR"
    assert one("Profit was ¥100.").currency == "JPY"


def test_long_scale_words_scale_the_value() -> None:
    billion = one("Revenue was 1.2 billion.")
    trillion = one("Assets were 1.2 trillion.")
    thousand = one("Assets were 5 thousand.")
    assert billion.value == Decimal("1200000000")
    assert trillion.value == Decimal("1200000000000")
    assert thousand.value == Decimal("5000")


def test_thousands_separators_are_read() -> None:
    token = one("The company had 1,234 customers.")
    assert token.value == Decimal("1234")
    assert token.unit is None
    assert token.band == Decimal("0.5")


def test_a_two_decimal_number_has_a_smaller_band() -> None:
    assert one("The ratio was 1.25.").band == Decimal("0.005")


def test_a_negative_figure_keeps_its_sign() -> None:
    assert one("Margin fell -12%.").value == Decimal("-12")
    assert one("Margin fell \u22125%.").value == Decimal("-5")


@pytest.mark.parametrize(
    "sentence",
    [
        "Revenue grew in 2024.",
        "Revenue grew in FY2024.",
        "It ran from 1900 to 2099.",
        "The first quarter is Q1.",
        "The second half is H2.",
    ],
)
def test_years_and_labels_are_not_figures(sentence: str) -> None:
    assert numeric_tokens(sentence) == ()


def test_a_year_outside_the_range_is_a_figure() -> None:
    assert one("It ran to 2100.").value == Decimal("2100")


def test_tokens_are_in_reading_order_with_their_offsets() -> None:
    sentence = "Revenue reached $1.2 billion, up 12%."
    tokens = numeric_tokens(sentence)
    assert [token.text for token in tokens] == ["$1.2 billion", "12%"]
    for token in tokens:
        assert sentence[token.start : token.end] == token.text


def test_a_sentence_without_figures_has_no_tokens() -> None:
    assert numeric_tokens("The market grew strongly.") == ()
