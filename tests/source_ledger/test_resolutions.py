from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError

from cddw.source_ledger import (
    Basis,
    BBox,
    ConflictCase,
    ConflictKind,
    ConflictResolution,
    ConflictUnresolved,
    Fact,
    FactStatus,
    MemoryFactStore,
    ResolutionError,
    ResolutionKind,
    Unit,
    assert_conflicts_resolved,
    resolve_conflict,
    series_key,
    unresolved_cases,
)

NOW = datetime(2026, 11, 21, 10, 0, tzinfo=UTC)
QUOTE = "1,234 million"
REASON = "The PDF row is a different line from the tagged value"


def make_fact(**overrides: object) -> Fact:
    data: dict[str, object] = {
        "fact_id": uuid4(),
        "client_id": UUID(int=2),
        "engagement_id": UUID(int=3),
        "entity_id": UUID(int=4),
        "metric_id": "revenue",
        "registry_version": 1,
        "period_start": date(2024, 1, 1),
        "period_end": date(2024, 12, 31),
        "value": Decimal("1234"),
        "unit": Unit.CURRENCY,
        "scale": 1_000_000,
        "currency": "USD",
        "basis": Basis.REPORTED,
        "source_doc_id": UUID(int=5),
        "source_page": 1,
        "quote": QUOTE,
        "quote_char_start": 10,
        "quote_char_end": 10 + len(QUOTE),
        "bbox": BBox(x0=0, y0=0, x1=1, y1=1),
        "extraction_method": "text",
        "extractor_version": "test-0",
        "verified_quote_on_page": True,
        "verified_bbox_contains": True,
        "status": FactStatus.VERIFIED,
        "created_at": NOW,
        "created_by": "tester",
    }
    data.update(overrides)
    return Fact.model_validate(data)


def make_case(*facts: Fact, kind: ConflictKind = ConflictKind.VALUE) -> ConflictCase:
    return ConflictCase(
        case_id=uuid4(),
        key=series_key(facts[0]),
        kind=kind,
        fact_ids=tuple(fact.fact_id for fact in facts),
        tolerance_pct=Decimal("0"),
        detail="values disagree",
    )


def store_with(*facts: Fact) -> MemoryFactStore:
    store = MemoryFactStore()
    for fact in facts:
        store.append(fact)
    return store


def decide(
    case: ConflictCase, store: MemoryFactStore, kind: ResolutionKind, **kwargs: object
) -> ConflictResolution:
    return resolve_conflict(
        case,
        store=store,
        kind=kind,
        decided_by=kwargs.pop("decided_by", "reviewer"),
        decided_at=kwargs.pop("decided_at", NOW),
        reason=kwargs.pop("reason", REASON),
        **kwargs,
    )


# --- extraction error ------------------------------------------------------


def test_extraction_error_rejects_the_named_fact() -> None:
    first, second = make_fact(), make_fact(value=Decimal("1500"))
    store = store_with(first, second)
    case = make_case(first, second)

    resolution = decide(case, store, ResolutionKind.EXTRACTION_ERROR, fact_ids=[second.fact_id])

    assert store.get(second.fact_id).status is FactStatus.REJECTED
    assert store.get(first.fact_id).status is FactStatus.VERIFIED
    assert resolution.kind is ResolutionKind.EXTRACTION_ERROR
    assert resolution.fact_ids == (second.fact_id,)
    assert resolution.basis is None
    assert resolution.successor_fact_id is None


def test_extraction_error_refuses_an_approved_fact() -> None:
    approved = make_fact(status=FactStatus.APPROVED)
    other = make_fact(value=Decimal("1500"))
    store = store_with(approved, other)
    case = make_case(approved, other)

    with pytest.raises(ResolutionError, match="not rejected"):
        decide(case, store, ResolutionKind.EXTRACTION_ERROR, fact_ids=[approved.fact_id])
    assert store.get(approved.fact_id).status is FactStatus.APPROVED


def test_extraction_error_refuses_a_proposed_fact() -> None:
    proposed = make_fact(
        status=FactStatus.PROPOSED,
        verified_quote_on_page=None,
        verified_bbox_contains=None,
    )
    other = make_fact(value=Decimal("1500"))
    store = store_with(proposed, other)
    case = make_case(proposed, other)

    with pytest.raises(ResolutionError, match="proposed"):
        decide(case, store, ResolutionKind.EXTRACTION_ERROR, fact_ids=[proposed.fact_id])


def test_resolution_cannot_name_a_fact_outside_the_case() -> None:
    first, second = make_fact(), make_fact(value=Decimal("1500"))
    stranger = make_fact(value=Decimal("1700"))
    store = store_with(first, second, stranger)
    case = make_case(first, second)

    with pytest.raises(ResolutionError, match="not a fact in case"):
        decide(case, store, ResolutionKind.EXTRACTION_ERROR, fact_ids=[stranger.fact_id])


