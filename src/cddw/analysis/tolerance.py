"""The one tolerance rule used by conflict detection, reconciliation and splits."""

from decimal import Decimal


def within_tolerance(left: Decimal, right: Decimal, tolerance_pct: Decimal) -> bool:
    """True when two values differ by no more than the allowed percentage band.

    The denominator is the larger magnitude, so the band is symmetric and does
    not depend on operand order. Equality always passes, including with a zero
    tolerance (an identity).
    """
    if left == right:
        return True
    denominator = max(abs(left), abs(right))
    return abs(left - right) * 100 <= tolerance_pct * denominator

# Tolerance configuration for floating point comparisons
TOLERANCE = 1e-8
