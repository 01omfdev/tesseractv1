"""P3-02 — build claims from a Market Pack draft, resolving facts strictly."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

import pytest

from cddw.market_pack import DraftStatement, FactRef, MarketPack, PackSection
from cddw.review_cockpit import (
    ClaimBuildError,
    FlagKind,
    build_claims,
    derive_claim_id,
    unsupported_claim_flags,
)
from cddw.source_ledger import Basis, ExtractionMethod, Fact, FactStatus, Unit

NOW = datetime(2026, 11, 21, 9, 0, tzinfo=UTC)
CLIENT = UUID(int=2)
ENGAGEMENT = UUID(int=3)
ENTITY = UUID(int=4)
FOREIGN_ENGAGEMENT = UUID(int=5)
FOREIGN_ENTITY = UUID(int=6)
METRICS = ("revenue", "ebit", "net_income")
YEARS = (2024, 2025, 2026)


def fact(
    metric_id: str,
    year: int,
    value: str,
    *,
    status: FactStatus = FactStatus.APPROVED,
    client_id: UUID = CLIENT,
    engagement_id: UUID = ENGAGEMENT,
    entity_id: UUID = ENTITY,
) -> Fact:
    data: dict[str, object] = {
        "fact_id": uuid4(),
        "client_id": client_id,
        "engagement_id": engagement_id,
        "entity_id": entity_id,
        "metric_id": metric_id,
        "registry_version": 1,
        "period_start": date(year - 1, 8, 1),
        "period_end": date(year, 7, 31),
        "value": Decimal(value),
        "unit": Unit.CURRENCY,
        "scale": 1_000_000,
        "currency": "USD",
        "basis": Basis.REPORTED,
        "source_doc_id": UUID(int=7),
        "source_locator": f"ixbrl:test:{metric_id}|{year}",
        "extraction_method": ExtractionMethod.XBRL,
        "extractor_version": "test-0",
        "verified_locator_resolves": True,
        "status": status,
        "created_at": NOW,
        "created_by": "tester",
    }
    return Fact.model_validate(data)


def ref(metric_id: str, year: int) -> FactRef:
    return FactRef(metric_id=metric_id, period_end=date(year, 7, 31))


def statement(section: str, metric_id: str, years: tuple[int, ...] = YEARS) -> DraftStatement:
    figures = ", ".join(f"{metric_id} for {year}" for year in years)
    return DraftStatement(
        section_id=section,
        text=f"The draft states {figures} without any arithmetic.",
        facts=tuple(ref(metric_id, year) for year in years),
    )


def ledger() -> tuple[Fact, ...]:
    values = {
        "revenue": ("16285", "18831", "21448"),
        "ebit": ("3420", "4010", "4670"),
        "net_income": ("2963", "3640", "4180"),
    }
    return tuple(
        fact(metric_id, year, values[metric_id][index])
        for metric_id in METRICS
        for index, year in enumerate(YEARS)
    )


def draft(*statements: DraftStatement) -> MarketPack:
    by_section: dict[str, list[DraftStatement]] = {}
    for statement in statements:
        by_section.setdefault(statement.section_id, []).append(statement)
    return MarketPack(
        sections=tuple(
            PackSection(
                section_id=section_id,
                title=section_id.replace("_", " ").title(),
                statements=tuple(items),
            )
            for section_id, items in by_section.items()
        )
    )


SECTIONS = ("market_overview", "financial_summary", "profitability")


def build(
    source: MarketPack, *, facts: tuple[Fact, ...] | None = None, created_at: datetime = NOW
) -> tuple:
    return build_claims(
        source,
        client_id=CLIENT,
        engagement_id=ENGAGEMENT,
        entity_id=ENTITY,
        ledger=ledger() if facts is None else facts,
        created_at=created_at,
        created_by="analyst",
    )


def good_draft() -> MarketPack:
    return draft(*(statement(SECTIONS[index], metric) for index, metric in enumerate(METRICS)))


def test_three_statements_build_nine_cited_claims() -> None:
    claims = build(good_draft())

    assert len(claims) == 3
    assert [len(claim.fact_ids) for claim in claims] == [3, 3, 3]
    assert len({fact_id for claim in claims for fact_id in claim.fact_ids}) == 9


def test_claim_ids_are_derived_from_the_statement() -> None:
    claims = build(good_draft())

    for claim, statement in zip(claims, good_draft().statements, strict=True):
        assert claim.claim_id == derive_claim_id(
            client_id=CLIENT,
            engagement_id=ENGAGEMENT,
            section_id=statement.section_id,
            assertion=statement.text,
        )
        assert claim.assertion == statement.text


def test_two_runs_are_identical() -> None:
    facts = ledger()
    first = build(good_draft(), facts=facts)
    second = build(good_draft(), facts=facts)

    assert [claim.model_dump_json() for claim in first] == [
        claim.model_dump_json() for claim in second
    ]


def test_ref_order_is_preserved_in_the_claim() -> None:
    years = (2026, 2024, 2025)
    facts = ledger()
    claims = build(draft(statement("market_overview", "revenue", years)), facts=facts)

    expected = tuple(
        next(
            row.fact_id
            for row in facts
            if row.metric_id == "revenue" and row.period_end == date(year, 7, 31)
        )
        for year in years
    )
    assert claims[0].fact_ids == expected


def test_an_unsourced_statement_becomes_an_unsupported_claim() -> None:
    source = draft(DraftStatement(section_id="outlook", text="The market will keep growing."))

    (claim,) = build(source)

    assert not claim.supported
    (flag,) = unsupported_claim_flags([claim])
    assert flag.kind is FlagKind.UNSUPPORTED_CLAIM


def test_a_close_lookalike_is_not_cited_when_the_right_fact_exists() -> None:
    approved = fact("revenue", 2024, "16285")
    foreign = fact("revenue", 2024, "16285", engagement_id=FOREIGN_ENGAGEMENT)
    claims = build(
        draft(statement("market_overview", "revenue", (2024,))), facts=(foreign, approved)
    )

    assert claims[0].fact_ids == (approved.fact_id,)


def test_an_unknown_metric_is_refused() -> None:
    with pytest.raises(ClaimBuildError, match="no fact matches gross_profit"):
        build(draft(statement("market_overview", "gross_profit", (2024,))))


def test_a_rejected_candidate_is_refused_and_named() -> None:
    rejected = fact("revenue", 2024, "16285", status=FactStatus.REJECTED)
    with pytest.raises(ClaimBuildError, match="rejected") as raised:
        build(draft(statement("market_overview", "revenue", (2024,))), facts=(rejected,))
    assert str(rejected.fact_id) in str(raised.value)


def test_a_candidate_that_is_not_approved_is_refused_and_named() -> None:
    proposed = fact("revenue", 2024, "16285", status=FactStatus.PROPOSED)
    with pytest.raises(ClaimBuildError, match="no approved fact") as raised:
        build(draft(statement("market_overview", "revenue", (2024,))), facts=(proposed,))
    assert "proposed" in str(raised.value)


def test_an_ambiguous_reference_names_the_count() -> None:
    facts = (fact("revenue", 2024, "16285"), fact("revenue", 2024, "16285"))
    with pytest.raises(ClaimBuildError, match="2 approved facts") as raised:
        build(draft(statement("market_overview", "revenue", (2024,))), facts=facts)
    for row in facts:
        assert str(row.fact_id) in str(raised.value)


def test_a_foreign_engagement_is_named_as_the_only_lookalike() -> None:
    foreign = fact("revenue", 2024, "16285", engagement_id=FOREIGN_ENGAGEMENT)
    with pytest.raises(ClaimBuildError, match="another engagement") as raised:
        build(draft(statement("market_overview", "revenue", (2024,))), facts=(foreign,))
    assert str(foreign.fact_id) in str(raised.value)


def test_a_foreign_entity_is_named_as_the_only_lookalike() -> None:
    foreign = fact("revenue", 2024, "16285", entity_id=FOREIGN_ENTITY)
    with pytest.raises(ClaimBuildError, match="another entity") as raised:
        build(draft(statement("market_overview", "revenue", (2024,))), facts=(foreign,))
    assert str(foreign.fact_id) in str(raised.value)


def test_several_lookalikes_are_counted_not_cited() -> None:
    foreign = (
        fact("revenue", 2024, "16285", engagement_id=FOREIGN_ENGAGEMENT),
        fact("revenue", 2024, "16285", entity_id=FOREIGN_ENTITY),
    )
    with pytest.raises(ClaimBuildError, match="2 candidates exist"):
        build(draft(statement("market_overview", "revenue", (2024,))), facts=foreign)


def test_a_duplicate_ref_in_one_statement_is_refused() -> None:
    source = draft(
        DraftStatement(
            section_id="market_overview",
            text="Revenue appears twice by mistake.",
            facts=(ref("revenue", 2024), ref("revenue", 2024)),
        )
    )
    with pytest.raises(ClaimBuildError, match="fact_ids must not repeat"):
        build(source)


def test_occurrence_zero_is_refused() -> None:
    source = draft(
        DraftStatement(
            section_id="market_overview",
            text="An impossible occurrence is refused.",
            occurrence=0,
        )
    )
    with pytest.raises(ClaimBuildError, match="greater than or equal to 1"):
        build(source)


def test_a_naive_created_at_is_refused() -> None:
    with pytest.raises(ClaimBuildError, match="created_at must be timezone-aware"):
        build(good_draft(), created_at=datetime(2026, 11, 21, 9, 0))
