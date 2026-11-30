from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError

from cddw.review_cockpit import (
    ActionError,
    ActionKind,
    ActionLog,
    ClaimCard,
    MaterialityPolicy,
    OverrideReason,
    ProposedAction,
    ReviewAction,
    build_card,
    new_claim,
    number_without_source_flags,
    record_action,
    stale_source_flags,
    unsupported_claim_flags,
)
from cddw.source_ledger import (
    Basis,
    DocumentManifest,
    ExtractionMethod,
    Fact,
    LicenceClass,
    TextLayerStats,
    Unit,
)

NOW = datetime(2026, 11, 21, 9, 0, tzinfo=UTC)
CLIENT = UUID(int=2)
ENGAGEMENT = UUID(int=3)
CUTOFF = date(2025, 1, 1)
DOC = UUID(int=301)
POLICY = MaterialityPolicy(threshold=Decimal("2000"), currency="USD")
OLD = datetime(2024, 6, 1, tzinfo=UTC)
REASON = OverrideReason.WRONG_EXTRACTION
COMMENT = "the extractor read the wrong column"


def manifest(retrieved_at: datetime = datetime(2025, 6, 1, tzinfo=UTC)) -> DocumentManifest:
    return DocumentManifest(
        doc_id=DOC,
        sha256="a" * 64,
        filename="report.pdf",
        media_type="application/pdf",
        byte_size=100,
        text_layer=TextLayerStats(
            page_count=1, pages_with_text=1, total_chars=100, threshold_chars=10
        ),
        retrieved_at=retrieved_at,
        licence_class=LicenceClass.PUBLIC,
        created_at=NOW,
        created_by="tester",
    )


def fact(value: str) -> Fact:
    return Fact.model_validate(
        {
            "fact_id": uuid4(),
            "client_id": CLIENT,
            "engagement_id": ENGAGEMENT,
            "entity_id": UUID(int=4),
            "metric_id": "revenue",
            "registry_version": 1,
            "period_start": date(2024, 1, 1),
            "period_end": date(2024, 12, 31),
            "value": Decimal(value),
            "unit": Unit.CURRENCY,
            "scale": 1,
            "currency": "USD",
            "basis": Basis.REPORTED,
            "source_doc_id": DOC,
            "source_locator": "ixbrl:test:Revenue|2024|USD",
            "extraction_method": ExtractionMethod.XBRL,
            "extractor_version": "test-0",
            "created_at": NOW,
            "created_by": "tester",
        }
    )


def make_claim(sentence: str, *sources: Fact, section: str = "market_overview"):
    return new_claim(
        client_id=CLIENT,
        engagement_id=ENGAGEMENT,
        section_id=section,
        assertion=sentence,
        fact_ids=[source.fact_id for source in sources],
        created_at=NOW,
        created_by="analyst",
    )


def card_with(claim, facts: dict[UUID, Fact], manifests: dict[UUID, DocumentManifest]) -> ClaimCard:
    flags = (
        unsupported_claim_flags([claim])
        + number_without_source_flags([claim], facts)
        + stale_source_flags([claim], facts, manifests, CUTOFF)
    )
    return build_card(claim, flags, facts, manifests, POLICY)


def clean_card() -> ClaimCard:
    source = fact("1500")
    claim = make_claim("The company operates in industrial software.", source)
    return card_with(claim, {source.fact_id: source}, {DOC: manifest()})


def warning_card() -> ClaimCard:
    source = fact("5000")
    claim = make_claim("Revenue was recorded for the year.", source)
    return card_with(claim, {source.fact_id: source}, {DOC: manifest(OLD)})


def critical_card() -> ClaimCard:
    return card_with(make_claim("The market is large."), {}, {})


def test_approve_records_the_decision_and_the_evidence_viewed() -> None:
    card = clean_card()
    action = record_action(card, ActionKind.APPROVE, "alice", NOW)
    assert action.claim_id == card.claim_id
    assert action.action is ActionKind.APPROVE
    assert action.proposed is ProposedAction.APPROVE
    assert action.actor == "alice"
    assert action.at == NOW
    assert action.evidence_fact_ids == tuple(sorted({line.fact_id for line in card.evidence}))
    assert action.flag_ids == ()
    assert action.deviates_from_proposal is False


