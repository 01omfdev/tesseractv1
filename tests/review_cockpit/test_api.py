from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID, uuid4

from cddw.review_cockpit import MaterialityPolicy, build_card, new_claim, unsupported_claim_flags
from cddw.review_cockpit.api import Request, Response, handle_request

NOW = datetime(2026, 11, 21, 9, 0, tzinfo=UTC)
CLIENT = UUID(int=2)
ENGAGEMENT = UUID(int=3)
POLICY = MaterialityPolicy(threshold=Decimal("2000"), currency="USD")


def claim(sentence: str, section: str):
    return new_claim(
        client_id=CLIENT,
        engagement_id=ENGAGEMENT,
        section_id=section,
        assertion=sentence,
        fact_ids=[],
        created_at=NOW,
        created_by="analyst",
    )


def cards():
    clean = claim("The company operates in industrial software.", "market_overview")
    flagged = claim("The market is large.", "executive_summary")
    flags = unsupported_claim_flags([clean, flagged])
    return (
        build_card(clean, flags, {}, {}, POLICY),
        build_card(flagged, flags, {}, {}, POLICY),
    )


def get(target: str, method: str = "GET") -> Response:
    return handle_request(Request(method, target), cards())


def test_health_reports_the_cards() -> None:
    response = get("/health")
    assert response.status == 200
    assert response.body == {"status": "ok", "cards": 2}


def test_cards_are_served_as_json() -> None:
    response = get("/cards")
    assert response.status == 200
    assert response.content_type.startswith("application/json")
    payload = response.body
    assert isinstance(payload, dict)
    assert [card["section_id"] for card in payload["cards"]] == [
        "market_overview",
        "executive_summary",
    ]


def test_one_card_is_served_by_claim_id() -> None:
    (first, _) = cards()
    response = get(f"/cards/{first.claim_id}")
    assert response.status == 200
    assert isinstance(response.body, dict)
    assert response.body["card"] == first.model_dump(mode="json")


def test_an_unknown_claim_is_not_found() -> None:
    response = get(f"/cards/{uuid4()}")
    assert response.status == 404


def test_a_malformed_claim_id_is_a_bad_request() -> None:
    response = get("/cards/not-a-uuid")
    assert response.status == 400


def test_the_page_is_served() -> None:
    response = get("/")
    assert response.status == 200
    assert response.content_type.startswith("text/html")
    assert isinstance(response.body, bytes)
    assert b"Review cockpit" in response.body


def test_a_trailing_slash_is_tolerated() -> None:
    assert get("/cards/").body == get("/cards").body


def test_a_non_get_request_is_refused() -> None:
    response = get("/cards", method="POST")
    assert response.status == 405


def test_an_unknown_route_is_not_found() -> None:
    response = get("/facts")
    assert response.status == 404
