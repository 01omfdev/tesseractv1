from __future__ import annotations

import json
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4

import pytest

from cddw.governance.rbac import (
    ActorRegistry,
    AuthorizationError,
    Permission,
    Role,
    matrix,
)
from cddw.review_cockpit import (
    ActionLog,
    MaterialityPolicy,
    TimingLog,
    build_cards,
    new_claim,
    unsupported_claim_flags,
)
from cddw.review_cockpit.api import EvidenceSources, Request, Response, handle_request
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
DOC = UUID(int=301)
POLICY = MaterialityPolicy(threshold=Decimal("2000"), currency="USD")
REASON = "wrong_extraction"
COMMENT = "the extractor read the prior-year column"

EXPECTED: dict[Role, set[Permission]] = {
    Role.PARTNER: set(Permission),
    Role.EM: {
        Permission.VIEW_QUEUE,
        Permission.READ_CARD,
        Permission.OPEN_EVIDENCE,
        Permission.DECIDE_CARD,
        Permission.VIEW_AUDIT,
        Permission.EXPORT_CSV,
    },
    Role.CONSULTANT: {
        Permission.VIEW_QUEUE,
        Permission.READ_CARD,
        Permission.OPEN_EVIDENCE,
        Permission.EXPORT_CSV,
    },
    Role.ADMIN: {
        Permission.VIEW_QUEUE,
        Permission.VIEW_AUDIT,
        Permission.EXPORT_CSV,
    },
}


def manifest() -> DocumentManifest:
    return DocumentManifest(
        doc_id=DOC,
        sha256="a" * 64,
        filename="report.pdf",
        media_type="application/pdf",
        byte_size=100,
        text_layer=TextLayerStats(
            page_count=1, pages_with_text=1, total_chars=100, threshold_chars=10
        ),
        retrieved_at=datetime(2025, 6, 1, tzinfo=UTC),
        licence_class=LicenceClass.PUBLIC,
        created_at=NOW,
        created_by="tester",
    )


def fact(value: str = "1500") -> Fact:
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


def make_claim(sentence: str, section: str, *sources: Fact):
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
        self.fact = fact()
        self.clean_claim = make_claim(
            "The company operates in industrial software.", "market_overview", self.fact
        )
        self.flagged_claim = make_claim("The market is large.", "executive_summary")
        flags = unsupported_claim_flags([self.clean_claim, self.flagged_claim])
        cards = build_cards(
            [self.clean_claim, self.flagged_claim],
            flags,
            {self.fact.fact_id: self.fact},
            {DOC: manifest()},
            POLICY,
        )
        by_claim = {card.claim_id: card for card in cards}
        self.clean = by_claim[self.clean_claim.claim_id]
        self.flagged = by_claim[self.flagged_claim.claim_id]
        self.cards = cards

    def sources(self) -> EvidenceSources:
        return EvidenceSources(
            facts={self.fact.fact_id: self.fact},
            documents={},
            manifests={DOC: manifest()},
        )


def registry() -> ActorRegistry:
    return ActorRegistry(
        {
            "pat": Role.PARTNER,
            "eve": Role.EM,
            "cat": Role.CONSULTANT,
            "ada": Role.ADMIN,
        }
    )


def request(method: str, target: str, actor: str | None, body: bytes = b"") -> Request:
    headers = {} if actor is None else {"X-Actor": actor}
    return Request(method, target, body, headers=headers)


def action_request(card, payload: dict[str, object], actor: str | None) -> Request:
    body = json.dumps(payload).encode()
    return request("POST", f"/cards/{card.claim_id}/actions", actor, body)


def post_action(
    deck: Deck,
    card,
    payload: dict[str, object],
    log: ActionLog,
    actor: str | None,
) -> Response:
    return handle_request(
        action_request(card, payload, actor),
        deck.cards,
        None,
        log,
        rbac=registry(),
    )


@pytest.fixture
def deck() -> Deck:
    return Deck()


# --- the policy itself -----------------------------------------------------


def test_the_matrix_has_exactly_the_four_named_roles() -> None:
    assert set(matrix()) == set(Role)
    assert {role.value for role in matrix()} == {"partner", "em", "consultant", "admin"}


@pytest.mark.parametrize("role", list(Role))
@pytest.mark.parametrize("permission", list(Permission))
def test_each_role_permission_pair_matches_the_matrix(role: Role, permission: Permission) -> None:
    policy = ActorRegistry({"actor": role})
    allowed = permission in EXPECTED[role]
    assert policy.allows("actor", permission) is allowed
    if allowed:
        policy.authorize("actor", permission)
    else:
        with pytest.raises(AuthorizationError) as raised:
            policy.authorize("actor", permission)
        assert raised.value.actor == "actor"
        assert raised.value.permission is permission
        assert raised.value.reason == f"role {role.value} does not grant it"


