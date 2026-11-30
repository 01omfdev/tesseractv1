from __future__ import annotations

from decimal import Decimal

import pytest
from pydantic import ValidationError

from cddw.source_ledger import TableCheck, TableReconciliation, reconcile_table


def check(rows: list[str], total: str, tolerance: str = "0") -> TableCheck:
    return reconcile_table(
        TableReconciliation(
            rows=tuple(Decimal(row) for row in rows),
            stated_total=Decimal(total),
            tolerance=Decimal(tolerance),
        )
    )


def test_rows_summing_to_the_total_reconcile() -> None:
    result = check(["1000", "234"], "1234")
    assert result.reconciled
    assert result.computed_total == Decimal("1234")
    assert result.difference == Decimal("0")


def test_shortfall_within_tolerance_reconciles() -> None:
    result = check(["1000.0", "233.5"], "1234", tolerance="0.5")
    assert result.difference == Decimal("-0.5")
    assert result.reconciled


def test_overshoot_beyond_tolerance_does_not_reconcile() -> None:
    result = check(["1000", "235"], "1234", tolerance="0.5")
    assert result.difference == Decimal("1")
    assert not result.reconciled
    assert "1235" in result.detail()
    assert "1234" in result.detail()
    assert "difference 1" in result.detail()


def test_zero_tolerance_requires_an_exact_sum() -> None:
    assert not check(["1000", "233"], "1234").reconciled


def test_decimal_arithmetic_has_no_float_drift() -> None:
    assert check(["0.1", "0.2"], "0.3").reconciled


def test_negative_rows_are_allowed() -> None:
    result = check(["1500", "-266"], "1234")
    assert result.reconciled


def test_empty_rows_are_refused() -> None:
    with pytest.raises(ValidationError):
        TableReconciliation(rows=(), stated_total=Decimal("1"), tolerance=Decimal("0"))


def test_negative_tolerance_is_refused() -> None:
    with pytest.raises(ValidationError):
        TableReconciliation(
            rows=(Decimal("1"),), stated_total=Decimal("1"), tolerance=Decimal("-0.1")
        )


def test_non_finite_total_is_refused() -> None:
    with pytest.raises(ValidationError):
        TableReconciliation(
            rows=(Decimal("1"),), stated_total=Decimal("NaN"), tolerance=Decimal("0")
        )
