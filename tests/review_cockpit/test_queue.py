from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError

from cddw.review_cockpit import (
    FlagKind,
    MaterialityPolicy,
    QueueFilter,
    QueueFilterError,
    Severity,
    build_cards,
    filter_cards,
    new_claim,
    number_without_source_flags,
    parse_queue_filter,
    queue_facets,
    stale_source_flags,
    unsupported_claim_flags,
)
from cddw.review_cockpit.api import Request, handle_request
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
DOC_FRESH = UUID(int=301)
DOC_OLD = UUID(int=302)
POLICY = MaterialityPolicy(threshold=Decimal("2000"), currency="USD")
FRESH = datetime(2025, 6, 1, tzinfo=UTC)
OLD = datetime(2024, 6, 1, tzinfo=UTC)


def manifest(doc_id: UUID, retrieved: datetime) -> DocumentManifest:
    return DocumentManifest(
        doc_id=doc_id,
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


def fact(value: str, doc_id: UUID) -> Fact:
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
            "source_doc_id": doc_id,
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


class QueueDeck:
    def __init__(self) -> None:
        fresh, old = fact("1500", DOC_FRESH), fact("5000", DOC_OLD)
        self.clean_claim = make_claim(
            "The company operates in industrial software.", "executive_summary", fresh
        )
        self.unsupported_claim = make_claim("The market is large.", "executive_summary")
        self.stale_claim = make_claim("Revenue was recorded for the year.", "market_overview", old)
        self.number_claim = make_claim("Revenue was 9999 USD.", "market_overview", fresh)
        self.mixed_claim = make_claim("Revenue was 8888 USD.", "market_overview", old)
        self.claims = (
            self.clean_claim,
            self.unsupported_claim,
            self.stale_claim,
            self.number_claim,
            self.mixed_claim,
        )
        self.facts = {fresh.fact_id: fresh, old.fact_id: old}
        self.manifests = {
            DOC_FRESH: manifest(DOC_FRESH, FRESH),
            DOC_OLD: manifest(DOC_OLD, OLD),
        }
        flags = (
            unsupported_claim_flags(self.claims)
            + number_without_source_flags(self.claims, self.facts)
            + stale_source_flags(self.claims, self.facts, self.manifests, CUTOFF)
        )
        self.cards = build_cards(self.claims, flags, self.facts, self.manifests, POLICY)
        by_claim = {card.claim_id: card for card in self.cards}
        self.clean = by_claim[self.clean_claim.claim_id]
        self.unsupported = by_claim[self.unsupported_claim.claim_id]
        self.stale = by_claim[self.stale_claim.claim_id]
        self.number = by_claim[self.number_claim.claim_id]
        self.mixed = by_claim[self.mixed_claim.claim_id]


@pytest.fixture
def deck() -> QueueDeck:
    return QueueDeck()


def ids(cards) -> set[UUID]:
    return {card.claim_id for card in cards}


def kinds(card) -> set[FlagKind]:
    return {flag.kind for flag in card.flags}


def test_the_deck_has_the_expected_flags(deck: QueueDeck) -> None:
    assert kinds(deck.clean) == set()
    assert kinds(deck.unsupported) == {FlagKind.UNSUPPORTED_CLAIM}
    assert kinds(deck.stale) == {FlagKind.STALE_SOURCE}
    assert kinds(deck.number) == {FlagKind.NUMBER_WITHOUT_SOURCE}
    assert kinds(deck.mixed) == {FlagKind.STALE_SOURCE, FlagKind.NUMBER_WITHOUT_SOURCE}


def test_the_empty_filter_is_the_whole_deck(deck: QueueDeck) -> None:
    criteria = QueueFilter()
    assert criteria.active is False
    assert filter_cards(deck.cards, criteria) == deck.cards


def test_a_kind_filter_keeps_cards_with_that_flag(deck: QueueDeck) -> None:
    criteria = QueueFilter(kinds=frozenset({FlagKind.STALE_SOURCE}))
    assert ids(filter_cards(deck.cards, criteria)) == {
        deck.stale.claim_id,
        deck.mixed.claim_id,
    }


def test_kinds_are_ored(deck: QueueDeck) -> None:
    criteria = QueueFilter(
        kinds=frozenset({FlagKind.UNSUPPORTED_CLAIM, FlagKind.NUMBER_WITHOUT_SOURCE})
    )
    assert ids(filter_cards(deck.cards, criteria)) == {
        deck.unsupported.claim_id,
        deck.number.claim_id,
        deck.mixed.claim_id,
    }


def test_a_critical_filter_excludes_warnings_and_clean_cards(deck: QueueDeck) -> None:
    criteria = QueueFilter(severities=frozenset({Severity.CRITICAL}))
    assert ids(filter_cards(deck.cards, criteria)) == {
        deck.unsupported.claim_id,
        deck.number.claim_id,
        deck.mixed.claim_id,
    }


def test_a_warning_filter_keeps_stale_cards(deck: QueueDeck) -> None:
    criteria = QueueFilter(severities=frozenset({Severity.WARNING}))
    assert ids(filter_cards(deck.cards, criteria)) == {
        deck.stale.claim_id,
        deck.mixed.claim_id,
    }


def test_a_section_filter_uses_the_card_section(deck: QueueDeck) -> None:
    criteria = QueueFilter(sections=frozenset({"executive_summary"}))
    assert ids(filter_cards(deck.cards, criteria)) == {
        deck.clean.claim_id,
        deck.unsupported.claim_id,
    }


def test_dimensions_are_anded(deck: QueueDeck) -> None:
    criteria = QueueFilter(
        sections=frozenset({"market_overview"}),
        severities=frozenset({Severity.WARNING}),
    )
    assert ids(filter_cards(deck.cards, criteria)) == {
        deck.stale.claim_id,
        deck.mixed.claim_id,
    }


def test_a_kind_and_a_severity_may_match_different_flags(deck: QueueDeck) -> None:
    criteria = QueueFilter(
        kinds=frozenset({FlagKind.STALE_SOURCE}),
        severities=frozenset({Severity.CRITICAL}),
    )
    assert ids(filter_cards(deck.cards, criteria)) == {deck.mixed.claim_id}


def test_a_filtered_deck_keeps_its_order(deck: QueueDeck) -> None:
    criteria = QueueFilter(severities=frozenset({Severity.CRITICAL, Severity.WARNING}))
    selected = filter_cards(deck.cards, criteria)
    assert [card.claim_id for card in selected] == [
        card.claim_id for card in deck.cards if card.flags
    ]


def test_facets_count_the_whole_deck(deck: QueueDeck) -> None:
    facets = queue_facets(deck.cards).as_dict()
    assert facets["total"] == 5
    assert facets["clean"] == 1
    assert facets["kinds"] == {
        "unsupported_claim": 1,
        "number_without_source": 2,
        "math_does_not_reconcile": 0,
        "inconsistent_figures": 0,
        "stale_source": 2,
    }
    assert facets["severities"] == {"critical": 3, "warning": 2}
    assert facets["sections"] == {"executive_summary": 2, "market_overview": 3}


def test_a_blank_section_is_refused() -> None:
    with pytest.raises(ValidationError, match="single-line"):
        QueueFilter(sections=frozenset({"  "}))


@pytest.mark.parametrize("section", [" market_overview", "market_overview\nmore"])
def test_a_padded_or_multiline_section_is_refused(section: str) -> None:
    with pytest.raises(ValidationError, match="single-line"):
        QueueFilter(sections=frozenset({section}))


def test_the_filter_is_frozen_and_closed() -> None:
    criteria = QueueFilter(kinds=frozenset({FlagKind.STALE_SOURCE}))
    with pytest.raises(ValidationError):
        criteria.active = True
    with pytest.raises(ValidationError):
        QueueFilter(text="revenue")


def test_the_query_parses_repeated_values_as_or() -> None:
    criteria = parse_queue_filter(
        "kind=stale_source&kind=number_without_source&severity=warning&section=market_overview"
    )
    assert criteria.kinds == {FlagKind.STALE_SOURCE, FlagKind.NUMBER_WITHOUT_SOURCE}
    assert criteria.severities == {Severity.WARNING}
    assert criteria.sections == {"market_overview"}


def test_an_unfiltered_query_is_empty() -> None:
    assert parse_queue_filter("") == QueueFilter()


def test_an_unknown_kind_is_refused() -> None:
    with pytest.raises(QueueFilterError, match="unknown flag kind"):
        parse_queue_filter("kind=sarcasm")


def test_an_unknown_severity_is_refused() -> None:
    with pytest.raises(QueueFilterError, match="expected critical, warning"):
        parse_queue_filter("severity=bad")


def test_an_unknown_parameter_is_refused() -> None:
    with pytest.raises(QueueFilterError, match="unknown filter"):
        parse_queue_filter("text=revenue")


def test_a_blank_section_query_is_refused() -> None:
    with pytest.raises(QueueFilterError, match="single-line"):
        parse_queue_filter("section=")


def get(target: str) -> dict:
    response = handle_request(Request("GET", target), QueueDeck().cards)
    assert response.status == 200
    return response.body


def test_the_queue_route_serves_the_whole_deck() -> None:
    body = get("/queue")
    assert body["total"] == 5
    assert body["matched"] == 5
    assert body["facets"]["total"] == 5
    assert len(body["cards"]) == 5


def test_the_queue_route_filters_by_severity() -> None:
    body = get("/queue?severity=critical")
    assert body["matched"] == 3
    assert body["total"] == 5
    assert len(body["cards"]) == 3


def test_the_queue_route_ors_repeated_kinds() -> None:
    body = get("/queue?kind=stale_source&kind=unsupported_claim")
    assert body["matched"] == 3


def test_the_queue_route_ands_dimensions() -> None:
    body = get("/queue?section=market_overview&severity=warning")
    assert body["matched"] == 2


def test_the_queue_route_refuses_an_unknown_kind() -> None:
    response = handle_request(Request("GET", "/queue?kind=sarcasm"), QueueDeck().cards)
    assert response.status == 400
    assert "unknown flag kind" in response.body["error"]


def test_the_queue_route_refuses_an_unknown_parameter() -> None:
    response = handle_request(Request("GET", "/queue?text=x"), QueueDeck().cards)
    assert response.status == 400
    assert "unknown filter" in response.body["error"]


def test_a_post_on_the_queue_is_refused() -> None:
    response = handle_request(Request("POST", "/queue"), QueueDeck().cards)
    assert response.status == 405


def test_the_page_serves_the_filter_controls() -> None:
    page = handle_request(Request("GET", "/"), ()).body.decode()
    for control in ("filter-kind", "filter-section", "filter-severity", "queue-count"):
        assert 'id="' + control + '"' in page
    assert 'fetch("/queue"' in page
    assert 'id="filter" type="search"' in page
    assert "if (seq !== queueSeq) return;" in page
