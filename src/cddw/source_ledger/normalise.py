from __future__ import annotations

import calendar
import re
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .enums import Unit
from .models import Scale

if TYPE_CHECKING:
    from ..analysis.registry import PeriodType


class NormalisationError(ValueError):
    """The source text cannot be normalised without guessing."""


_SCALE_WORDS: dict[str, Scale] = {
    "thousand": 1_000,
    "k": 1_000,
    "million": 1_000_000,
    "mn": 1_000_000,
    "m": 1_000_000,
    "billion": 1_000_000_000,
    "bn": 1_000_000_000,
    "b": 1_000_000_000,
}

_CURRENCY_SYMBOLS = {
    "US$": "USD",
    "$US": "USD",
    "C$": "CAD",
    "A$": "AUD",
    "€": "EUR",
    "£": "GBP",
}
_CURRENCY_CODES = frozenset(
    {"USD", "EUR", "GBP", "CAD", "AUD", "CHF", "JPY", "CNY", "SEK", "NOK", "DKK", "SGD", "HKD"}
)

_CURRENCY_PREFIX = re.compile(r"^(US\$|\$US|C\$|A\$|[$€£¥]|[A-Za-z]{3})\s*")
_SCALE_SUFFIX = re.compile(r"(?i)\s*(thousand|million|billion|k|mn|m|bn|b)$")
_NUMBER = re.compile(r"^\d+(?:\.\d+)?$")

_DATE_FORMATS = ("%Y-%m-%d", "%d %B %Y", "%d %b %Y", "%B %d, %Y", "%b %d, %Y")


