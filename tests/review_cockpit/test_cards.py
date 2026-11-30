from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError

from cddw.review_cockpit import (
    CardFlag,
    ClaimCard,
    MaterialityPolicy,
    ProposedAction,
    build_card,
    build_cards,
    new_claim,
    number_without_source_flags,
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
DOC_ONE = UUID(int=301)
POLICY = MaterialityPolicy(threshold=Decimal("2000"), currency="USD")


def manifest(retrieved_at: datetime = datetime(2025, 6, 1, tzinfo=UTC)) -> DocumentManifest:
    return DocumentManifest(
        doc_id=DOC_ONE,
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


def fact(
    value: str,
    *,
    unit: Unit = Unit.CURRENCY,
    currency: str | None = "USD",
) -> Fact:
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
            "unit": unit,
            "scale": 1,
            "currency": currency,
            "basis": Basis.REPORTED,
            "source_doc_id": DOC_ONE,
            "source_locator": "ixbrl:test:Revenue|d-2024-01-01-2024-12-31|USD|1",
            "extraction_method": ExtractionMethod.XBRL,
            "extractor_version": "test-0",
            "created_at": NOW,
            "created_by": "tester",
        }
    )


def make_claim(sentence: str, *sources: Fact, section_id: str = "market_overview"):
    return new_claim(
        client_id=CLIENT,
        engagement_id=ENGAGEMENT,
        section_id=section_id,
        assertion=sentence,
        fact_ids=[source.fact_id for source in sources],
        created_at=NOW,
        created_by="analyst",
    )


def ledger(*records: Fact) -> dict[UUID, Fact]:
    return {record.fact_id: record for record in records}


def card_for(
    claim,
    facts: dict[UUID, Fact],
    manifests: dict[UUID, DocumentManifest] | None = None,
) -> ClaimCard:
    flags = (
        unsupported_claim_flags([claim])
        + number_without_source_flags([claim], facts)
        + stale_source_flags([claim], facts, manifests or {}, CUTOFF)
    )
    return build_card(claim, flags, facts, manifests or {}, POLICY)


def test_a_card_carries_the_claim_and_its_proposal() -> None:
    source = fact("1500")
    record = make_claim("The company operates in industrial software.", source)
    card = card_for(record, ledger(source), {DOC_ONE: manifest()})
    assert card.claim_id == record.claim_id
    assert card.section_id == "market_overview"
    assert card.occurrence == record.occurrence
    assert card.assertion == record.assertion
    assert card.supported is True
    assert card.proposed_action is ProposedAction.APPROVE
    assert "no flags" in card.proposal_reason


def test_flags_belong_to_their_claim() -> None:
    first = make_claim("The market is large.", section_id="executive_summary")
    second = make_claim("The market is stable.", section_id="market_overview")
    flags = unsupported_claim_flags([first, second])
    card = build_card(first, flags, {}, {}, POLICY)
    assert len(card.flags) == 1
    assert card.flags[0].kind.value == "unsupported_claim"


def test_card_flags_are_ranked_by_severity() -> None:
    source = fact("1000")
    record = make_claim("Revenue reached 5,000 in 2024.", source)
    facts = ledger(source)
    flags = number_without_source_flags([record], facts) + stale_source_flags(
        [record], facts, {DOC_ONE: manifest(datetime(2024, 6, 1, tzinfo=UTC))}, CUTOFF
    )
    card = build_card(record, flags, facts, {DOC_ONE: manifest()}, POLICY)
    assert [flag.severity.value for flag in card.flags] == ["critical", "warning"]
    assert [flag.kind.value for flag in card.flags] == [
        "number_without_source",
        "stale_source",
    ]


def test_evidence_lists_each_linked_fact_once() -> None:
    first, second = fact("1000"), fact("2000")
    record = make_claim("Revenue grew over the period.", first, second)
    card = card_for(record, ledger(first, second), {DOC_ONE: manifest()})
    assert [line.fact_id for line in card.evidence] == [first.fact_id, second.fact_id]


def test_evidence_carries_the_ledger_source() -> None:
    source = fact("1000")
    record = make_claim("Revenue was recorded for 2024.", source)
    card = card_for(record, ledger(source), {DOC_ONE: manifest()})
    (line,) = card.evidence
    assert line.metric_id == "revenue"
    assert line.value == Decimal("1000")
    assert line.unit is Unit.CURRENCY
    assert line.currency == "USD"
    assert line.period_start == date(2024, 1, 1)
    assert line.source_doc_id == DOC_ONE
    assert line.source_locator == source.source_locator
    assert line.retrieved_at == datetime(2025, 6, 1, tzinfo=UTC)


def test_a_cited_fact_absent_from_the_ledger_is_recorded() -> None:
    source = fact("1000")
    record = make_claim("Revenue was recorded for 2024.", source)
    card = card_for(record, {}, {DOC_ONE: manifest()})
    assert card.evidence == ()
    assert card.missing_fact_ids == (source.fact_id,)


