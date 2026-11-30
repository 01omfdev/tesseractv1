from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

from cddw.analysis.seed import default_registry
from cddw.review_cockpit import (
    FlagKind,
    MaterialityPolicy,
    ProposedAction,
    Severity,
    build_deck,
    new_claim,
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
OLD = datetime(2024, 6, 1, tzinfo=UTC)
POLICY = MaterialityPolicy(threshold=Decimal("2000"), currency="USD")
REGISTRY = default_registry(published_at=NOW)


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


def fact(value: str, metric_id: str = "revenue") -> Fact:
    return Fact.model_validate(
        {
            "fact_id": uuid4(),
            "client_id": CLIENT,
            "engagement_id": ENGAGEMENT,
            "entity_id": UUID(int=4),
            "metric_id": metric_id,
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


def make_claim(section: str, sentence: str, *sources: Fact):
    return new_claim(
        client_id=CLIENT,
        engagement_id=ENGAGEMENT,
        section_id=section,
        assertion=sentence,
        fact_ids=[source.fact_id for source in sources],
        created_at=NOW,
        created_by="analyst",
    )


def deck_for(claims, facts, *, manifests=None, cutoff: date = CUTOFF):
    return build_deck(
        claims,
        facts={item.fact_id: item for item in facts},
        manifests={DOC: manifest()} if manifests is None else manifests,
        registry=REGISTRY,
        policy=POLICY,
        cutoff=cutoff,
    )


def test_clean_claims_are_approved_in_claim_id_order() -> None:
    revenue = fact("1500")
    ebit = fact("200", metric_id="ebit")
    first = make_claim("revenue_trend", "The company operates in industrial software.", revenue)
    second = make_claim("profitability", "The company sells to enterprise customers.", ebit)

    deck = deck_for([first, second], [revenue, ebit])

    assert deck.flags == ()
    assert [card.proposed_action for card in deck.cards] == [
        ProposedAction.APPROVE,
        ProposedAction.APPROVE,
    ]
    assert [str(card.claim_id) for card in deck.cards] == sorted(
        (str(first.claim_id), str(second.claim_id))
    )


def test_a_figure_no_linked_fact_supports_sends_the_draft_back() -> None:
    revenue = fact("1500")
    claim = make_claim("revenue_trend", "Revenue was 9999 in the year.", revenue)

    deck = deck_for([claim], [revenue])

    assert [flag.kind for flag in deck.flags] == [FlagKind.NUMBER_WITHOUT_SOURCE]
    card = deck.cards[0]
    assert card.proposed_action is ProposedAction.SEND_BACK
    assert [flag.kind for flag in card.flags] == [FlagKind.NUMBER_WITHOUT_SOURCE]


def test_an_unsourced_claim_sends_the_draft_back() -> None:
    claim = make_claim("profitability", "The market is large enough to enter.")

    deck = deck_for([claim], [])

    assert [flag.kind for flag in deck.flags] == [FlagKind.UNSUPPORTED_CLAIM]
    assert deck.cards[0].proposed_action is ProposedAction.SEND_BACK


def test_a_source_older_than_the_cutoff_needs_an_override() -> None:
    revenue = fact("1500")
    claim = make_claim("revenue_trend", "The company operates in industrial software.", revenue)

    deck = deck_for([claim], [revenue], manifests={DOC: manifest(OLD)})

    assert [flag.kind for flag in deck.flags] == [FlagKind.STALE_SOURCE]
    card = deck.cards[0]
    assert card.proposed_action is ProposedAction.OVERRIDE
    assert [flag.severity for flag in card.flags] == [Severity.WARNING]


def test_a_repeated_claim_yields_one_card_with_its_evidence() -> None:
    revenue = fact("1500")
    ebit = fact("200", metric_id="ebit")
    claim = make_claim(
        "revenue_trend", "The company operates in industrial software.", revenue, ebit
    )

    deck = deck_for([claim, claim], [revenue, ebit])

    assert deck.claims == (claim,)
    assert len(deck.cards) == 1
    assert [line.fact_id for line in deck.cards[0].evidence] == list(claim.fact_ids)
    assert [line.metric_id for line in deck.cards[0].evidence] == ["revenue", "ebit"]