def test_override_keeps_the_flags_that_were_on_screen() -> None:
    card = warning_card()
    action = record_action(card, ActionKind.OVERRIDE, "alice", NOW, reason=REASON, comment=COMMENT)
    assert action.proposed is ProposedAction.OVERRIDE
    assert action.flag_ids == tuple(sorted({flag.flag_id for flag in card.flags}))
    assert action.reason is REASON
    assert action.comment == COMMENT
    assert action.deviates_from_proposal is False


def test_override_over_a_critical_flag_is_a_deviation() -> None:
    card = critical_card()
    action = record_action(card, ActionKind.OVERRIDE, "alice", NOW, reason=REASON, comment=COMMENT)
    assert action.proposed is ProposedAction.SEND_BACK
    assert action.deviates_from_proposal is True


def test_send_back_is_allowed_on_any_card() -> None:
    clean = record_action(clean_card(), ActionKind.SEND_BACK, "alice", NOW)
    critical = record_action(critical_card(), ActionKind.SEND_BACK, "alice", NOW)
    assert clean.deviates_from_proposal is True
    assert critical.deviates_from_proposal is False


def test_approve_is_refused_over_a_warning() -> None:
    with pytest.raises(ActionError, match="no flags"):
        record_action(warning_card(), ActionKind.APPROVE, "alice", NOW)


def test_approve_is_refused_over_a_critical_flag() -> None:
    with pytest.raises(ActionError, match="no flags"):
        record_action(critical_card(), ActionKind.APPROVE, "alice", NOW)


def test_override_is_refused_without_a_flag() -> None:
    with pytest.raises(ActionError, match="at least one flag"):
        record_action(
            clean_card(), ActionKind.OVERRIDE, "alice", NOW, reason=REASON, comment=COMMENT
        )


def test_an_override_needs_a_reason_code() -> None:
    with pytest.raises(ActionError, match="fixed reason codes"):
        record_action(warning_card(), ActionKind.OVERRIDE, "alice", NOW, comment=COMMENT)


def test_an_override_needs_a_comment() -> None:
    with pytest.raises(ActionError, match="comment"):
        record_action(warning_card(), ActionKind.OVERRIDE, "alice", NOW, reason=REASON)


def test_the_six_codes_are_fixed() -> None:
    assert {code.value for code in OverrideReason} == {
        "wrong_extraction",
        "wrong_basis",
        "wrong_period",
        "superseded_source",
        "definition_mismatch",
        "other",
    }


@pytest.mark.parametrize("reason", list(OverrideReason))
def test_every_fixed_reason_code_is_accepted(reason: OverrideReason) -> None:
    action = record_action(
        warning_card(), ActionKind.OVERRIDE, "alice", NOW, reason=reason, comment=COMMENT
    )
    assert action.reason is reason


def test_a_different_comment_is_a_different_override() -> None:
    card = warning_card()
    first = record_action(card, ActionKind.OVERRIDE, "alice", NOW, reason=REASON, comment=COMMENT)
    second = record_action(
        card, ActionKind.OVERRIDE, "alice", NOW, reason=REASON, comment=COMMENT + ", twice"
    )
    assert first.action_id != second.action_id


def test_a_short_comment_is_refused() -> None:
    with pytest.raises(ValidationError, match="at least 10"):
        record_action(
            warning_card(), ActionKind.OVERRIDE, "alice", NOW, reason=REASON, comment="too short"
        )


def test_a_padded_or_multiline_comment_is_refused() -> None:
    card = warning_card()
    with pytest.raises(ValidationError, match="whitespace"):
        record_action(card, ActionKind.OVERRIDE, "alice", NOW, reason=REASON, comment=" " + COMMENT)
    with pytest.raises(ValidationError, match="single line"):
        record_action(
            card,
            ActionKind.OVERRIDE,
            "alice",
            NOW,
            reason=REASON,
            comment="first line\nsecond line",
        )


def test_approve_and_send_back_carry_no_reason() -> None:
    for kind in (ActionKind.APPROVE, ActionKind.SEND_BACK):
        with pytest.raises(ActionError, match="only an override"):
            record_action(clean_card(), kind, "alice", NOW, reason=REASON)
        with pytest.raises(ActionError, match="only an override"):
            record_action(clean_card(), kind, "alice", NOW, comment=COMMENT)


