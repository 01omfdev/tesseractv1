from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError

from cddw.market_pack.sizing import (
    MarketSizing,
    SizingAssumption,
    SizingError,
    SizingGate,
    SizingMethod,
    size_market,
)
from cddw.source_ledger import (
    Basis,
    ExportBlocked,
    ExtractionMethod,
    Fact,
    FactStatus,
    Unit,
)

NOW = datetime(2026, 11, 21, 9, 0, tzinfo=UTC)
PERIOD = (date(2024, 1, 1), date(2024, 12, 31))
LOCATOR = "industry:report|d-2024|USD"
SUPPLIER_FACT = UUID(int=21)


def market_fact(**overrides: object) -> Fact:
    defaults: dict[str, object] = {
        "fact_id": UUID(int=20),
        "client_id": UUID(int=2),
        "engagement_id": UUID(int=3),
        "entity_id": UUID(int=4),
        "metric_id": "market_size",
        "registry_version": 1,
        "period_start": PERIOD[0],
        "period_end": PERIOD[1],
        "value": Decimal("1000000000"),
        "unit": Unit.CURRENCY,
        "scale": 1_000_000,
        "currency": "USD",
        "basis": Basis.ESTIMATE,
        "source_doc_id": UUID(int=5),
        "source_page": None,
        "source_locator": LOCATOR,
        "quote": None,
        "quote_char_start": None,
        "quote_char_end": None,
        "bbox": None,
        "extraction_method": ExtractionMethod.XBRL,
        "extractor_version": "test-0",
        "verified_locator_resolves": True,
        "status": FactStatus.APPROVED,
        "created_at": NOW,
        "created_by": "tester",
    }
    defaults.update(overrides)
    return Fact.model_validate(defaults)


def addressable(ratio: str = "0.4", **overrides: object) -> SizingAssumption:
    data: dict[str, object] = {
        "gate": SizingGate.SAM,
        "ratio": Decimal(ratio),
        "note": "Share of spend in the serviceable segments.",
    }
    data.update(overrides)
    return SizingAssumption.model_validate(data)


def obtainable(ratio: str = "0.25", **overrides: object) -> SizingAssumption:
    data: dict[str, object] = {
        "gate": SizingGate.SOM,
        "ratio": Decimal(ratio),
        "note": "Share reachable by the go-to-market route.",
    }
    data.update(overrides)
    return SizingAssumption.model_validate(data)


def size(**overrides: object) -> MarketSizing:
    arguments: dict[str, object] = {
        "method": SizingMethod.TOP_DOWN,
        "method_note": "TAM from industry estimate; SAM and SOM by stated ratios.",
        "addressable": addressable(),
        "obtainable": obtainable(),
        "created_at": NOW,
        "created_by": "analyst",
    }
    arguments.update(overrides)
    return size_market(market_fact(), **arguments)


def test_top_down_sizes_the_three_layers() -> None:
    record = size()
    assert record.tam == Decimal("1000000000")
    assert record.sam == Decimal("400000000.0")
    assert record.som == Decimal("100000000.00")
    assert record.currency == "USD"
    assert record.method is SizingMethod.TOP_DOWN
    assert record.method_note.startswith("TAM from industry estimate")
    assert record.period_start == PERIOD[0]
    assert record.period_end == PERIOD[1]
    assert record.market_fact_ids == (UUID(int=20),)


def test_bottom_up_records_its_method() -> None:
    record = size(
        method=SizingMethod.BOTTOM_UP,
        method_note="TAM from population x annual value per unit; ratios as stated.",
    )
    assert record.method is SizingMethod.BOTTOM_UP
    assert record.som == Decimal("100000000.00")


def test_assumptions_are_ordered_sam_then_som() -> None:
    record = size(addressable=addressable(), obtainable=obtainable())
    assert tuple(item.gate for item in record.assumptions) == (SizingGate.SAM, SizingGate.SOM)


def test_source_facts_list_every_seed() -> None:
    record = size(
        addressable=addressable(fact_ids=(UUID(int=30), SUPPLIER_FACT)),
        obtainable=obtainable(fact_ids=(UUID(int=31),)),
    )
    expected = tuple(sorted((UUID(int=20), UUID(int=30), UUID(int=31), SUPPLIER_FACT), key=str))
    assert record.source_fact_ids == expected


def test_sizing_id_is_deterministic() -> None:
    assert size().sizing_id == size().sizing_id


def test_sizing_id_changes_with_a_ratio() -> None:
    assert size().sizing_id != size(addressable=addressable("0.41")).sizing_id


def test_sizing_id_changes_with_model_inputs() -> None:
    assert size(created_by="analyst").sizing_id != size(created_by="other").sizing_id


def test_sizing_does_not_mutate_the_fact() -> None:
    fact = market_fact()
    size_market(
        fact,
        method=SizingMethod.TOP_DOWN,
        method_note="TAM from industry estimate; SAM and SOM by stated ratios.",
        addressable=addressable(),
        obtainable=obtainable(),
        created_at=NOW,
        created_by="analyst",
    )
    assert fact == market_fact()


def test_unknown_metric_is_refused() -> None:
    with pytest.raises(SizingError, match="is not a market-size fact"):
        size_market(
            market_fact(metric_id="revenue"),
            method=SizingMethod.TOP_DOWN,
            method_note="TAM from industry estimate; SAM and SOM by stated ratios.",
            addressable=addressable(),
            obtainable=obtainable(),
            created_at=NOW,
            created_by="analyst",
        )