def test_repeating_the_same_decision_is_idempotent() -> None:
    first, second = make_fact(), make_fact(value=Decimal("1500"))
    store = store_with(first, second)
    case = make_case(first, second)
    args = {"fact_ids": [second.fact_id]}

    once = decide(case, store, ResolutionKind.EXTRACTION_ERROR, **args)
    twice = decide(case, store, ResolutionKind.EXTRACTION_ERROR, **args)

    assert once == twice
    assert store.get(second.fact_id).status is FactStatus.REJECTED


# --- basis split -----------------------------------------------------------


def test_basis_resolution_records_the_split() -> None:
    first, second = make_fact(), make_fact(value=Decimal("1500"))
    store = store_with(first, second)
    case = make_case(first, second)

    resolution = decide(
        case, store, ResolutionKind.BASIS, fact_ids=[second.fact_id], basis=Basis.ADJUSTED
    )

    assert resolution.basis is Basis.ADJUSTED
    assert store.get(second.fact_id).basis is Basis.REPORTED
    assert store.get(second.fact_id).status is FactStatus.VERIFIED


def test_basis_must_differ_from_the_fact() -> None:
    first, second = make_fact(), make_fact(value=Decimal("1500"))
    store = store_with(first, second)
    case = make_case(first, second)

    with pytest.raises(ResolutionError, match="already carries basis"):
        decide(case, store, ResolutionKind.BASIS, fact_ids=[second.fact_id], basis=Basis.REPORTED)


def test_basis_resolution_needs_a_basis() -> None:
    first, second = make_fact(), make_fact(value=Decimal("1500"))
    store = store_with(first, second)
    case = make_case(first, second)

    with pytest.raises(ResolutionError, match="corrected basis"):
        decide(case, store, ResolutionKind.BASIS, fact_ids=[second.fact_id])


# --- restatement -----------------------------------------------------------


def _superseded() -> tuple[MemoryFactStore, Fact, Fact]:
    prior = make_fact()
    successor = make_fact(value=Decimal("1300"), supersedes_fact_id=prior.fact_id)
    store = store_with(prior, successor)
    store.mark_approved(prior.fact_id)
    store.supersede(prior.fact_id, successor.fact_id)
    current = store.get(prior.fact_id)
    assert current is not None and current.status is FactStatus.SUPERSEDED
    return store, current, successor


def test_restatement_is_recorded_after_the_supersession() -> None:
    store, prior, successor = _superseded()
    other = make_fact(value=Decimal("1500"))
    store.append(other)
    case = make_case(prior, other)

    resolution = decide(
        case,
        store,
        ResolutionKind.RESTATEMENT,
        fact_ids=[prior.fact_id],
        successor_fact_id=successor.fact_id,
    )

    assert resolution.successor_fact_id == successor.fact_id
    assert resolution.fact_ids == (prior.fact_id,)


def test_restatement_needs_a_stored_successor() -> None:
    store, prior, _ = _superseded()
    other = make_fact(value=Decimal("1500"))
    store.append(other)
    case = make_case(prior, other)

    with pytest.raises(ResolutionError, match="successor is not stored"):
        decide(
            case,
            store,
            ResolutionKind.RESTATEMENT,
            fact_ids=[prior.fact_id],
            successor_fact_id=uuid4(),
        )


def test_restatement_needs_the_successor_to_link_the_prior() -> None:
    store, prior, _ = _superseded()
    unlinked = make_fact(value=Decimal("1400"))
    store.append(unlinked)
    other = make_fact(value=Decimal("1500"))
    store.append(other)
    case = make_case(prior, other)

    with pytest.raises(ResolutionError, match="does not supersede"):
        decide(
            case,
            store,
            ResolutionKind.RESTATEMENT,
            fact_ids=[prior.fact_id],
            successor_fact_id=unlinked.fact_id,
        )


def test_restatement_needs_the_prior_already_superseded() -> None:
    prior = make_fact()
    successor = make_fact(value=Decimal("1300"), supersedes_fact_id=prior.fact_id)
    other = make_fact(value=Decimal("1500"))
    store = store_with(prior, successor, other)
    case = make_case(prior, other)

    with pytest.raises(ResolutionError, match="not superseded"):
        decide(
            case,
            store,
            ResolutionKind.RESTATEMENT,
            fact_ids=[prior.fact_id],
            successor_fact_id=successor.fact_id,
        )


