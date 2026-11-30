from __future__ import annotations

import json
from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

import pytest

from cddw.review_cockpit import (
    ActionLog,
    MaterialityPolicy,
    build_cards,
    new_claim,
    stale_source_flags,
    unsupported_claim_flags,
)
from cddw.review_cockpit.api import Request, Response, handle_request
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
REASON = "wrong_extraction"
COMMENT = "the extractor read the prior-year column"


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


class Deck:
    def __init__(self) -> None:
        fresh, old = fact("1500"), fact("5000")
        self.clean_claim = make_claim("The company operates in industrial software.", fresh)
        self.warning_claim = make_claim("Revenue was recorded for the year.", old)
        self.critical_claim = make_claim("The market is large.", section="executive_summary")
        facts = {fresh.fact_id: fresh, old.fact_id: old}
        flags = stale_source_flags(
            [self.warning_claim],
            facts,
            {DOC: manifest(datetime(2024, 6, 1, tzinfo=UTC))},
            CUTOFF,
        )
        flags += unsupported_claim_flags(
            [self.clean_claim, self.warning_claim, self.critical_claim]
        )
        cards = build_cards(
            [self.clean_claim, self.warning_claim, self.critical_claim],
            flags,
            facts,
            {DOC: manifest()},
            POLICY,
        )
        by_claim = {card.claim_id: card for card in cards}
        self.cards = cards
        self.clean = by_claim[self.clean_claim.claim_id]
        self.warning = by_claim[self.warning_claim.claim_id]
        self.critical = by_claim[self.critical_claim.claim_id]


@pytest.fixture
def deck() -> Deck:
    return Deck()


def post(
    target: str,
    payload: object,
    deck: Deck,
    log: ActionLog | None = None,
) -> Response:
    body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
    return handle_request(Request("POST", target, body), deck.cards, None, log)


def action_path(card) -> str:
    return f"/cards/{card.claim_id}/actions"


def test_approve_is_recorded(deck: Deck) -> None:
    log = ActionLog()
    response = post(action_path(deck.clean), {"action": "approve", "actor": "alice"}, deck, log)
    assert response.status == 201
    recorded = response.body["action"]
    assert recorded["action"] == "approve"
    assert recorded["actor"] == "alice"
    assert recorded["claim_id"] == str(deck.clean.claim_id)
    assert recorded["proposed"] == "approve"
    assert recorded["evidence_fact_ids"] == [str(line.fact_id) for line in deck.clean.evidence]
    assert len(log.actions()) == 1
    assert log.actions()[0].model_dump(mode="json") == recorded


def test_override_is_recorded_over_a_warning(deck: Deck) -> None:
    log = ActionLog()
    response = post(
        action_path(deck.warning),
        {"action": "override", "actor": "bob", "reason": REASON, "comment": COMMENT},
        deck,
        log,
    )
    assert response.status == 201
    recorded = response.body["action"]
    assert recorded["action"] == "override"
    assert recorded["proposed"] == "override"
    assert recorded["reason"] == REASON
    assert recorded["comment"] == COMMENT
    assert recorded["flag_ids"] == [str(flag.flag_id) for flag in deck.warning.flags]


def test_send_back_is_recorded_over_a_critical_flag(deck: Deck) -> None:
    log = ActionLog()
    response = post(action_path(deck.critical), {"action": "send_back", "actor": "bob"}, deck, log)
    assert response.status == 201
    assert response.body["action"]["action"] == "send_back"
    assert [item.action.value for item in log.for_claim(deck.critical.claim_id)] == ["send_back"]


def test_approving_a_flagged_card_is_a_conflict(deck: Deck) -> None:
    log = ActionLog()
    response = post(action_path(deck.warning), {"action": "approve", "actor": "alice"}, deck, log)
    assert response.status == 409
    assert "no flags" in response.body["error"]
    assert log.actions() == ()


def test_overriding_a_clean_card_is_a_conflict(deck: Deck) -> None:
    response = post(
        action_path(deck.clean),
        {"action": "override", "actor": "alice", "reason": REASON, "comment": COMMENT},
        deck,
    )
    assert response.status == 409
    assert "at least one flag" in response.body["error"]


def test_an_override_without_a_reason_is_refused(deck: Deck) -> None:
    response = post(
        action_path(deck.warning),
        {"action": "override", "actor": "alice", "comment": COMMENT},
        deck,
    )
    assert response.status == 400
    assert "reason code" in response.body["error"]


def test_an_override_without_a_comment_is_refused(deck: Deck) -> None:
    response = post(
        action_path(deck.warning), {"action": "override", "actor": "alice", "reason": REASON}, deck
    )
    assert response.status == 400
    assert "comment" in response.body["error"]