def test_count_unit_is_refused() -> None:
    with pytest.raises(SizingError, match="currency amount"):
        size_market(
            market_fact(unit=Unit.COUNT, currency=None),
            method=SizingMethod.TOP_DOWN,
            method_note="TAM from industry estimate; SAM and SOM by stated ratios.",
            addressable=addressable(),
            obtainable=obtainable(),
            created_at=NOW,
            created_by="analyst",
        )


def test_reported_basis_is_refused() -> None:
    with pytest.raises(SizingError, match="is an estimate"):
        size_market(
            market_fact(basis=Basis.REPORTED),
            method=SizingMethod.TOP_DOWN,
            method_note="TAM from industry estimate; SAM and SOM by stated ratios.",
            addressable=addressable(),
            obtainable=obtainable(),
            created_at=NOW,
            created_by="analyst",
        )


def test_instant_fact_is_refused() -> None:
    with pytest.raises(SizingError, match="duration figure"):
        size_market(
            market_fact(period_start=None, period_end=None, instant=date(2024, 12, 31)),
            method=SizingMethod.TOP_DOWN,
            method_note="TAM from industry estimate; SAM and SOM by stated ratios.",
            addressable=addressable(),
            obtainable=obtainable(),
            created_at=NOW,
            created_by="analyst",
        )


@pytest.mark.parametrize("value", ["0", "-1000"])
def test_non_positive_market_is_refused(value: str) -> None:
    with pytest.raises(SizingError, match="must be positive"):
        size_market(
            market_fact(value=Decimal(value)),
            method=SizingMethod.TOP_DOWN,
            method_note="TAM from industry estimate; SAM and SOM by stated ratios.",
            addressable=addressable(),
            obtainable=obtainable(),
            created_at=NOW,
            created_by="analyst",
        )


def test_addressable_assumption_must_gate_sam() -> None:
    with pytest.raises(SizingError, match="must gate SAM"):
        size(addressable=obtainable())


def test_obtainable_assumption_must_gate_som() -> None:
    with pytest.raises(SizingError, match="must gate SOM"):
        size(obtainable=addressable())


def test_a_proposed_market_fact_is_not_exportable() -> None:
    with pytest.raises(ExportBlocked, match="not published"):
        size_market(
            market_fact(status=FactStatus.PROPOSED, verified_locator_resolves=None),
            method=SizingMethod.TOP_DOWN,
            method_note="TAM from industry estimate; SAM and SOM by stated ratios.",
            addressable=addressable(),
            obtainable=obtainable(),
            created_at=NOW,
            created_by="analyst",
        )


def _valid_payload() -> dict[str, object]:
    return size().model_dump()


def test_model_refuses_a_forged_sam() -> None:
    payload = _valid_payload()
    payload["sam"] = Decimal("1")
    with pytest.raises(ValidationError, match="sam does not equal"):
        MarketSizing.model_validate(payload)


def test_model_refuses_a_forged_som() -> None:
    payload = _valid_payload()
    payload["som"] = Decimal("1")
    with pytest.raises(ValidationError, match="som does not equal"):
        MarketSizing.model_validate(payload)


def test_model_refuses_repeated_gates() -> None:
    payload = _valid_payload()
    payload["assumptions"] = (addressable(), addressable())
    with pytest.raises(ValidationError, match="exactly one SAM and one SOM"):
        MarketSizing.model_validate(payload)


def test_model_refuses_duplicate_market_fact_ids() -> None:
    payload = _valid_payload()
    payload["market_fact_ids"] = (UUID(int=20), UUID(int=20))
    with pytest.raises(ValidationError, match="market_fact_ids must not repeat"):
        MarketSizing.model_validate(payload)


def test_model_refuses_a_naive_created_at() -> None:
    payload = _valid_payload()
    payload["created_at"] = datetime(2026, 11, 21, 9, 0)
    with pytest.raises(ValidationError, match="timezone-aware"):
        MarketSizing.model_validate(payload)


def test_model_refuses_a_multiline_method_note() -> None:
    payload = _valid_payload()
    payload["method_note"] = "TAM from industry estimate\nSAM and SOM by stated ratios."
    with pytest.raises(ValidationError, match="single line"):
        MarketSizing.model_validate(payload)


def test_model_refuses_a_reversed_period() -> None:
    payload = _valid_payload()
    payload["period_start"] = date(2025, 1, 1)
    with pytest.raises(ValidationError, match="period_end precedes"):
        MarketSizing.model_validate(payload)


@pytest.mark.parametrize("ratio", ["0", "-0.1", "1.5"])
def test_assumption_ratio_must_be_in_zero_to_one(ratio: str) -> None:
    with pytest.raises(ValidationError):
        addressable(ratio)


def test_assumption_needs_a_substantive_note() -> None:
    with pytest.raises(ValidationError):
        addressable(note="short")


def test_assumption_note_must_be_one_line() -> None:
    with pytest.raises(ValidationError, match="single line"):
        addressable(note="Share of spend\nin the serviceable segments.")


def test_assumption_fact_ids_must_not_repeat() -> None:
    with pytest.raises(ValidationError, match="fact_ids must not repeat"):
        addressable(fact_ids=(uuid4(),) * 2)


def test_assumption_is_frozen() -> None:
    item = addressable()
    with pytest.raises(ValidationError):
        item.ratio = Decimal("0.9")
