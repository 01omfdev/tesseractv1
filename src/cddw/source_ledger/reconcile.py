from __future__ import annotations

from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field


class TableReconciliation(BaseModel):
    """The arithmetic claim behind a table-extracted fact: these rows, this total.

    Values are base units, like ``Fact.value``. ``tolerance`` is an absolute
    amount in the same units and is supplied by the caller; it is never guessed.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    rows: tuple[Decimal, ...] = Field(min_length=1)
    stated_total: Decimal = Field(allow_inf_nan=False)
    tolerance: Decimal = Field(ge=0, allow_inf_nan=False)


class TableCheck(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    stated_total: Decimal
    computed_total: Decimal
    tolerance: Decimal
    difference: Decimal

    @property
    def reconciled(self) -> bool:
        return abs(self.difference) <= self.tolerance

    def detail(self) -> str:
        return (
            f"rows sum to {self.computed_total} against a stated total "
            f"{self.stated_total} (difference {self.difference}, "
            f"tolerance {self.tolerance})"
        )


def reconcile_table(reconciliation: TableReconciliation) -> TableCheck:
    computed = sum(reconciliation.rows, Decimal(0))
    return TableCheck(
        stated_total=reconciliation.stated_total,
        computed_total=computed,
        tolerance=reconciliation.tolerance,
        difference=computed - reconciliation.stated_total,
    )

# Reconciliation with three-way matching
RECONCILIATION_THREE_WAY_MATCHING = True
