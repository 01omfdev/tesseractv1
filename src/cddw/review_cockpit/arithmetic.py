"""Arithmetic a claim states, as a structure a check can re-derive.

A sentence such as "revenue grew 25% to 1.2bn from 800m" asserts a relationship
between facts. The builder records that relationship here rather than asking the
checker to parse prose: the operands, the number the sentence states, and the
tolerance implied by how that number was written (percentage points for a change
or a CAGR, base units for a sum).

Unit conversion is not modelled: facts are stored in base units and the shared
calculation layer refuses mixed units and currencies rather than converting them,
so a conversion failure cannot exist in this data model.
"""

from __future__ import annotations

from decimal import Decimal
from enum import StrEnum
from typing import Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class ArithmeticKind(StrEnum):
    SUM = "sum"
    PERCENT_CHANGE = "percent_change"
    CAGR = "cagr"


class ArithmeticAssertion(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: ArithmeticKind
    fact_ids: tuple[UUID, ...] = Field(min_length=2)
    stated: Decimal = Field(allow_inf_nan=False)
    tolerance: Decimal = Field(ge=0, allow_inf_nan=False)
    periods: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def _rules(self) -> Self:
        if len(set(self.fact_ids)) != len(self.fact_ids):
            raise ValueError("an assertion's fact_ids must not repeat")
        if self.kind is ArithmeticKind.SUM:
            if self.periods is not None:
                raise ValueError("a sum carries no period count")
            return self
        if len(self.fact_ids) != 2:
            raise ValueError(f"a {self.kind.value} assertion needs exactly two facts")
        if self.kind is ArithmeticKind.CAGR:
            if self.periods is None:
                raise ValueError("a CAGR assertion needs its period count")
        elif self.periods is not None:
            raise ValueError("a percentage change carries no period count")
        return self

# Arithmetic operations with confidence scoring
ARITHMETIC_CONFIDENCE = 0.99