@pytest.mark.parametrize("permission", list(Permission))
def test_an_empty_registry_denies_every_permission(permission: Permission) -> None:
    policy = ActorRegistry.empty()
    assert not policy.allows("anyone", permission)
    with pytest.raises(AuthorizationError) as raised:
        policy.authorize("anyone", permission)
    assert raised.value.reason == "unknown actor"


def test_an_unknown_actor_is_refused() -> None:
    with pytest.raises(AuthorizationError) as raised:
        registry().authorize("mallory", Permission.VIEW_QUEUE)
    assert raised.value.actor == "mallory"
    assert raised.value.permission is Permission.VIEW_QUEUE
    assert raised.value.reason == "unknown actor"


def test_no_role_is_implicit() -> None:
    assert ActorRegistry.empty().role_for("admin") is None
    assert ActorRegistry.empty().permissions_for("admin") == frozenset()
    assert registry().role_for("admin") is None


def test_the_registry_refuses_blank_and_unknown_entries() -> None:
    with pytest.raises(ValueError, match="non-blank"):
        ActorRegistry({"": Role.PARTNER})
    with pytest.raises(ValueError, match="non-blank"):
        ActorRegistry({"bad\nactor": Role.PARTNER})
    with pytest.raises(ValueError, match="unknown role"):
        ActorRegistry({"actor": "owner"})  # type: ignore[dict-item]


# --- the HTTP boundary -----------------------------------------------------


def test_the_shell_is_public_but_the_queue_needs_an_actor() -> None:
    page = handle_request(request("GET", "/", None), (), rbac=registry())
    assert page.status == 200
    queue = handle_request(request("GET", "/queue", None), (), rbac=registry())
    assert queue.status == 403
    assert queue.body["actor"] == ""
    assert queue.body["permission"] == "view_queue"


def test_an_unknown_actor_is_forbidden_with_the_permission_named() -> None:
    response = handle_request(request("GET", "/queue", "mallory"), (), rbac=registry())
    assert response.status == 403
    assert response.body["actor"] == "mallory"
    assert response.body["permission"] == "view_queue"
    assert response.body["reason"] == "unknown actor"


def test_a_consultant_can_read_but_cannot_approve(deck: Deck) -> None:
    card = handle_request(
        request("GET", f"/cards/{deck.clean.claim_id}", "cat"),
        deck.cards,
        rbac=registry(),
    )
    assert card.status == 200

    log = ActionLog()
    response = post_action(deck, deck.clean, {"action": "approve", "actor": "cat"}, log, "cat")
    assert response.status == 403
    assert response.body["actor"] == "cat"
    assert response.body["permission"] == "decide_card"
    assert "consultant" in response.body["reason"]
    assert log.actions() == ()


def test_a_consultant_can_open_evidence(deck: Deck) -> None:
    pane = handle_request(
        request("GET", f"/evidence/{deck.fact.fact_id}", "cat"),
        deck.cards,
        deck.sources(),
        rbac=registry(),
    )
    assert pane.status == 200

    opened = handle_request(
        request("POST", f"/facts/{deck.fact.fact_id}/opened", "cat"),
        deck.cards,
        deck.sources(),
        timings=TimingLog(),
        rbac=registry(),
    )
    assert opened.status == 200


def test_an_admin_can_audit_but_cannot_read_client_content(deck: Deck) -> None:
    for target in ("/audit", "/actions", "/actions.csv", "/timings", "/timings.csv", "/queue"):
        response = handle_request(request("GET", target, "ada"), deck.cards, rbac=registry())
        assert response.status == 200, target

    for target in (f"/cards/{deck.clean.claim_id}", f"/evidence/{deck.fact.fact_id}"):
        response = handle_request(
            request("GET", target, "ada"), deck.cards, deck.sources(), rbac=registry()
        )
        assert response.status == 403, target
        assert response.body["actor"] == "ada"
        assert response.body["permission"] in {"read_card", "open_evidence"}

    opened = handle_request(
        request("POST", f"/facts/{deck.fact.fact_id}/opened", "ada"),
        deck.cards,
        deck.sources(),
        timings=TimingLog(),
        rbac=registry(),
    )
    assert opened.status == 403
    assert opened.body["permission"] == "open_evidence"


