from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError

from cddw.source_ledger import (
    Basis,
    BBox,
    ExtractionMethod,
    Fact,
    FactQuery,
    FactStatus,
    Unit,
    audit_fact,
    query_facts,
)

NOW = datetime(2026, 11, 21, 9, 0, tzinfo=UTC)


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
        "quote": "Revenue",
        "quote_char_start": 0,
        "quote_char_end": 7,
        "bbox": BBox(x0=0, y0=0, x1=1, y1=1),
        "extraction_method": ExtractionMethod.TEXT,
        "extractor_version": "test-0",
        "created_at": NOW,
        "created_by": "tester",
    }
    data.update(overrides)
    return Fact.model_validate(data)


def test_no_filters_returns_all_oldest_first() -> None:
    newer = make_fact(created_at=NOW + timedelta(minutes=1))
    older = make_fact(created_at=NOW)
    assert query_facts([newer, older], FactQuery()) == (older, newer)


def test_filters_by_tenancy_and_metric() -> None:
    wanted = make_fact(client_id=UUID(int=2), engagement_id=UUID(int=3), metric_id="revenue")
    other_client = make_fact(client_id=UUID(int=9))
    other_metric = make_fact(metric_id="headcount", unit=Unit.COUNT, currency=None)
    result = query_facts(
        [wanted, other_client, other_metric],
        FactQuery(client_id=UUID(int=2), engagement_id=UUID(int=3), metric_id="revenue"),
    )
    assert result == (wanted,)


def test_filters_by_entity() -> None:
    wanted = make_fact(entity_id=UUID(int=4))
    other = make_fact(entity_id=UUID(int=7))
    assert query_facts([wanted, other], FactQuery(entity_id=UUID(int=4))) == (wanted,)


def test_filters_by_status() -> None:
    proposed = make_fact()
    verified = make_fact(status=FactStatus.VERIFIED)
    assert query_facts([proposed, verified], FactQuery(statuses=(FactStatus.VERIFIED,))) == (
        verified,
    )
    assert set(query_facts([proposed, verified], FactQuery(statuses=()))) == {proposed, verified}


def test_instant_fact_matches_only_inside_the_window() -> None:
    instant = make_fact(period_start=None, period_end=None, instant=date(2024, 6, 30))
    inside = FactQuery(period_start=date(2024, 1, 1), period_end=date(2024, 6, 30))
    outside = FactQuery(period_start=date(2024, 2, 1), period_end=date(2024, 5, 31))
    assert query_facts([instant], inside) == (instant,)
    assert query_facts([instant], outside) == ()


def test_duration_fact_overlaps_the_window() -> None:
    fy2024 = make_fact()
    fy2023 = make_fact(period_start=date(2023, 1, 1), period_end=date(2023, 12, 31))
    h2_2024 = FactQuery(period_start=date(2024, 7, 1), period_end=date(2024, 12, 31))
    assert query_facts([fy2023, fy2024], h2_2024) == (fy2024,)


def test_window_needs_both_ends() -> None:
    with pytest.raises(ValidationError, match="both endpoints"):
        FactQuery(period_start=date(2024, 1, 1))


def test_inverted_window_is_refused() -> None:
    with pytest.raises(ValidationError, match="precedes"):
        FactQuery(period_start=date(2024, 12, 31), period_end=date(2024, 1, 1))


def test_audit_walks_the_chain_oldest_first() -> None:
    first = make_fact(status=FactStatus.SUPERSEDED)
    second = make_fact(status=FactStatus.SUPERSEDED, supersedes_fact_id=first.fact_id)
    third = make_fact(status=FactStatus.VERIFIED, supersedes_fact_id=second.fact_id)
    audit = audit_fact(third.fact_id, [first, second, third])
    assert audit.fact == third
    assert audit.predecessors == (first, second)
    assert audit.successor is None

    middle = audit_fact(second.fact_id, [first, second, third])
    assert middle.predecessors == (first,)
    assert middle.successor == third


def test_audit_of_an_unlinked_fact_is_empty() -> None:
    fact = make_fact()
    audit = audit_fact(fact.fact_id, [fact])
    assert audit.predecessors == ()
    assert audit.successor is None


def test_audit_of_an_unknown_fact_raises() -> None:
    with pytest.raises(KeyError, match="no fact"):
        audit_fact(uuid4(), [make_fact()])


def test_audit_of_a_broken_chain_raises() -> None:
    lonely = make_fact(supersedes_fact_id=uuid4())
    with pytest.raises(KeyError, match="not stored"):
        audit_fact(lonely.fact_id, [lonely])


def test_audit_of_a_cycle_raises() -> None:
    first = make_fact(status=FactStatus.SUPERSEDED)
    second = make_fact(status=FactStatus.SUPERSEDED, supersedes_fact_id=first.fact_id)
    data = first.model_dump()
    data["supersedes_fact_id"] = second.fact_id
    looped = Fact.model_validate(data)
    with pytest.raises(ValueError, match="cyclic"):
        audit_fact(looped.fact_id, [looped, second])


def test_audit_refuses_two_successors() -> None:
    prior = make_fact(status=FactStatus.SUPERSEDED)
    one = make_fact(supersedes_fact_id=prior.fact_id)
    two = make_fact(supersedes_fact_id=prior.fact_id)
    with pytest.raises(ValueError, match="2 successors"):
        audit_fact(prior.fact_id, [prior, one, two])
