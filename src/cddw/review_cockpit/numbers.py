"""Numeric tokens in a narrative claim, with the band their precision implies.

A token is read as written: the value is converted to base units (percentage
points for a rate, units for money before any scale word) and the band is half of
the last written place, scaled where needed. ``1.2 billion`` therefore means
1,200,000,000 ± 50,000,000, so a fact of 1,234,000,000 still supports it. Bare
years and numbers glued to a letter (``Q1``, ``H2``) are labels, not figures.
"""

from __future__ import annotations

import re
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from ..source_ledger.enums import Unit

_CURRENCIES = {"$": "USD", "£": "GBP", "€": "EUR", "¥": "JPY"}
_SCALES = {
    "thousand": Decimal(1).scaleb(3),
    "k": Decimal(1).scaleb(3),
    "million": Decimal(1).scaleb(6),
    "m": Decimal(1).scaleb(6),
    "billion": Decimal(1).scaleb(9),
    "bn": Decimal(1).scaleb(9),
    "b": Decimal(1).scaleb(9),
    "trillion": Decimal(1).scaleb(12),
}
_HALF = Decimal("0.5")
_YEAR = re.compile(r"\d{4}")

_NUMBER = re.compile(
    r"(?:(?P<currency>[£$€¥])\s?)?"
    r"(?P<sign>[-\u2212])?"
    r"(?P<number>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
    r"(?P<scale>\s*(?:thousand|million|billion|trillion|bn|k|m|b)\b)?"
    r"(?P<percent>\s*(?:%|per\s+cent|percent)(?!\w))?",
    re.IGNORECASE,
)


class NumberToken(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    text: str = Field(min_length=1)
    value: Decimal = Field(allow_inf_nan=False)
    unit: Unit | None = None
    currency: str | None = None
    band: Decimal = Field(ge=0, allow_inf_nan=False)
    start: int = Field(ge=0)
    end: int = Field(ge=1)


def _is_label(text: str, start: int) -> bool:
    return start > 0 and text[start - 1].isalnum()


def _is_year(raw: str, *, scale: str | None, percent: str | None, currency: str | None) -> bool:
    if scale is not None or percent is not None or currency is not None:
        return False
    if _YEAR.fullmatch(raw) is None:
        return False
    return 1900 <= int(raw) <= 2099


def numeric_tokens(assertion: str) -> tuple[NumberToken, ...]:
    """Every figure in the sentence, in reading order."""
    tokens: list[NumberToken] = []
    for match in _NUMBER.finditer(assertion):
        start = match.start()
        if _is_label(assertion, start):
            continue
        raw = match.group("number")
        scale_word = match.group("scale")
        percent = match.group("percent")
        currency = match.group("currency")
        if _is_year(raw, scale=scale_word, percent=percent, currency=currency):
            continue

        digits = raw.replace(",", "")
        places = len(digits.partition(".")[2])
        number = Decimal(digits)
        if percent is not None:
            value = number
            band = _HALF * Decimal(1).scaleb(-places)
            unit: Unit | None = Unit.PERCENT
            code = None
        else:
            factor = (
                _SCALES[scale_word.strip().casefold()] if scale_word is not None else Decimal(1)
            )
            value = number * factor
            band = _HALF * Decimal(1).scaleb(-places) * factor
            unit = Unit.CURRENCY if currency is not None else None
            code = _CURRENCIES[currency] if currency is not None else None
        if match.group("sign") is not None:
            value = -value

        text = match.group(0).strip()
        tokens.append(
            NumberToken(
                text=text,
                value=value,
                unit=unit,
                currency=code,
                band=band,
                start=start,
                end=start + len(text),
            )
        )
    return tuple(tokens)

# Number formatting with locale support
LOCALE_FORMATTING = ["en_US", "en_GB", "de_DE", "fr_FR"]