def test_an_em_can_decide_but_cannot_override(deck: Deck) -> None:
    log = ActionLog()
    approved = post_action(deck, deck.clean, {"action": "approve", "actor": "eve"}, log, "eve")
    assert approved.status == 201
    assert len(log.actions()) == 1

    refused = post_action(
        deck,
        deck.flagged,
        {"action": "override", "actor": "eve", "reason": REASON, "comment": COMMENT},
        log,
        "eve",
    )
    assert refused.status == 403
    assert refused.body["actor"] == "eve"
    assert refused.body["permission"] == "override"
    assert len(log.actions()) == 1


def test_a_partner_can_override_and_the_journal_records_the_actor(deck: Deck) -> None:
    log = ActionLog()
    response = post_action(
        deck,
        deck.flagged,
        {"action": "override", "actor": "pat", "reason": REASON, "comment": COMMENT},
        log,
        "pat",
    )
    assert response.status == 201
    assert response.body["action"]["actor"] == "pat"
    assert response.body["action"]["reason"] == REASON
    assert len(log.actions()) == 1
    assert log.actions()[0].actor == "pat"
    assert log.actions()[0].actor != "partner"
    assert log.actions()[0].flag_ids


def test_a_refused_action_leaves_no_journal_entry(deck: Deck, tmp_path: Path) -> None:
    path = tmp_path / "actions.jsonl"
    log = ActionLog(path)
    response = post_action(deck, deck.clean, {"action": "approve", "actor": "cat"}, log, "cat")
    assert response.status == 403
    assert log.actions() == ()
    assert not path.exists()


def test_the_header_actor_must_match_the_body_actor(deck: Deck) -> None:
    log = ActionLog()
    response = post_action(deck, deck.clean, {"action": "approve", "actor": "pat"}, log, "cat")
    assert response.status == 403
    assert response.body["actor"] == "cat"
    assert response.body["permission"] == "decide_card"
    assert "body names actor 'pat'" in response.body["reason"]
    assert log.actions() == ()


def test_a_valid_request_from_an_unknown_actor_is_forbidden(deck: Deck) -> None:
    log = ActionLog()
    response = post_action(
        deck, deck.clean, {"action": "approve", "actor": "mallory"}, log, "mallory"
    )
    assert response.status == 403
    assert response.body["actor"] == "mallory"
    assert response.body["permission"] == "decide_card"
    assert log.actions() == ()


def test_malformed_requests_are_400_even_for_an_unknown_actor(deck: Deck) -> None:
    bad_uuid = handle_request(
        request("GET", "/cards/not-a-uuid", "mallory"), deck.cards, rbac=registry()
    )
    assert bad_uuid.status == 400

    bad_filter = handle_request(
        request("GET", "/queue?kind=sarcasm", "mallory"), deck.cards, rbac=registry()
    )
    assert bad_filter.status == 400

    bad_json = handle_request(
        request("POST", f"/cards/{deck.clean.claim_id}/actions", "mallory", b"not json"),
        deck.cards,
        rbac=registry(),
    )
    assert bad_json.status == 400

    bad_action = handle_request(
        action_request(deck.clean, {"action": "reject", "actor": "mallory"}, "mallory"),
        deck.cards,
        rbac=registry(),
    )
    assert bad_action.status == 400

    forbidden = handle_request(
        action_request(deck.clean, {"action": "approve", "actor": "mallory"}, "mallory"),
        deck.cards,
        rbac=registry(),
    )
    assert forbidden.status == 403


def test_the_audit_page_links_carry_the_actor(deck: Deck) -> None:
    response = handle_request(
        request("GET", "/audit?actor=ada", None),
        deck.cards,
        log=ActionLog(),
        timings=TimingLog(),
        rbac=registry(),
    )
    assert response.status == 200
    page = response.body.decode()
    assert 'href="/actions.csv?actor=ada"' in page
    assert 'href="/timings.csv?actor=ada"' in page

    exported = handle_request(
        request("GET", "/actions.csv?actor=ada", None), deck.cards, rbac=registry()
    )
    assert exported.status == 200


def test_a_query_actor_is_ignored_when_the_header_is_present(deck: Deck) -> None:
    response = handle_request(
        request("GET", "/queue?actor=cat", "mallory"), deck.cards, rbac=registry()
    )
    assert response.status == 403
    assert response.body["actor"] == "mallory"


def test_a_get_on_an_action_route_is_405_without_an_actor(deck: Deck) -> None:
    response = handle_request(
        request("GET", f"/cards/{deck.clean.claim_id}/actions", None),
        deck.cards,
        rbac=registry(),
    )
    assert response.status == 405


def test_an_unknown_route_is_404_without_an_actor() -> None:
    response = handle_request(request("GET", "/not-a-route", None), (), rbac=registry())
    assert response.status == 404