def test_only_an_override_may_hold_a_reason_in_the_record() -> None:
    action = record_action(clean_card(), ActionKind.APPROVE, "alice", NOW)
    payload = action.model_dump()
    payload["reason"] = REASON
    with pytest.raises(ValidationError, match="only an override"):
        ReviewAction.model_validate(payload)
    payload = action.model_dump()
    payload["comment"] = COMMENT
    with pytest.raises(ValidationError, match="only an override"):
        ReviewAction.model_validate(payload)


def test_the_comment_is_part_of_the_derived_id() -> None:
    action = record_action(
        warning_card(), ActionKind.OVERRIDE, "alice", NOW, reason=REASON, comment=COMMENT
    )
    payload = action.model_dump()
    payload["comment"] = COMMENT + " again"
    with pytest.raises(ValidationError, match="does not match"):
        ReviewAction.model_validate(payload)


def test_a_blank_actor_is_refused() -> None:
    with pytest.raises(ValidationError, match="non-blank"):
        record_action(clean_card(), ActionKind.APPROVE, "   ", NOW)


def test_a_padded_or_multiline_actor_is_refused() -> None:
    card = clean_card()
    with pytest.raises(ValidationError, match="non-blank"):
        record_action(card, ActionKind.APPROVE, " alice", NOW)
    with pytest.raises(ValidationError, match="single line"):
        record_action(card, ActionKind.APPROVE, "alice\nbob", NOW)


def test_a_naive_timestamp_is_refused() -> None:
    with pytest.raises(ValidationError, match="timezone-aware"):
        record_action(clean_card(), ActionKind.APPROVE, "alice", datetime(2026, 11, 21, 9, 0))


def test_the_same_decision_has_one_id() -> None:
    card = clean_card()
    first = record_action(card, ActionKind.APPROVE, "alice", NOW)
    second = record_action(card, ActionKind.APPROVE, "alice", NOW)
    assert first == second


def test_a_different_actor_or_time_is_a_new_action() -> None:
    card = clean_card()
    base = record_action(card, ActionKind.APPROVE, "alice", NOW)
    other_actor = record_action(card, ActionKind.APPROVE, "bob", NOW)
    other_time = record_action(
        card, ActionKind.APPROVE, "alice", datetime(2026, 11, 21, 9, 1, tzinfo=UTC)
    )
    assert len({base.action_id, other_actor.action_id, other_time.action_id}) == 3


def test_a_forged_action_id_is_refused() -> None:
    action = record_action(clean_card(), ActionKind.APPROVE, "alice", NOW)
    payload = action.model_dump()
    payload["action_id"] = uuid4()
    with pytest.raises(ValidationError, match="does not match"):
        ReviewAction.model_validate(payload)


def test_repeated_or_unsorted_ids_are_refused() -> None:
    action = record_action(clean_card(), ActionKind.APPROVE, "alice", NOW)
    payload = action.model_dump()
    payload["evidence_fact_ids"] = [action.evidence_fact_ids[0], action.evidence_fact_ids[0]]
    with pytest.raises(ValidationError, match="must not repeat"):
        ReviewAction.model_validate(payload)
    first, second = uuid4(), uuid4()
    payload = action.model_dump()
    payload["evidence_fact_ids"] = sorted((first, second), key=str, reverse=True)
    payload["action_id"] = uuid4()
    with pytest.raises(ValidationError, match="must be sorted"):
        ReviewAction.model_validate(payload)


def test_an_action_is_frozen_and_closed() -> None:
    action = record_action(clean_card(), ActionKind.APPROVE, "alice", NOW)
    with pytest.raises(ValidationError):
        action.actor = "bob"  # type: ignore[misc]
    payload = action.model_dump()
    payload["confidence"] = "0.9"
    with pytest.raises(ValidationError):
        ReviewAction.model_validate(payload)


def test_the_log_appends_and_reads_back_in_order() -> None:
    log = ActionLog()
    card = clean_card()
    first = log.append(record_action(card, ActionKind.SEND_BACK, "alice", NOW))
    second = log.append(
        record_action(card, ActionKind.APPROVE, "alice", datetime(2026, 11, 21, 9, 2, tzinfo=UTC))
    )
    assert log.actions() == (first, second)
    assert log.for_claim(card.claim_id) == (first, second)
    assert log.for_claim(uuid4()) == ()
    assert log.append(first) == first
    assert log.actions() == (first, second)


def test_the_log_has_no_way_to_change_or_drop_an_action() -> None:
    for name in ("update", "delete", "remove", "clear", "pop"):
        assert not hasattr(ActionLog(), name)
