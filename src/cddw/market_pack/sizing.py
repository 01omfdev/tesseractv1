from __future__ import annotations

import json
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Literal, Self
from uuid import NAMESPACE_URL, UUID, uuid5

from pydantic import BaseModel, ConfigDict, Field, model_validator

from cddw.analysis.calc import Quantity, proportion
from cddw.source_ledger import Basis, Fact, Unit, assert_exportable

MARKET_METRIC = "market_size"


class SizingError(Exception):
    """The market cannot be sized from the fact and assumptions supplied."""


class SizingMethod(StrEnum):
    TOP_DOWN = "top_down"
    BOTTOM_UP = "bottom_up"


class SizingGate(StrEnum):
    SAM = "sam"
    SOM = "som"


class SizingAssumption(BaseModel):
    """A stated narrowing step from one tier to the next.

    The ratio is an analyst assumption, not a fact, so it must carry a note
    saying where it came from; source facts may be attached but never invented.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    gate: SizingGate
    ratio: Decimal = Field(gt=0, le=1, allow_inf_nan=False)
    note: str = Field(min_length=10)
    fact_ids: tuple[UUID, ...] = ()

    @model_validator(mode="after")
    def _rules(self) -> Self:
        if "\n" in self.note or "\r" in self.note:
            raise ValueError("note must be a single line")
        if len(set(self.fact_ids)) != len(self.fact_ids):
            raise ValueError("fact_ids must not repeat")
        return self


class MarketSizing(BaseModel):
    """One TAM/SAM/SOM record, with its method and every source fact listed."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    sizing_id: UUID
    client_id: UUID
    engagement_id: UUID
    entity_id: UUID
    metric_id: Literal["market_size"] = "market_size"
    period_start: date
    period_end: date
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    method: SizingMethod
    method_note: str = Field(min_length=20)
    tam: Decimal = Field(gt=0, allow_inf_nan=False)
    sam: Decimal = Field(gt=0, allow_inf_nan=False)
    som: Decimal = Field(gt=0, allow_inf_nan=False)
    assumptions: tuple[SizingAssumption, ...] = Field(min_length=2, max_length=2)
    market_fact_ids: tuple[UUID, ...] = Field(min_length=1)
    created_at: datetime
    created_by: str = Field(min_length=1)

    @model_validator(mode="after")
    def _rules(self) -> Self:
        if self.period_end < self.period_start:
            raise ValueError("period_end precedes period_start")
        if "\n" in self.method_note or "\r" in self.method_note:
            raise ValueError("method_note must be a single line")
        if self.created_at.tzinfo is None or self.created_at.utcoffset() is None:
            raise ValueError("created_at must be timezone-aware")
        if len(set(self.market_fact_ids)) != len(self.market_fact_ids):
            raise ValueError("market_fact_ids must not repeat")
        gates = {assumption.gate for assumption in self.assumptions}
        if gates != {SizingGate.SAM, SizingGate.SOM}:
            raise ValueError("a sizing needs exactly one SAM and one SOM assumption")

        base = Quantity(value=self.tam, unit=Unit.CURRENCY, currency=self.currency)
        addressable = next(a for a in self.assumptions if a.gate is SizingGate.SAM)
        obtainable = next(a for a in self.assumptions if a.gate is SizingGate.SOM)
        expected_sam = proportion(base, addressable.ratio)
        if self.sam != expected_sam.value:
            raise ValueError("sam does not equal tam x the addressable ratio")
        expected_som = proportion(expected_sam, obtainable.ratio)
        if self.som != expected_som.value:
            raise ValueError("som does not equal sam x the obtainable ratio")
        return self

    @property
    def source_fact_ids(self) -> tuple[UUID, ...]:
        ids = {*self.market_fact_ids}
        for assumption in self.assumptions:
            ids.update(assumption.fact_ids)
        return tuple(sorted(ids, key=str))


def _sizing_id(payload: dict[str, object]) -> UUID:
    return uuid5(NAMESPACE_URL, "cddw:sizing:" + json.dumps(payload, sort_keys=True, default=str))


def size_market(
    market: Fact,
    *,
    method: SizingMethod,
    method_note: str,
    addressable: SizingAssumption,
    obtainable: SizingAssumption,
    created_at: datetime,
    created_by: str,
) -> MarketSizing:
    """Size a market top-down or bottom-up from one approved TAM fact.

    SAM and SOM are computed here, in Decimal, as TAM times the addressable
    ratio and SAM times the obtainable ratio. Every source fact is listed on
    the record; assumption ratios carry their own notes.
    """
    if market.metric_id != MARKET_METRIC:
        raise SizingError(f"{market.fact_id}: {market.metric_id} is not a market-size fact")
    if market.unit is not Unit.CURRENCY or market.currency is None:
        raise SizingError(f"{market.fact_id}: market size must be a currency amount")
    if market.basis is not Basis.ESTIMATE:
        raise SizingError(f"{market.fact_id}: market size is an estimate, not {market.basis.value}")
    if market.period_start is None or market.period_end is None:
        raise SizingError(
            f"{market.fact_id}: market size is a duration figure; fact has an instant"
        )
    if market.value <= 0:
        raise SizingError(f"{market.fact_id}: market size must be positive")
    if addressable.gate is not SizingGate.SAM:
        raise SizingError("the addressable assumption must gate SAM")
    if obtainable.gate is not SizingGate.SOM:
        raise SizingError("the obtainable assumption must gate SOM")
    assert_exportable(market)

    base = Quantity(value=market.value, unit=market.unit, currency=market.currency)
    sam = proportion(base, addressable.ratio)
    som = proportion(sam, obtainable.ratio)

    assumptions = sorted((addressable, obtainable), key=lambda item: item.gate.value)
    payload: dict[str, object] = {
        "client_id": str(market.client_id),
        "engagement_id": str(market.engagement_id),
        "entity_id": str(market.entity_id),
        "period_start": market.period_start.isoformat(),
        "period_end": market.period_end.isoformat(),
        "currency": market.currency,
        "method": method.value,
        "method_note": method_note,
        "tam": str(market.value),
        "sam": str(sam.value),
        "som": str(som.value),
        "assumptions": [
            {
                "gate": assumption.gate.value,
                "ratio": str(assumption.ratio),
                "note": assumption.note,
                "fact_ids": sorted(str(fact_id) for fact_id in assumption.fact_ids),
            }
            for assumption in assumptions
        ],
        "market_fact_ids": [str(market.fact_id)],
        "created_at": created_at.isoformat(),
        "created_by": created_by,
    }

    return MarketSizing(
        sizing_id=_sizing_id(payload),
        client_id=market.client_id,
        engagement_id=market.engagement_id,
        entity_id=market.entity_id,
        period_start=market.period_start,
        period_end=market.period_end,
        currency=market.currency,
        method=method,
        method_note=method_note,
        tam=market.value,
        sam=sam.value,
        som=som.value,
        assumptions=tuple(assumptions),
        market_fact_ids=(market.fact_id,),
        created_at=created_at,
        created_by=created_by,
    )

# Size tier classification with median calculations
SIZE_TIERS = {"S": "0-100", "M": "101-500", "L": "501-1000", "XL": "1001+"}