def test_evidence_and_missing_facts_are_disjoint() -> None:
    present, absent = fact("1000"), fact("2000")
    record = make_claim("Revenue was recorded for 2024.", present, absent)
    card = card_for(record, ledger(present), {DOC_ONE: manifest()})
    assert [line.fact_id for line in card.evidence] == [present.fact_id]
    assert card.missing_fact_ids == (absent.fact_id,)


def test_no_manifest_still_shows_the_evidence() -> None:
    source = fact("1000")
    record = make_claim("Revenue was recorded for 2024.", source)
    card = card_for(record, ledger(source))
    (line,) = card.evidence
    assert line.retrieved_at is None


def test_a_warning_proposes_an_override() -> None:
    source = fact("5000")
    record = make_claim("Revenue was recorded for 2024.", source)
    facts = ledger(source)
    stale = stale_source_flags(
        [record], facts, {DOC_ONE: manifest(datetime(2024, 6, 1, tzinfo=UTC))}, CUTOFF
    )
    card = build_card(record, stale, facts, {DOC_ONE: manifest()}, POLICY)
    assert card.flags[0].material is True
    assert card.proposed_action is ProposedAction.OVERRIDE
    assert "override" in card.proposal_reason


def test_a_critical_flag_sends_the_draft_back() -> None:
    record = make_claim("The market is large.")
    card = card_for(record, {})
    assert card.proposed_action is ProposedAction.SEND_BACK
    assert card.proposal_reason.startswith("1 critical flag")


def test_critical_outranks_warning_in_the_proposal() -> None:
    source = fact("1000")
    record = make_claim("Revenue reached 5,000 in 2024.", source)
    facts = ledger(source)
    flags = number_without_source_flags([record], facts) + stale_source_flags(
        [record], facts, {DOC_ONE: manifest(datetime(2024, 6, 1, tzinfo=UTC))}, CUTOFF
    )
    card = build_card(record, flags, facts, {DOC_ONE: manifest()}, POLICY)
    assert card.proposed_action is ProposedAction.SEND_BACK
    assert card.proposal_reason.startswith("1 critical flag")


def test_flags_of_other_claims_do_not_reach_the_card() -> None:
    own = make_claim("The company operates in industrial software.")
    other = make_claim("The market is large.", section_id="executive_summary")
    card = build_card(own, unsupported_claim_flags([other]), {}, {}, POLICY)
    assert card.flags == ()
    assert card.proposed_action is ProposedAction.APPROVE


def test_cards_are_ordered_by_claim_id() -> None:
    claims = [
        make_claim("The market is broad.", section_id="a_section"),
        make_claim("The market is deep.", section_id="b_section"),
        make_claim("The market is tall.", section_id="c_section"),
    ]
    cards = build_cards(claims, unsupported_claim_flags(claims), {}, {}, POLICY)
    assert [str(card.claim_id) for card in cards] == sorted(str(claim.claim_id) for claim in claims)


def test_repeating_a_claim_does_not_repeat_a_card() -> None:
    record = make_claim("The market is large.")
    once = build_cards([record], [], {}, {}, POLICY)
    assert build_cards([record, record], [], {}, {}, POLICY) == once


def test_a_forged_proposal_is_refused() -> None:
    record = make_claim("The market is large.")
    card = card_for(record, {})
    payload = card.model_dump()
    payload["proposed_action"] = ProposedAction.APPROVE
    with pytest.raises(ValidationError, match="does not follow from the flags"):
        ClaimCard.model_validate(payload)


def test_repeated_flags_are_refused() -> None:
    record = make_claim("The market is large.")
    card = card_for(record, {})
    payload = card.model_dump()
    payload["flags"] = [payload["flags"][0], payload["flags"][0]]
    with pytest.raises(ValidationError, match="must not repeat"):
        ClaimCard.model_validate(payload)


def test_repeated_evidence_is_refused() -> None:
    source = fact("1000")
    record = make_claim("Revenue was recorded for 2024.", source)
    card = card_for(record, ledger(source), {DOC_ONE: manifest()})
    payload = card.model_dump()
    payload["evidence"] = [payload["evidence"][0], payload["evidence"][0]]
    with pytest.raises(ValidationError, match="cite each fact once"):
        ClaimCard.model_validate(payload)


def test_a_fact_cannot_be_both_present_and_missing() -> None:
    source = fact("1000")
    record = make_claim("Revenue was recorded for 2024.", source)
    card = card_for(record, ledger(source), {DOC_ONE: manifest()})
    payload = card.model_dump()
    payload["missing_fact_ids"] = [source.fact_id]
    with pytest.raises(ValidationError, match="both present and missing"):
        ClaimCard.model_validate(payload)


def test_a_card_is_frozen_and_closed() -> None:
    record = make_claim("The market is large.")
    card = card_for(record, {})
    with pytest.raises(ValidationError):
        card.proposed_action = ProposedAction.APPROVE  # type: ignore[misc]
    payload = card.model_dump()
    payload["confidence"] = "0.9"
    with pytest.raises(ValidationError):
        ClaimCard.model_validate(payload)


def test_a_card_never_carries_confidence() -> None:
    assert "confidence" not in ClaimCard.model_fields
    assert "confidence" not in CardFlag.model_fields