class NormalisedNumber(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    value: Decimal = Field(allow_inf_nan=False)
    scale: Scale
    unit: Unit
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")

    @model_validator(mode="after")
    def _currency(self) -> Self:
        if self.unit is Unit.CURRENCY and self.currency is None:
            raise ValueError("currency-unit numbers need an ISO 4217 code")
        if self.unit is not Unit.CURRENCY and self.currency is not None:
            raise ValueError("only currency-unit numbers carry a currency")
        return self


class NormalisedPeriod(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    instant: date | None = None
    period_start: date | None = None
    period_end: date | None = None

    @model_validator(mode="after")
    def _shape(self) -> Self:
        if self.instant is not None:
            if self.period_start is not None or self.period_end is not None:
                raise ValueError("a period is either an instant or a range, never both")
            return self
        if self.period_start is None or self.period_end is None:
            raise ValueError("a range needs both endpoints")
        if self.period_end < self.period_start:
            raise ValueError("period_end precedes period_start")
        return self


def normalise_currency(text: str) -> str:
    """Map an explicit symbol or code to ISO 4217. Ambiguous marks are refused."""
    raw = text.strip()
    if raw.upper() in _CURRENCY_CODES:
        return raw.upper()
    if raw in _CURRENCY_SYMBOLS:
        return _CURRENCY_SYMBOLS[raw]
    if raw in {"$", "¥"}:
        raise NormalisationError(f"{raw!r} does not identify one currency")
    raise NormalisationError(f"unrecognised currency {text!r}")


def _parse_decimal(text: str) -> Decimal:
    raw = text.strip()
    if not raw:
        raise NormalisationError("empty number")

    negative = False
    raw = raw.replace("\u2212", "-")
    for _ in range(3):
        if raw.endswith("-"):
            raw = raw[:-1].strip()
        elif raw.startswith("(") and raw.endswith(")"):
            raw = raw[1:-1].strip()
        elif raw.startswith("-"):
            raw = raw[1:].strip()
        else:
            break
        if negative:
            raise NormalisationError(f"double negative in {text!r}")
        negative = True
    raw = raw.replace(" ", "").replace("\u00a0", "").replace("\u202f", "")

    if "," in raw and "." in raw:
        if raw.rfind(",") > raw.rfind("."):
            raw = raw.replace(".", "").replace(",", ".")
        else:
            raw = raw.replace(",", "")
    elif "," in raw:
        groups = raw.split(",")
        if all(len(group) == 3 for group in groups[1:]) and groups[0].isdigit():
            raw = "".join(groups)
        elif len(groups) == 2 and len(groups[1]) in {1, 2} and groups[0].isdigit():
            raw = f"{groups[0]}.{groups[1]}"
        else:
            raise NormalisationError(f"ambiguous thousands/decimal comma in {text!r}")
    elif raw.count(".") > 1:
        raise NormalisationError(f"ambiguous decimal point in {text!r}")

    if not _NUMBER.match(raw):
        raise NormalisationError(f"not a number: {text!r}")
    try:
        value = Decimal(raw)
    except InvalidOperation as exc:
        raise NormalisationError(f"not a number: {text!r}") from exc
    return -value if negative else value


def normalise_number(
    text: str,
    *,
    unit: Unit,
    currency: str | None = None,
    scale: Scale | None = None,
) -> NormalisedNumber:
    """One cell of source text to a base-unit value plus its presentation scale."""
    raw = text.strip()
    if not raw:
        raise NormalisationError("empty number")

    prefix = _CURRENCY_PREFIX.match(raw)
    if prefix is not None:
        if unit is not Unit.CURRENCY:
            raise NormalisationError(f"currency mark {prefix.group(1)!r} on a non-currency unit")
        found = normalise_currency(prefix.group(1))
        if currency is not None and normalise_currency(currency) != found:
            raise NormalisationError(f"currency {found} contradicts the supplied {currency}")
        currency = found
        raw = raw[prefix.end() :]

    if unit is Unit.PERCENT:
        if raw.rstrip().endswith("%"):
            raw = raw.rstrip()[:-1]
    elif "%" in raw:
        raise NormalisationError("percent sign on a non-percent unit")

    suffix = _SCALE_SUFFIX.search(raw)
    detected: Scale | None = None
    if suffix is not None:
        detected = _SCALE_WORDS[suffix.group(1).lower()]
        raw = raw[: suffix.start()].strip()
    if scale is not None and detected is not None and scale != detected:
        raise NormalisationError(f"explicit scale {scale} contradicts the text suffix")
    if unit is Unit.CURRENCY and currency is None:
        raise NormalisationError("a currency-unit number needs a currency code")
    effective: Scale = scale or detected or 1

    value = _parse_decimal(raw) * effective
    return NormalisedNumber(value=value, scale=effective, unit=unit, currency=currency)


def _parse_date(text: str) -> date:
    raw = text.strip()
    for prefix in ("as at ", "at "):
        if raw.lower().startswith(prefix):
            raw = raw[len(prefix) :].strip()
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    raise NormalisationError(f"unrecognised date {text!r}")


def _add_months(moment: date, months: int) -> date:
    total = moment.year * 12 + (moment.month - 1) + months
    year, month_index = divmod(total, 12)
    month = month_index + 1
    return date(year, month, min(moment.day, calendar.monthrange(year, month)[1]))


def _months_ended(end: date, months: int) -> NormalisedPeriod:
    if not 1 <= months <= 24:
        raise NormalisationError(f"{months} months is not a supported duration")
    start = _add_months(end, -months) + timedelta(days=1)
    return NormalisedPeriod(period_start=start, period_end=end)


def _quarter(year: int, quarter: int) -> NormalisedPeriod:
    start_month = 3 * (quarter - 1) + 1
    end_month = start_month + 2
    return NormalisedPeriod(
        period_start=date(year, start_month, 1),
        period_end=date(year, end_month, calendar.monthrange(year, end_month)[1]),
    )


def normalise_period(text: str, *, period_type: PeriodType) -> NormalisedPeriod:
    """Registry period type decides the shape; a bare date never becomes a duration."""
    raw = text.strip()
    if not raw:
        raise NormalisationError("empty period")

    if period_type.value == "instant":
        try:
            return NormalisedPeriod(instant=_parse_date(raw))
        except NormalisationError as exc:
            raise NormalisationError(f"{text!r} is not an instant date") from exc

    match = re.fullmatch(r"(?:fy|fiscal year|year)?\s*(\d{4})", raw, re.IGNORECASE)
    if match:
        year = int(match.group(1))
        return NormalisedPeriod(period_start=date(year, 1, 1), period_end=date(year, 12, 31))

    match = re.fullmatch(r"h([12])\s*(\d{4})", raw, re.IGNORECASE)
    if match:
        year = int(match.group(2))
        if match.group(1) == "1":
            return NormalisedPeriod(period_start=date(year, 1, 1), period_end=date(year, 6, 30))
        return NormalisedPeriod(period_start=date(year, 7, 1), period_end=date(year, 12, 31))

    match = re.fullmatch(r"q([1-4])\s*(\d{4})", raw, re.IGNORECASE)
    if match:
        return _quarter(int(match.group(2)), int(match.group(1)))

    match = re.fullmatch(r"(?:year|12 months|twelve months)\s+ended\s+(.+)", raw, re.IGNORECASE)
    if match:
        return _months_ended(_parse_date(match.group(1)), 12)

    match = re.fullmatch(r"(\d{1,2})\s+months?\s+ended\s+(.+)", raw, re.IGNORECASE)
    if match:
        return _months_ended(_parse_date(match.group(2)), int(match.group(1)))

    try:
        _parse_date(raw)
    except NormalisationError:
        pass
    else:
        raise NormalisationError(f"{text!r} is a date; a duration needs an explicit range")
    raise NormalisationError(f"unrecognised period {text!r}")

# Normalise rule engine with priority ordering
NORMALISE_RULE_PRIORITY = "high_to_low"