def test_restatement_successor_must_sit_outside_the_case() -> None:
    store, prior, _ = _superseded()
    other = make_fact(value=Decimal("1500"))
    store.append(other)
    case = make_case(prior, other)

    with pytest.raises(ResolutionError, match="outside the case"):
        decide(
            case,
            store,
            ResolutionKind.RESTATEMENT,
            fact_ids=[prior.fact_id],
            successor_fact_id=other.fact_id,
        )


# --- definition fix --------------------------------------------------------


def test_definition_fix_needs_a_later_registry_version() -> None:
    first, second = make_fact(), make_fact(value=Decimal("1500"))
    store = store_with(first, second)
    case = make_case(first, second)

    resolution = decide(
        case, store, ResolutionKind.DEFINITION, fact_ids=[first.fact_id], metric_version=2
    )
    assert resolution.metric_version == 2

    with pytest.raises(ResolutionError, match="later version"):
        decide(case, store, ResolutionKind.DEFINITION, fact_ids=[first.fact_id], metric_version=1)


# --- the decision record ---------------------------------------------------


def test_an_invalid_decision_leaves_the_store_untouched() -> None:
    first, second = make_fact(), make_fact(value=Decimal("1500"))
    store = store_with(first, second)
    case = make_case(first, second)

    with pytest.raises(ValidationError):
        decide(
            case,
            store,
            ResolutionKind.EXTRACTION_ERROR,
            fact_ids=[second.fact_id],
            reason="short",
        )
    assert store.get(second.fact_id).status is FactStatus.VERIFIED


@pytest.mark.parametrize(
    "overrides",
    [
        {"reason": "line one\nline two"},
        {"decided_at": datetime(2026, 11, 21, 10, 0)},
        {"decided_by": ""},
    ],
)
def test_decision_fields_are_checked(overrides: dict[str, object]) -> None:
    first, second = make_fact(), make_fact(value=Decimal("1500"))
    store = store_with(first, second)
    case = make_case(first, second)

    with pytest.raises(ValidationError):
        decide(
            case,
            store,
            ResolutionKind.BASIS,
            fact_ids=[second.fact_id],
            basis=Basis.ADJUSTED,
            **overrides,
        )


def test_decision_id_is_deterministic() -> None:
    first, second = make_fact(), make_fact(value=Decimal("1500"))
    store = store_with(first, second)
    case = make_case(first, second)

    once = decide(
        case, store, ResolutionKind.BASIS, fact_ids=[second.fact_id], basis=Basis.ADJUSTED
    )
    twice = decide(
        case, store, ResolutionKind.BASIS, fact_ids=[second.fact_id], basis=Basis.ADJUSTED
    )
    other = decide(
        case,
        store,
        ResolutionKind.BASIS,
        fact_ids=[second.fact_id],
        basis=Basis.ADJUSTED,
        reason="The adjusted column is the right series",
    )

    assert once.resolution_id == twice.resolution_id
    assert once == twice
    assert other.resolution_id != once.resolution_id


# --- export gate -----------------------------------------------------------


def test_open_cases_block_export() -> None:
    first, second = make_fact(), make_fact(value=Decimal("1500"))
    third, fourth = make_fact(), make_fact(value=Decimal("1700"))
    store = store_with(first, second, third, fourth)
    resolved_case = make_case(first, second)
    open_case = make_case(third, fourth)

    decision = decide(
        resolved_case,
        store,
        ResolutionKind.BASIS,
        fact_ids=[second.fact_id],
        basis=Basis.ADJUSTED,
    )

    assert unresolved_cases([resolved_case, open_case], [decision]) == (open_case,)
    with pytest.raises(ConflictUnresolved) as caught:
        assert_conflicts_resolved([resolved_case, open_case], [decision])
    assert caught.value.case_ids == (open_case.case_id,)


def test_export_passes_when_every_case_is_decided() -> None:
    first, second = make_fact(), make_fact(value=Decimal("1500"))
    store = store_with(first, second)
    case = make_case(first, second)
    decision = decide(
        case, store, ResolutionKind.BASIS, fact_ids=[second.fact_id], basis=Basis.ADJUSTED
    )

    assert_conflicts_resolved([case], [decision, decision])


def test_two_different_decisions_for_one_case_are_refused() -> None:
    first, second = make_fact(), make_fact(value=Decimal("1500"))
    store = store_with(first, second)
    case = make_case(first, second)
    first_decision = decide(
        case, store, ResolutionKind.BASIS, fact_ids=[second.fact_id], basis=Basis.ADJUSTED
    )
    second_decision = decide(
        case,
        store,
        ResolutionKind.BASIS,
        fact_ids=[second.fact_id],
        basis=Basis.ADJUSTED,
        reason="A separate reviewer chose the adjusted series",
    )

    with pytest.raises(ResolutionError, match="more than one decision"):
        assert_conflicts_resolved([case], [first_decision, second_decision])
