from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

import pytest
from pydantic import ValidationError

from cddw.review_cockpit import (
    ArithmeticAssertion,
    ArithmeticKind,
    Claim,
    derive_claim_id,
    new_claim,
)

NOW = datetime(2026, 11, 21, 9, 0, tzinfo=UTC)
CLIENT = UUID(int=2)
ENGAGEMENT = UUID(int=3)
FACT_ONE = UUID(int=101)
FACT_TWO = UUID(int=102)
SECTION = "market_overview"
SENTENCE = "The market grew 12% in 2024 to reach 1.2 billion dollars."


def claim(**overrides: object) -> Claim:
    data: dict[str, object] = {
        "client_id": CLIENT,
        "engagement_id": ENGAGEMENT,
        "section_id": SECTION,
        "assertion": SENTENCE,
        "fact_ids": (FACT_ONE,),
        "created_at": NOW,
        "created_by": "analyst",
    }
    data.update(overrides)
    return new_claim(**data)  # type: ignore[arg-type]


def payload(**overrides: object) -> dict[str, object]:
    data: dict[str, object] = {
        "claim_id": derive_claim_id(
            client_id=CLIENT,
            engagement_id=ENGAGEMENT,
            section_id=SECTION,
            assertion=SENTENCE,
        ),
        "client_id": CLIENT,
        "engagement_id": ENGAGEMENT,
        "section_id": SECTION,
        "assertion": SENTENCE,
        "fact_ids": (FACT_ONE,),
        "created_at": NOW,
        "created_by": "analyst",
    }
    data.update(overrides)
    return data


def test_the_id_is_derived_from_tenancy_section_sentence_and_occurrence() -> None:
    first = claim()
    second = claim()
    assert first.claim_id == second.claim_id
    assert (
        derive_claim_id(
            client_id=CLIENT, engagement_id=ENGAGEMENT, section_id=SECTION, assertion=SENTENCE
        )
        == first.claim_id
    )
    assert first.claim_id.version == 5


def test_the_sources_do_not_change_the_id() -> None:
    unsourced = claim(fact_ids=())
    one = claim(fact_ids=(FACT_ONE,))
    two = claim(fact_ids=(FACT_TWO, FACT_ONE))
    assert unsourced.claim_id == one.claim_id == two.claim_id


def test_review_metadata_does_not_change_the_id() -> None:
    later = claim(created_at=datetime(2026, 12, 1, tzinfo=UTC), created_by="partner")
    assert later.claim_id == claim().claim_id


@pytest.mark.parametrize(
    "overrides",
    [
        {"client_id": UUID(int=20)},
        {"engagement_id": UUID(int=21)},
        {"section_id": "revenue_analysis"},
        {"assertion": "The market shrank in 2024 by a third."},
        {"occurrence": 2},
    ],
)
def test_a_changed_identity_changes_the_id(overrides: dict[str, object]) -> None:
    assert claim(**overrides).claim_id != claim().claim_id


def test_the_same_sentence_twice_is_two_claims_by_occurrence() -> None:
    first = claim()
    second = claim(occurrence=2)
    assert first.assertion == second.assertion
    assert first.claim_id != second.claim_id


def test_a_claim_without_facts_is_unsupported() -> None:
    assert claim(fact_ids=()).supported is False
    assert claim().supported is True


def test_fact_order_is_kept() -> None:
    record = claim(fact_ids=(FACT_TWO, FACT_ONE))
    assert record.fact_ids == (FACT_TWO, FACT_ONE)


def test_duplicate_fact_ids_are_refused() -> None:
    with pytest.raises(ValidationError, match="must not repeat"):
        claim(fact_ids=(FACT_ONE, FACT_ONE))


def test_arithmetic_operands_must_be_linked_to_the_claim() -> None:
    assertion = ArithmeticAssertion(
        kind=ArithmeticKind.SUM,
        fact_ids=(FACT_ONE, FACT_TWO),
        stated=Decimal("100"),
        tolerance=Decimal("0"),
    )
    with pytest.raises(ValidationError, match="operands must be linked"):
        claim(math=(assertion,))


def test_linked_arithmetic_is_accepted() -> None:
    assertion = ArithmeticAssertion(
        kind=ArithmeticKind.SUM,
        fact_ids=(FACT_ONE, FACT_TWO),
        stated=Decimal("100"),
        tolerance=Decimal("0"),
    )
    record = claim(fact_ids=(FACT_ONE, FACT_TWO), math=(assertion,))
    assert record.math == (assertion,)


def test_a_forged_claim_id_is_refused() -> None:
    with pytest.raises(ValidationError, match="does not match"):
        Claim.model_validate(payload(claim_id=UUID(int=999)))


def test_surrounding_whitespace_is_refused() -> None:
    with pytest.raises(ValidationError, match="leading or trailing whitespace"):
        claim(assertion=f" {SENTENCE}")


def test_a_multiline_assertion_is_refused() -> None:
    with pytest.raises(ValidationError, match="single line"):
        claim(assertion="The market grew in 2024.\nIt reached 1.2 billion.")


@pytest.mark.parametrize("assertion", ["", "   ", "Too short"])
def test_an_assertion_shorter_than_ten_characters_is_refused(assertion: str) -> None:
    with pytest.raises(ValidationError):
        claim(assertion=assertion)


def test_an_assertion_of_exactly_ten_characters_is_allowed() -> None:
    assert claim(assertion="1234567890").assertion == "1234567890"


@pytest.mark.parametrize("section_id", ["", "Market", "1market", "ab", "market-overview"])
def test_a_bad_section_id_is_refused(section_id: str) -> None:
    with pytest.raises(ValidationError):
        claim(section_id=section_id)


def test_occurrence_must_be_positive() -> None:
    with pytest.raises(ValidationError):
        claim(occurrence=0)


def test_a_naive_timestamp_is_refused() -> None:
    with pytest.raises(ValidationError, match="timezone-aware"):
        claim(created_at=datetime(2026, 11, 21, 9, 0))


def test_created_by_cannot_be_blank() -> None:
    with pytest.raises(ValidationError):
        claim(created_by="")


def test_unknown_fields_are_refused() -> None:
    with pytest.raises(ValidationError):
        Claim.model_validate(payload(note="a comment"))


def test_a_claim_is_immutable() -> None:
    record = claim()
    with pytest.raises(ValidationError):
        record.assertion = "A different sentence entirely."  # type: ignore[misc]


def test_the_pinned_id_is_stable_across_machines() -> None:
    assert str(claim().claim_id) == "6ea09856-30d1-539e-8723-a4d7930584d2"
