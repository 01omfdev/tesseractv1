from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError

from cddw.review_cockpit import (
    ActionKind,
    ActionLog,
    FactTiming,
    MaterialityPolicy,
    OverrideReason,
    TimingLog,
    build_cards,
    new_claim,
    record_action,
    stale_source_flags,
    timings_csv,
)
from cddw.review_cockpit.api import EvidenceSources, Request, handle_request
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
ACTION_AT = datetime(2026, 11, 21, 9, 4, 30, tzinfo=UTC)
CLIENT = UUID(int=2)
ENGAGEMENT = UUID(int=3)
CUTOFF = date(2025, 1, 1)
DOC = UUID(int=301)
POLICY = MaterialityPolicy(threshold=Decimal("2000"), currency="USD")
OLD = datetime(2024, 6, 1, tzinfo=UTC)
REASON = OverrideReason.WRONG_EXTRACTION
COMMENT = "the extractor read the wrong column"


def manifest(retrieved: datetime = datetime(2025, 6, 1, tzinfo=UTC)) -> DocumentManifest:
    return DocumentManifest(
        doc_id=DOC,
        sha256="a" * 64,
        filename="report.pdf",
        media_type="application/pdf",
        byte_size=100,
        text_layer=TextLayerStats(
            page_count=1, pages_with_text=1, total_chars=100, threshold_chars=10
        ),
        retrieved_at=retrieved,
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


def make_claim(sentence: str, *sources: Fact):
    return new_claim(
        client_id=CLIENT,
        engagement_id=ENGAGEMENT,
        section_id="market_overview",
        assertion=sentence,
        fact_ids=[source.fact_id for source in sources],
        created_at=NOW,
        created_by="analyst",
    )


class Deck:
    def __init__(self) -> None:
        self.fresh, self.old = fact("1500"), fact("5000")
        self.clean_claim = make_claim("The company operates in industrial software.", self.fresh)
        self.warning_claim = make_claim("Revenue was recorded for the year.", self.old)
        facts = {self.fresh.fact_id: self.fresh, self.old.fact_id: self.old}
        flags = stale_source_flags([self.warning_claim], facts, {DOC: manifest(OLD)}, CUTOFF)
        cards = build_cards(
            [self.clean_claim, self.warning_claim], flags, facts, {DOC: manifest()}, POLICY
        )
        self.cards = cards
        by_claim = {card.claim_id: card for card in cards}
        self.clean = by_claim[self.clean_claim.claim_id]
        self.warning = by_claim[self.warning_claim.claim_id]
        self.facts = facts

    def sources(self) -> EvidenceSources:
        return EvidenceSources(facts=self.facts, documents={}, manifests={})


@pytest.fixture
def deck() -> Deck:
    return Deck()


def test_a_decided_fact_carries_its_open_and_action_times(deck: Deck) -> None:
    clock = TimingLog()
    fact_id = deck.warning.evidence[0].fact_id
    clock.opened(fact_id, NOW)
    action = record_action(
        deck.warning, ActionKind.OVERRIDE, "alice", ACTION_AT, reason=REASON, comment=COMMENT
    )
    rows = clock.record(action)
    assert len(rows) == 1
    row = rows[0]
    assert row.fact_id == fact_id
    assert row.claim_id == deck.warning.claim_id
    assert row.action_id == action.action_id
    assert row.action_type is ActionKind.OVERRIDE
    assert row.actor == "alice"
    assert row.fact_opened_at == NOW
    assert row.fact_action_at == ACTION_AT
    assert row.seconds_to_action == 270


def test_a_fact_never_opened_has_no_open_time(deck: Deck) -> None:
    clock = TimingLog()
    action = record_action(deck.clean, ActionKind.APPROVE, "alice", ACTION_AT)
    rows = clock.record(action)
    assert len(rows) == 1
    assert rows[0].fact_opened_at is None
    assert rows[0].seconds_to_action is None


def test_the_first_open_since_the_last_action_starts_the_clock(deck: Deck) -> None:
    clock = TimingLog()
    fact_id = deck.clean.evidence[0].fact_id
    clock.opened(fact_id, NOW)
    clock.opened(fact_id, NOW + timedelta(minutes=3))
    first = record_action(deck.clean, ActionKind.APPROVE, "alice", ACTION_AT)
    assert clock.record(first)[0].fact_opened_at == NOW

    reopened = ACTION_AT + timedelta(minutes=1)
    clock.opened(fact_id, reopened)
    second = record_action(deck.clean, ActionKind.SEND_BACK, "alice", reopened)
    assert clock.record(second)[0].fact_opened_at == reopened


def test_replaying_the_same_action_does_not_duplicate_rows(deck: Deck) -> None:
    clock = TimingLog()
    action = record_action(deck.clean, ActionKind.APPROVE, "alice", ACTION_AT)
    assert len(clock.record(action)) == 1
    assert clock.record(action) == ()
    assert len(clock.rows()) == 1


def test_every_evidence_fact_gets_a_row() -> None:
    first, second = fact("1000"), fact("2000")
    claim = make_claim("Two figures, one sentence.", first, second)
    facts = {first.fact_id: first, second.fact_id: second}
    flags = stale_source_flags([claim], facts, {DOC: manifest(OLD)}, CUTOFF)
    card = build_cards([claim], flags, facts, {DOC: manifest()}, POLICY)[0]
    assert len(card.evidence) == 2

    clock = TimingLog()
    for line in card.evidence:
        clock.opened(line.fact_id, NOW)
    action = record_action(
        card, ActionKind.OVERRIDE, "alice", ACTION_AT, reason=REASON, comment=COMMENT
    )
    rows = clock.record(action)
    assert [row.fact_id for row in rows] == list(action.evidence_fact_ids)
    assert all(row.fact_opened_at == NOW for row in rows)


def test_an_open_time_must_be_timezone_aware() -> None:
    clock = TimingLog()
    with pytest.raises(ValueError, match="timezone-aware"):
        clock.opened(uuid4(), datetime(2026, 11, 21, 9, 0))


def test_a_fact_opened_after_the_action_is_refused() -> None:
    with pytest.raises(ValidationError, match="opened after the action"):
        FactTiming(
            fact_id=uuid4(),
            claim_id=uuid4(),
            action_id=uuid4(),
            action_type=ActionKind.APPROVE,
            actor="alice",
            fact_opened_at=ACTION_AT + timedelta(seconds=1),
            fact_action_at=ACTION_AT,
        )


def test_a_naive_action_time_is_refused() -> None:
    with pytest.raises(ValidationError, match="timezone-aware"):
        FactTiming(
            fact_id=uuid4(),
            claim_id=uuid4(),
            action_id=uuid4(),
            action_type=ActionKind.APPROVE,
            actor="alice",
            fact_action_at=datetime(2026, 11, 21, 9, 0),
        )


@pytest.mark.parametrize("actor", ["", "   ", "alice\nbob"])
def test_a_blank_or_multiline_actor_is_refused(actor: str) -> None:
    with pytest.raises(ValidationError):
        FactTiming(
            fact_id=uuid4(),
            claim_id=uuid4(),
            action_id=uuid4(),
            action_type=ActionKind.APPROVE,
            actor=actor,
            fact_action_at=ACTION_AT,
        )


def test_the_row_is_frozen_and_closed() -> None:
    row = FactTiming(
        fact_id=uuid4(),
        claim_id=uuid4(),
        action_id=uuid4(),
        action_type=ActionKind.SEND_BACK,
        actor="alice",
        fact_action_at=ACTION_AT,
    )
    with pytest.raises(ValidationError):
        row.actor = "bob"
    with pytest.raises(ValidationError):
        FactTiming(
            fact_id=uuid4(),
            claim_id=uuid4(),
            action_id=uuid4(),
            action_type=ActionKind.SEND_BACK,
            actor="alice",
            fact_action_at=ACTION_AT,
            flag_ids=(),
        )


def test_the_csv_has_a_header_and_one_row_per_fact(deck: Deck) -> None:
    clock = TimingLog()
    fact_id = deck.warning.evidence[0].fact_id
    clock.opened(fact_id, NOW)
    action = record_action(
        deck.warning, ActionKind.OVERRIDE, "alice", ACTION_AT, reason=REASON, comment=COMMENT
    )
    row = clock.record(action)[0]
    lines = timings_csv(clock.rows()).splitlines()
    assert lines[0] == (
        "fact_id,claim_id,action_id,action_type,actor,"
        "fact_opened_at,fact_action_at,seconds_to_action"
    )
    assert lines[1] == ",".join(
        (
            str(fact_id),
            str(deck.warning.claim_id),
            str(action.action_id),
            "override",
            "alice",
            NOW.isoformat(),
            ACTION_AT.isoformat(),
            "270",
        )
    )
    assert row.seconds_to_action == 270


def test_the_csv_leaves_an_unopened_fact_empty(deck: Deck) -> None:
    clock = TimingLog()
    action = record_action(deck.clean, ActionKind.APPROVE, "alice", ACTION_AT)
    clock.record(action)
    fields = timings_csv(clock.rows()).splitlines()[1].split(",")
    assert fields[5] == ""
    assert fields[7] == ""


def test_the_csv_is_only_a_header_without_rows() -> None:
    assert timings_csv(()).splitlines() == [
        "fact_id,claim_id,action_id,action_type,actor,"
        "fact_opened_at,fact_action_at,seconds_to_action"
    ]


def opened(deck: Deck, fact_id: UUID, clock: TimingLog) -> None:
    response = handle_request(
        Request("POST", f"/facts/{fact_id}/opened"), deck.cards, deck.sources(), None, clock
    )
    assert response.status == 200
    assert response.body == {"status": "opened", "fact_id": str(fact_id)}


def act(
    deck: Deck,
    card_name: str,
    payload: dict[str, str],
    log: ActionLog,
    clock: TimingLog,
) -> None:
    card = getattr(deck, card_name)
    response = handle_request(
        Request("POST", f"/cards/{card.claim_id}/actions", json.dumps(payload).encode()),
        deck.cards,
        deck.sources(),
        log,
        clock,
    )
    assert response.status == 201


def test_an_open_then_an_action_exports_the_elapsed_time(deck: Deck) -> None:
    clock = TimingLog()
    log = ActionLog()
    fact_id = deck.clean.evidence[0].fact_id
    opened(deck, fact_id, clock)
    act(deck, "clean", {"action": "approve", "actor": "alice"}, log, clock)
    listed = handle_request(Request("GET", "/timings"), deck.cards, None, log, clock)
    assert listed.status == 200
    assert len(listed.body["timings"]) == 1
    row = listed.body["timings"][0]
    assert row["fact_id"] == str(fact_id)
    assert row["action_type"] == "approve"
    assert row["fact_opened_at"] is not None
    assert row["seconds_to_action"] >= 0


def test_an_action_without_an_open_still_times_the_fact(deck: Deck) -> None:
    clock = TimingLog()
    log = ActionLog()
    act(deck, "clean", {"action": "approve", "actor": "alice"}, log, clock)
    row = handle_request(Request("GET", "/timings"), deck.cards, None, log, clock).body["timings"][
        0
    ]
    assert row["fact_opened_at"] is None
    assert row["seconds_to_action"] is None


def test_opening_an_unknown_fact_is_not_found(deck: Deck) -> None:
    response = handle_request(
        Request("POST", f"/facts/{uuid4()}/opened"), deck.cards, deck.sources(), None, TimingLog()
    )
    assert response.status == 404


def test_opening_without_sources_is_not_found(deck: Deck) -> None:
    response = handle_request(
        Request("POST", f"/facts/{uuid4()}/opened"), deck.cards, None, None, TimingLog()
    )
    assert response.status == 404


def test_a_malformed_fact_id_is_refused(deck: Deck) -> None:
    response = handle_request(
        Request("POST", "/facts/not-a-uuid/opened"),
        deck.cards,
        deck.sources(),
        None,
        TimingLog(),
    )
    assert response.status == 400


def test_opening_without_a_timing_log_is_unavailable(deck: Deck) -> None:
    fact_id = deck.clean.evidence[0].fact_id
    response = handle_request(
        Request("POST", f"/facts/{fact_id}/opened"), deck.cards, deck.sources()
    )
    assert response.status == 503


def test_a_get_on_the_open_route_is_refused(deck: Deck) -> None:
    fact_id = deck.clean.evidence[0].fact_id
    response = handle_request(Request("GET", f"/facts/{fact_id}/opened"), deck.cards)
    assert response.status == 405


def test_the_export_is_csv(deck: Deck) -> None:
    clock = TimingLog()
    log = ActionLog()
    fact_id = deck.clean.evidence[0].fact_id
    opened(deck, fact_id, clock)
    act(deck, "clean", {"action": "approve", "actor": "alice"}, log, clock)
    response = handle_request(Request("GET", "/timings.csv"), deck.cards, None, log, clock)
    assert response.status == 200
    assert response.content_type == "text/csv; charset=utf-8"
    lines = response.body.decode().splitlines()
    assert lines[0].startswith("fact_id,claim_id,action_id,action_type,actor")
    assert lines[1].split(",")[0] == str(fact_id)


def test_without_a_timing_log_the_export_is_empty(deck: Deck) -> None:
    listed = handle_request(Request("GET", "/timings"), deck.cards)
    assert listed.body == {"timings": []}
    csv_body = handle_request(Request("GET", "/timings.csv"), deck.cards)
    assert csv_body.status == 200
    assert len(csv_body.body.decode().splitlines()) == 1


def test_the_page_posts_an_open_before_the_pane() -> None:
    page = handle_request(Request("GET", "/"), ()).body.decode()
    opened = page.index('fetch("/facts/" + factId + "/opened"')
    pane = page.index('const response = await fetch("/evidence/" + factId')
    assert opened < pane
    assert 'method: "POST"' in page[opened:pane]
