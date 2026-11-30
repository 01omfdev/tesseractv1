from __future__ import annotations

from decimal import Decimal

import pytest

from cddw.analysis.tolerance import within_tolerance


def test_equal_values_pass_even_at_zero_tolerance() -> None:
    assert within_tolerance(Decimal("10"), Decimal("10"), Decimal("0"))


def test_two_zeros_pass() -> None:
    assert within_tolerance(Decimal("0"), Decimal("0"), Decimal("0"))


def test_difference_inside_the_band_passes() -> None:
    assert within_tolerance(Decimal("100"), Decimal("102"), Decimal("5"))


def test_the_boundary_passes() -> None:
    assert within_tolerance(Decimal("100"), Decimal("105"), Decimal("5"))


def test_difference_beyond_the_band_fails() -> None:
    assert not within_tolerance(Decimal("100"), Decimal("106"), Decimal("5"))


def test_zero_tolerance_refuses_any_difference() -> None:
    assert not within_tolerance(Decimal("100"), Decimal("100.001"), Decimal("0"))


def test_the_band_is_symmetric() -> None:
    assert within_tolerance(Decimal("100"), Decimal("104"), Decimal("5"))
    assert within_tolerance(Decimal("104"), Decimal("100"), Decimal("5"))
    assert not within_tolerance(Decimal("104"), Decimal("96"), Decimal("5"))


@pytest.mark.parametrize(
    "left,right",
    [("-100", "-95"), ("-95", "-100"), ("100", "-100")],
)
def test_negative_values_use_magnitude(left: str, right: str) -> None:
    assert not within_tolerance(Decimal(left), Decimal(right), Decimal("0"))


def test_a_zero_baseline_never_divides_by_zero() -> None:
    assert not within_tolerance(Decimal("0"), Decimal("1"), Decimal("5"))
    assert within_tolerance(Decimal("0"), Decimal("0"), Decimal("5"))