def test_an_unknown_reason_code_is_refused(deck: Deck) -> None:
    response = post(
        action_path(deck.warning),
        {"action": "override", "actor": "alice", "reason": "bad_data", "comment": COMMENT},
        deck,
    )
    assert response.status == 400
    assert "unknown reason code" in response.body["error"]
    for code in (
        "wrong_extraction",
        "wrong_basis",
        "wrong_period",
        "superseded_source",
        "definition_mismatch",
        "other",
    ):
        assert code in response.body["error"]


def test_a_non_string_reason_is_refused(deck: Deck) -> None:
    response = post(
        action_path(deck.warning),
        {"action": "override", "actor": "alice", "reason": 7, "comment": COMMENT},
        deck,
    )
    assert response.status == 400


def test_a_short_override_comment_is_refused(deck: Deck) -> None:
    response = post(
        action_path(deck.warning),
        {"action": "override", "actor": "alice", "reason": REASON, "comment": "short"},
        deck,
    )
    assert response.status == 400
    assert "at least 10" in response.body["error"]


def test_a_reason_on_approve_or_send_back_is_refused(deck: Deck) -> None:
    approve = post(
        action_path(deck.clean),
        {"action": "approve", "actor": "alice", "reason": REASON, "comment": COMMENT},
        deck,
    )
    assert approve.status == 400
    assert "only an override" in approve.body["error"]
    send_back = post(
        action_path(deck.critical),
        {"action": "send_back", "actor": "alice", "comment": COMMENT},
        deck,
    )
    assert send_back.status == 400
    assert "only an override" in send_back.body["error"]


def test_the_listed_action_carries_its_reason(deck: Deck) -> None:
    log = ActionLog()
    post(
        action_path(deck.warning),
        {"action": "override", "actor": "bob", "reason": REASON, "comment": COMMENT},
        deck,
        log,
    )
    listed = handle_request(Request("GET", "/actions"), deck.cards, None, log).body["actions"]
    assert listed[0]["reason"] == REASON
    assert listed[0]["comment"] == COMMENT
    assert listed[0]["evidence_fact_ids"] == [str(line.fact_id) for line in deck.warning.evidence]


def test_an_unknown_action_is_refused(deck: Deck) -> None:
    response = post(action_path(deck.clean), {"action": "reject", "actor": "alice"}, deck)
    assert response.status == 400
    assert "unknown action" in response.body["error"]


@pytest.mark.parametrize(
    "payload",
    [
        {"actor": "alice"},
        {"action": "approve"},
        {"action": "approve", "actor": 7},
        {"action": "approve", "actor": "alice", "reason": "because"},
    ],
)
def test_a_malformed_body_is_refused(deck: Deck, payload: dict[str, object]) -> None:
    response = post(action_path(deck.clean), payload, deck)
    assert response.status == 400


def test_a_body_that_is_not_json_is_refused(deck: Deck) -> None:
    response = post(action_path(deck.clean), b"not json", deck)
    assert response.status == 400


def test_a_json_array_is_refused(deck: Deck) -> None:
    response = post(action_path(deck.clean), [], deck)
    assert response.status == 400


def test_a_blank_actor_is_refused(deck: Deck) -> None:
    response = post(action_path(deck.clean), {"action": "approve", "actor": "  "}, deck)
    assert response.status == 400


def test_an_unknown_card_is_not_found(deck: Deck) -> None:
    response = post(f"/cards/{uuid4()}/actions", {"action": "approve", "actor": "a"}, deck)
    assert response.status == 404


def test_a_malformed_claim_id_is_refused(deck: Deck) -> None:
    response = post("/cards/not-a-uuid/actions", {"action": "approve", "actor": "a"}, deck)
    assert response.status == 400


def test_without_a_log_nothing_is_recorded(deck: Deck) -> None:
    response = post(action_path(deck.clean), {"action": "approve", "actor": "alice"}, deck)
    assert response.status == 503


def test_recorded_actions_are_listed(deck: Deck) -> None:
    log = ActionLog()
    post(action_path(deck.clean), {"action": "approve", "actor": "alice"}, deck, log)
    response = handle_request(Request("GET", "/actions"), deck.cards, None, log)
    assert response.status == 200
    assert [item["action"] for item in response.body["actions"]] == ["approve"]
    empty = handle_request(Request("GET", "/actions"), deck.cards)
    assert empty.body == {"actions": []}


def test_a_get_on_the_action_route_is_refused(deck: Deck) -> None:
    response = handle_request(Request("GET", action_path(deck.clean)), deck.cards)
    assert response.status == 405


def test_a_post_elsewhere_is_refused(deck: Deck) -> None:
    response = post(f"/cards/{deck.clean.claim_id}", {"action": "approve", "actor": "a"}, deck)
    assert response.status == 405
