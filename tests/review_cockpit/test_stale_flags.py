from __future__ import annotations

from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError

from cddw.review_cockpit import (
    Claim,
    ClaimFlag,
    FlagKind,
    new_claim,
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
DOC_TWO = UUID(int=302)
DOC_THREE = UUID(int=303)


def manifest(
    doc_id: UUID,
    retrieved_at: datetime,
    *,
    salt: str = "a",
) -> DocumentManifest:
    return DocumentManifest(
        doc_id=doc_id,
        sha256=salt * 64,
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


def fact(value: str = "1000", *, doc_id: UUID = DOC_ONE, **overrides: object) -> Fact:
    data: dict[str, object] = {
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
        "source_locator": "ixbrl:test:Revenue|d-2024-01-01-2024-12-31|USD|1",
        "extraction_method": ExtractionMethod.XBRL,
        "extractor_version": "test-0",
        "created_at": NOW,
        "created_by": "tester",
    }
    data.update(overrides)
    return Fact.model_validate(data)


def claim(sentence: str, *sources: Fact, section_id: str = "market_overview") -> Claim:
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


def test_a_source_retrieved_before_the_cutoff_is_flagged() -> None:
    source = fact()
    record = claim("Revenue reached 1,000 in 2024.", source)
    manifests = {DOC_ONE: manifest(DOC_ONE, datetime(2024, 6, 1, tzinfo=UTC))}

    (flag,) = stale_source_flags([record], ledger(source), manifests, CUTOFF)

    assert flag.kind is FlagKind.STALE_SOURCE
    assert flag.claim_id == record.claim_id
    assert flag.source_doc_id == DOC_ONE
    assert flag.cutoff == CUTOFF
    assert flag.detail == (
        f"source document {DOC_ONE} was retrieved 2024-06-01 before the 2025-01-01 cutoff"
    )


def test_a_source_retrieved_on_the_cutoff_is_fresh() -> None:
    source = fact()
    record = claim("Revenue reached 1,000 in 2024.", source)
    manifests = {DOC_ONE: manifest(DOC_ONE, datetime(2025, 1, 1, 8, 0, tzinfo=UTC))}
    assert stale_source_flags([record], ledger(source), manifests, CUTOFF) == ()


def test_a_source_retrieved_after_the_cutoff_is_fresh() -> None:
    source = fact()
    record = claim("Revenue reached 1,000 in 2024.", source)
    manifests = {DOC_ONE: manifest(DOC_ONE, datetime(2025, 3, 1, tzinfo=UTC))}
    assert stale_source_flags([record], ledger(source), manifests, CUTOFF) == ()


def test_each_stale_document_gets_its_own_flag() -> None:
    first = fact(doc_id=DOC_ONE)
    second = fact(doc_id=DOC_TWO)
    record = claim("Revenue reached 1,000 in 2024.", first, second)
    manifests = {
        DOC_ONE: manifest(DOC_ONE, datetime(2024, 6, 1, tzinfo=UTC)),
        DOC_TWO: manifest(DOC_TWO, datetime(2023, 6, 1, tzinfo=UTC), salt="b"),
    }
    flags = stale_source_flags([record], ledger(first, second), manifests, CUTOFF)
    assert len(flags) == 2
    assert {flag.source_doc_id for flag in flags} == {DOC_ONE, DOC_TWO}


def test_a_fresh_document_cited_with_a_stale_one_flags_only_the_stale_one() -> None:
    stale = fact(doc_id=DOC_ONE)
    fresh = fact(doc_id=DOC_TWO)
    record = claim("Revenue reached 1,000 in 2024.", stale, fresh)
    manifests = {
        DOC_ONE: manifest(DOC_ONE, datetime(2024, 6, 1, tzinfo=UTC)),
        DOC_TWO: manifest(DOC_TWO, datetime(2025, 6, 1, tzinfo=UTC), salt="b"),
    }
    (flag,) = stale_source_flags([record], ledger(stale, fresh), manifests, CUTOFF)
    assert flag.source_doc_id == DOC_ONE


def test_one_stale_document_flags_each_claim_that_cites_it() -> None:
    source = fact()
    first = claim("Revenue reached 1,000 in 2024.", source, section_id="executive_summary")
    second = claim("Revenue was 1,000 in 2024.", source, section_id="market_overview")
    manifests = {DOC_ONE: manifest(DOC_ONE, datetime(2024, 6, 1, tzinfo=UTC))}
    flags = stale_source_flags([first, second], ledger(source), manifests, CUTOFF)
    assert len(flags) == 2
    assert {flag.claim_id for flag in flags} == {first.claim_id, second.claim_id}
    assert len({flag.flag_id for flag in flags}) == 2


def test_two_facts_from_one_document_make_one_flag() -> None:
    first = fact(doc_id=DOC_ONE)
    second = fact(doc_id=DOC_ONE)
    record = claim("Revenue reached 1,000 in 2024.", first, second)
    manifests = {DOC_ONE: manifest(DOC_ONE, datetime(2024, 6, 1, tzinfo=UTC))}
    assert len(stale_source_flags([record], ledger(first, second), manifests, CUTOFF)) == 1


def test_a_cited_fact_missing_from_the_ledger_is_ignored() -> None:
    source = fact()
    record = claim("Revenue reached 1,000 in 2024.", source)
    manifests = {DOC_ONE: manifest(DOC_ONE, datetime(2024, 6, 1, tzinfo=UTC))}
    assert stale_source_flags([record], {}, manifests, CUTOFF) == ()


def test_a_document_without_a_manifest_cannot_be_shown_fresh() -> None:
    source = fact()
    record = claim("Revenue reached 1,000 in 2024.", source)
    (flag,) = stale_source_flags([record], ledger(source), {}, CUTOFF)
    assert flag.source_doc_id == DOC_ONE
    assert flag.detail.endswith("has no manifest; freshness cannot be checked")


def test_the_retrieval_date_is_read_in_utc() -> None:
    source = fact()
    record = claim("Revenue reached 1,000 in 2024.", source)
    local = timezone(timedelta(hours=-5))
    retrieved = datetime(2024, 12, 31, 23, 30, tzinfo=local)
    manifests = {DOC_ONE: manifest(DOC_ONE, retrieved)}
    assert stale_source_flags([record], ledger(source), manifests, CUTOFF) == ()
    assert len(stale_source_flags([record], ledger(source), manifests, date(2025, 1, 2))) == 1


def test_moving_the_cutoff_mints_a_new_flag() -> None:
    source = fact()
    record = claim("Revenue reached 1,000 in 2024.", source)
    manifests = {DOC_ONE: manifest(DOC_ONE, datetime(2024, 6, 1, tzinfo=UTC))}
    first = stale_source_flags([record], ledger(source), manifests, CUTOFF)[0]
    later = stale_source_flags([record], ledger(source), manifests, date(2025, 6, 1))[0]
    assert first.flag_id != later.flag_id


def test_detection_is_independent_of_input_order() -> None:
    first_fact = fact()
    second_fact = fact(doc_id=DOC_TWO)
    first = claim("Revenue reached 1,000 in 2024.", first_fact, section_id="executive_summary")
    second = claim("Revenue was 1,000 in 2024.", second_fact, section_id="market_overview")
    manifests = {
        DOC_ONE: manifest(DOC_ONE, datetime(2024, 6, 1, tzinfo=UTC)),
        DOC_TWO: manifest(DOC_TWO, datetime(2024, 7, 1, tzinfo=UTC), salt="b"),
    }
    facts = ledger(first_fact, second_fact)
    assert stale_source_flags([first, second], facts, manifests, CUTOFF) == stale_source_flags(
        [second, first], facts, manifests, CUTOFF
    )


def test_repeating_a_claim_does_not_repeat_the_flags() -> None:
    source = fact()
    record = claim("Revenue reached 1,000 in 2024.", source)
    manifests = {DOC_ONE: manifest(DOC_ONE, datetime(2024, 6, 1, tzinfo=UTC))}
    once = stale_source_flags([record], ledger(source), manifests, CUTOFF)
    assert stale_source_flags([record, record], ledger(source), manifests, CUTOFF) == once


def test_a_claim_without_facts_yields_nothing() -> None:
    record = claim("The market grew strongly.")
    assert stale_source_flags([record], {}, {}, CUTOFF) == ()


def test_the_pinned_flag_id_is_stable_across_machines() -> None:
    source = fact()
    record = claim("Revenue reached 1,000 in 2024.", source)
    manifests = {DOC_ONE: manifest(DOC_ONE, datetime(2024, 6, 1, tzinfo=UTC))}
    (flag,) = stale_source_flags([record], ledger(source), manifests, CUTOFF)
    assert str(flag.flag_id) == "d5697bf2-6e43-5d85-96f2-10c6026293c7"


def test_a_stale_flag_must_name_the_document_and_cutoff() -> None:
    source = fact()
    record = claim("Revenue reached 1,000 in 2024.", source)
    manifests = {DOC_ONE: manifest(DOC_ONE, datetime(2024, 6, 1, tzinfo=UTC))}
    (flag,) = stale_source_flags([record], ledger(source), manifests, CUTOFF)
    with pytest.raises(ValidationError, match="names the document and the cutoff"):
        ClaimFlag(
            flag_id=flag.flag_id,
            claim_id=flag.claim_id,
            kind=flag.kind,
            detail=flag.detail,
            source_doc_id=flag.source_doc_id,
        )


def test_a_stale_flag_cannot_carry_a_token() -> None:
    source = fact()
    record = claim("Revenue reached 1,000 in 2024.", source)
    manifests = {DOC_ONE: manifest(DOC_ONE, datetime(2024, 6, 1, tzinfo=UTC))}
    (flag,) = stale_source_flags([record], ledger(source), manifests, CUTOFF)
    with pytest.raises(ValidationError, match="carries no numeric token"):
        ClaimFlag(
            flag_id=flag.flag_id,
            claim_id=flag.claim_id,
            kind=flag.kind,
            detail=flag.detail,
            source_doc_id=flag.source_doc_id,
            cutoff=flag.cutoff,
            token="1,000",
            char_start=0,
        )


def test_another_kind_cannot_carry_a_stale_source() -> None:
    record = claim("The market grew strongly.")
    flag = unsupported_claim_flags([record])[0]
    with pytest.raises(ValidationError, match="carries no source"):
        ClaimFlag(
            flag_id=flag.flag_id,
            claim_id=flag.claim_id,
            kind=flag.kind,
            detail=flag.detail,
            source_doc_id=DOC_THREE,
            cutoff=CUTOFF,
        )


def test_a_forged_stale_flag_id_is_refused() -> None:
    source = fact()
    record = claim("Revenue reached 1,000 in 2024.", source)
    manifests = {DOC_ONE: manifest(DOC_ONE, datetime(2024, 6, 1, tzinfo=UTC))}
    (flag,) = stale_source_flags([record], ledger(source), manifests, CUTOFF)
    with pytest.raises(ValidationError, match="does not match"):
        ClaimFlag(
            flag_id=flag.flag_id,
            claim_id=flag.claim_id,
            kind=flag.kind,
            detail=flag.detail,
            source_doc_id=DOC_TWO,
            cutoff=CUTOFF,
        )
