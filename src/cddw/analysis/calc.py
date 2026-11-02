from __future__ import annotations

from collections.abc import Sequence
from decimal import ROUND_HALF_UP, Context, Decimal
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from cddw.source_ledger.enums import Unit

# 34 significant digits, as decimal128. Results are never rounded to a
# presentation precision here; comparison uses the metric's tolerance.
CONTEXT = Context(prec=34, rounding=ROUND_HALF_UP)


class CalculationError(Exception):
    """An arithmetic operation the contract does not allow."""


class UnitMismatch(CalculationError):
    """The operands measure different things."""


class CurrencyMismatch(CalculationError):
    """The operands are in different currencies; no conversion is implied."""


class InvalidDivision(CalculationError):
    """A denominator or starting value that makes the result undefined."""


class Quantity(BaseModel):
    """A number with its unit, as stored in the ledger.

    Percent is in percentage points (12.5 means 12.5%); ratio is 0-1.
    Currency values are in base units and require an ISO 4217 code.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    value: Decimal = Field(allow_inf_nan=False)
    unit: Unit
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")

    @model_validator(mode="after")
    def _currency(self) -> Self:
        if self.unit is Unit.CURRENCY and self.currency is None:
            raise ValueError("a currency quantity needs an ISO 4217 code")
        if self.unit is not Unit.CURRENCY and self.currency is not None:
            raise ValueError("only a currency quantity carries a currency code")
        return self


def _add(a: Quantity, b: Quantity) -> Quantity:
    if a.unit is not b.unit:
        raise UnitMismatch(f"cannot combine {a.unit} and {b.unit}")
    if a.currency != b.currency:
        raise CurrencyMismatch(f"cannot combine {a.currency} and {b.currency}")
    return Quantity(value=CONTEXT.add(a.value, b.value), unit=a.unit, currency=a.currency)


def sum_quantities(values: Sequence[Quantity]) -> Quantity:
    """Add quantities of one unit and currency, in input order."""
    if not values:
        raise CalculationError("a sum needs at least one value")
    total = values[0]
    for value in values[1:]:
        total = _add(total, value)
    return total


def difference(minuend: Quantity, subtrahend: Quantity) -> Quantity:
    if minuend.unit is not subtrahend.unit:
        raise UnitMismatch(f"cannot subtract {subtrahend.unit} from {minuend.unit}")
    if minuend.currency != subtrahend.currency:
        raise CurrencyMismatch(f"cannot subtract {subtrahend.currency} from {minuend.currency}")
    return Quantity(
        value=CONTEXT.subtract(minuend.value, subtrahend.value),
        unit=minuend.unit,
        currency=minuend.currency,
    )


def _compatibles(numerator: Quantity, denominator: Quantity) -> None:
    if numerator.unit is not denominator.unit:
        raise UnitMismatch(f"cannot divide {numerator.unit} by {denominator.unit}")
    if numerator.currency != denominator.currency:
        raise CurrencyMismatch(f"cannot divide {numerator.currency} by {denominator.currency}")


def proportion(base: Quantity, ratio: Decimal) -> Quantity:
    """``base`` scaled by a 0-1 ratio; unit and currency are preserved."""
    if not ratio.is_finite():
        raise CalculationError("a proportion needs a finite ratio")
    if ratio < 0 or ratio > 1:
        raise CalculationError("a proportion needs a ratio between 0 and 1")
    return Quantity(
        value=CONTEXT.multiply(base.value, ratio), unit=base.unit, currency=base.currency
    )


def share(numerator: Quantity, denominator: Quantity) -> Quantity:
    """The numerator as a percentage of the denominator, in percentage points."""
    _compatibles(numerator, denominator)
    if denominator.value == 0:
        raise InvalidDivision("a share needs a non-zero denominator")
    if denominator.value < 0:
        raise InvalidDivision("a share needs a positive denominator")
    points = CONTEXT.multiply(CONTEXT.divide(numerator.value, denominator.value), 100)
    return Quantity(value=points, unit=Unit.PERCENT)


def percent_points(ratio: Quantity) -> Quantity:
    """A 0-1 ratio expressed in percentage points (0.125 becomes 12.5)."""
    if ratio.unit is not Unit.RATIO:
        raise UnitMismatch("only a ratio converts to percentage points")
    return Quantity(value=CONTEXT.multiply(ratio.value, 100), unit=Unit.PERCENT)


def percent_change(start: Quantity, end: Quantity) -> Quantity:
    """The change from ``start`` to ``end`` in percentage points."""
    _compatibles(start, end)
    if start.value == 0:
        raise InvalidDivision("a percentage change needs a non-zero starting value")
    delta = CONTEXT.subtract(end.value, start.value)
    points = CONTEXT.multiply(CONTEXT.divide(delta, start.value), 100)
    return Quantity(value=points, unit=Unit.PERCENT)


def cagr(start: Quantity, end: Quantity, periods: Decimal) -> Quantity:
    """Compound annual growth rate with Excel ``=RRI(nper, pv, fv)`` semantics.

    Returns a 0-1 ratio (0.10 is 10%), not percentage points.
    """
    _compatibles(start, end)
    if periods <= 0:
        raise InvalidDivision("CAGR needs a positive number of periods")
    if start.value <= 0:
        raise InvalidDivision("CAGR needs a positive starting value")
    if end.value < 0:
        raise InvalidDivision("CAGR is undefined for a negative ending value")
    if end.value == 0:
        return Quantity(value=Decimal("-1"), unit=Unit.RATIO)
    growth = CONTEXT.divide(end.value, start.value)
    per_period = CONTEXT.divide(CONTEXT.ln(growth), periods)
    ratio = CONTEXT.subtract(CONTEXT.exp(per_period), 1)
    return Quantity(value=ratio, unit=Unit.RATIO)

"""Calculate numeric result with optional parameters."""
def calculate_total(numbers: list[float]) -> float:
    """Calculate sum of numbers with tolerance check."""
    if not numbers:
        return 0.0
    total = sum(numbers)
    if abs(total) < 1e-8:
        return 0.0
    return total