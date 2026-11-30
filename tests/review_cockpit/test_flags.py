from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError

from cddw.review_cockpit import Claim, ClaimFlag, FlagKind, new_claim, unsupported_claim_flags

NOW = datetime(2026, 11, 21, 9, 0, tzinfo=UTC)
CLIENT = UUID(int=2)
ENGAGEMENT = UUID(int=3)
FACT_ONE = UUID(int=101)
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


def unsourced(**overrides: object) -> Claim:
    return claim(fact_ids=(), **overrides)


def test_an_unsourced_claim_is_flagged() -> None:
    record = unsourced()
    (flag,) = unsupported_claim_flags([record])
    assert flag.claim_id == record.claim_id
    assert flag.kind is FlagKind.UNSUPPORTED_CLAIM
    assert flag.detail == f"no fact supports the claim in section {SECTION}"


def test_a_sourced_claim_is_not_flagged() -> None:
    assert unsupported_claim_flags([claim()]) == ()


def test_only_unsourced_claims_are_flagged() -> None:
    sourced = claim()
    first = unsourced(assertion="Costs rose faster than revenue in 2024.")
    second = unsourced(section_id="revenue_analysis")
    flags = unsupported_claim_flags([sourced, first, second])
    assert {flag.claim_id for flag in flags} == {first.claim_id, second.claim_id}


def test_detection_is_independent_of_input_order() -> None:
    first = unsourced(assertion="Costs rose faster than revenue in 2024.")
    second = unsourced(section_id="revenue_analysis")
    assert unsupported_claim_flags([first, second]) == unsupported_claim_flags([second, first])


def test_repeating_a_claim_does_not_repeat_the_flag() -> None:
    record = unsourced()
    assert unsupported_claim_flags([record, record]) == unsupported_claim_flags([record])


def test_both_occurrences_of_an_unsourced_sentence_are_flagged() -> None:
    first = unsourced()
    second = unsourced(occurrence=2)
    flags = unsupported_claim_flags([first, second])
    assert {flag.claim_id for flag in flags} == {first.claim_id, second.claim_id}


def test_an_empty_draft_has_no_flags() -> None:
    assert unsupported_claim_flags([]) == ()


def test_the_flag_id_is_deterministic() -> None:
    first = unsupported_claim_flags([unsourced()])[0]
    second = unsupported_claim_flags([unsourced()])[0]
    assert first.flag_id == second.flag_id
    assert first.flag_id != first.claim_id
    assert first.flag_id.version == 5


def test_the_pinned_flag_id_is_stable_across_machines() -> None:
    assert (
        str(unsupported_claim_flags([unsourced()])[0].flag_id)
        == "0237b9e8-1ce0-547b-b7ed-463ebb93223d"
    )


def test_a_forged_flag_id_is_refused() -> None:
    flag = unsupported_claim_flags([unsourced()])[0]
    with pytest.raises(ValidationError, match="does not match"):
        ClaimFlag(
            flag_id=uuid4(),
            claim_id=flag.claim_id,
            kind=flag.kind,
            detail=flag.detail,
        )


def test_an_empty_detail_is_refused() -> None:
    flag = unsupported_claim_flags([unsourced()])[0]
    with pytest.raises(ValidationError):
        ClaimFlag(flag_id=flag.flag_id, claim_id=flag.claim_id, kind=flag.kind, detail="")


def test_a_multiline_detail_is_refused() -> None:
    flag = unsupported_claim_flags([unsourced()])[0]
    with pytest.raises(ValidationError, match="single line"):
        ClaimFlag(
            flag_id=flag.flag_id,
            claim_id=flag.claim_id,
            kind=flag.kind,
            detail="no fact supports this claim\nand none is linked",
        )


def test_an_unknown_kind_is_refused() -> None:
    flag = unsupported_claim_flags([unsourced()])[0]
    with pytest.raises(ValidationError):
        ClaimFlag.model_validate(
            {
                "flag_id": flag.flag_id,
                "claim_id": flag.claim_id,
                "kind": "made_up",
                "detail": flag.detail,
            }
        )


def test_unknown_fields_are_refused() -> None:
    flag = unsupported_claim_flags([unsourced()])[0]
    with pytest.raises(ValidationError):
        ClaimFlag.model_validate(
            {
                "flag_id": flag.flag_id,
                "claim_id": flag.claim_id,
                "kind": flag.kind,
                "detail": flag.detail,
                "severity": "critical",
            }
        )


def test_a_flag_is_immutable() -> None:
    flag = unsupported_claim_flags([unsourced()])[0]
    with pytest.raises(ValidationError):
        flag.detail = "a different reason entirely"  # type: ignore[misc]
