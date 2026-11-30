from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError
from reportlab.lib.pagesizes import LETTER
from reportlab.pdfgen import canvas

from cddw.analysis.seed import default_registry
from cddw.source_ledger import (
    Basis,
    BBox,
    ConflictKind,
    DocumentIndex,
    ExportBlocked,
    ExtractionMethod,
    Fact,
    FactStatus,
    FactWriteRefused,
    ImmutableFactError,
    MemoryFactStore,
    TableReconciliation,
    Unit,
    approve,
    assert_exportable,
    build_index,
    ingest_document,
    supersede,
    write_fact,
)
from cddw.source_ledger.documents import LicenceClass
from cddw.source_ledger.verify import Check

NOW = datetime(2026, 11, 21, 9, 0, tzinfo=UTC)
LINE_ONE = "Revenue for the year"
LINE_TWO = "ended 31 December 2024 at 1,234 million dollars."
PAGE_TEXT = f"{LINE_ONE} {LINE_TWO}"
REGISTRY = default_registry(published_at=NOW)


def make_pdf(path: Path, lines: list[str]) -> Path:
    pdf = canvas.Canvas(str(path), pagesize=LETTER)
    y = 720
    for line in lines:
        pdf.drawString(72, y, line)
        y -= 20
    pdf.showPage()
    pdf.save()
    return path


@pytest.fixture
def index(tmp_path: Path) -> DocumentIndex:
    path = make_pdf(tmp_path / "report.pdf", [LINE_ONE, LINE_TWO])
    manifest = ingest_document(
        path, licence_class=LicenceClass.PUBLIC, retrieved_at=NOW, created_by="test"
    )
    return build_index(path, manifest, created_at=NOW)


def pdf_proposal(
    index: DocumentIndex,
    quote: str = "1,234 million",
    *,
    bbox: BBox | None = None,
    **overrides: object,
) -> Fact:
    page = index.page(1)
    start = page.text.index(quote)
    end = start + len(quote)
    if bbox is None:
        boxes = tuple(word.bbox for word in page.words_covering(start, end))
        bbox = BBox(
            x0=min(box.x0 for box in boxes),
            y0=min(box.y0 for box in boxes),
            x1=max(box.x1 for box in boxes),
            y1=max(box.y1 for box in boxes),
        )
    data: dict[str, object] = {
        "fact_id": uuid4(),
        "client_id": UUID(int=2),
        "engagement_id": UUID(int=3),
        "entity_id": UUID(int=4),
        "metric_id": "revenue",
        "registry_version": 1,
        "period_start": date(2024, 1, 1),
        "period_end": date(2024, 12, 31),
        "value": Decimal("1234"),
        "unit": Unit.CURRENCY,
        "scale": 1_000_000,
        "currency": "USD",
        "basis": Basis.REPORTED,
        "source_doc_id": index.doc_id,
        "source_page": 1,
        "quote": quote,
        "quote_char_start": start,
        "quote_char_end": end,
        "bbox": bbox,
        "extraction_method": ExtractionMethod.TEXT,
        "extractor_version": "test-0",
        "created_at": NOW,
        "created_by": "tester",
    }
    data.update(overrides)
    return Fact.model_validate(data)


def xbrl_proposal(**overrides: object) -> Fact:
    data: dict[str, object] = {
        "fact_id": uuid4(),
        "client_id": UUID(int=2),
        "engagement_id": UUID(int=3),
        "entity_id": UUID(int=4),
        "metric_id": "revenue",
        "registry_version": 1,
        "period_start": date(2024, 1, 1),
        "period_end": date(2024, 12, 31),
        "value": Decimal("1234"),
        "unit": Unit.CURRENCY,
        "scale": 1_000_000,
        "currency": "USD",
        "basis": Basis.REPORTED,
        "source_doc_id": UUID(int=5),
        "source_locator": "us-gaap:Revenues|c-2024|USD|0000000000-24-000001",
        "extraction_method": ExtractionMethod.XBRL,
        "extractor_version": "test-0",
        "created_at": NOW,
        "created_by": "tester",
    }
    data.update(overrides)
    return Fact.model_validate(data)


def run_write(
    index: DocumentIndex,
    store: MemoryFactStore,
    fact: Fact,
    resolve_locator: Callable[[str], bool] | None = None,
    reconciliation: TableReconciliation | None = None,
):
    return write_fact(
        fact,
        index=index,
        store=store,
        registry=REGISTRY,
        resolve_locator=resolve_locator,
        reconciliation=reconciliation,
    )


def reconciliation(
    rows: tuple[str, ...] = ("1000", "234"),
    total: str = "1234",
    tolerance: str = "0",
) -> TableReconciliation:
    return TableReconciliation(
        rows=tuple(Decimal(row) for row in rows),
        stated_total=Decimal(total),
        tolerance=Decimal(tolerance),
    )


def test_write_sets_flags_and_verifies(index: DocumentIndex) -> None:
    store = MemoryFactStore()
    outcome = run_write(index, store, pdf_proposal(index))
    assert outcome.fact.status is FactStatus.VERIFIED
    assert outcome.fact.verified_quote_on_page is True
    assert outcome.fact.verified_bbox_contains is True
    assert outcome.verification is not None and outcome.verification.passed
    assert store.get(outcome.fact.fact_id) == outcome.fact
    assert approve(outcome.fact).status is FactStatus.APPROVED


def test_quote_failure_refuses_the_write(index: DocumentIndex) -> None:
    store = MemoryFactStore()
    fact = pdf_proposal(index, "Revenue")
    data = fact.model_dump()
    data["quote"] = "revenue"
    fact = Fact.model_validate(data)
    with pytest.raises(FactWriteRefused, match="not found") as caught:
        run_write(index, store, fact)
    assert caught.value.verification is not None
    assert caught.value.verification.defects[0].check is Check.QUOTE_ON_PAGE
    assert store.all() == ()


def test_bbox_failure_refuses_the_write(index: DocumentIndex) -> None:
    store = MemoryFactStore()
    page = index.page(1)
    start = page.text.index("1,234")
    narrow = page.words_covering(start, start + len("1,234"))
    bbox = BBox(
        x0=narrow[0].bbox.x0,
        y0=narrow[0].bbox.y0,
        x1=narrow[0].bbox.x1,
        y1=narrow[0].bbox.y1,
    )
    with pytest.raises(FactWriteRefused, match="bbox") as caught:
        run_write(index, store, pdf_proposal(index, bbox=bbox))
    assert caught.value.verification is not None
    assert caught.value.verification.defects[0].check is Check.BBOX_CONTAINS
    assert store.all() == ()


def test_document_mismatch_refuses_the_write(index: DocumentIndex) -> None:
    store = MemoryFactStore()
    fact = pdf_proposal(index, source_doc_id=uuid4())
    with pytest.raises(FactWriteRefused, match="cites document"):
        run_write(index, store, fact)
    assert store.all() == ()


def test_caller_cannot_set_verification_flags(index: DocumentIndex) -> None:
    store = MemoryFactStore()
    fact = pdf_proposal(index, verified_quote_on_page=True)
    with pytest.raises(FactWriteRefused, match="set by the write path"):
        run_write(index, store, fact)


def test_only_proposed_facts_are_written(index: DocumentIndex) -> None:
    store = MemoryFactStore()
    fact = pdf_proposal(index, status=FactStatus.VERIFIED)
    with pytest.raises(FactWriteRefused, match="only proposed"):
        run_write(index, store, fact)


def test_duplicate_fact_id_is_refused(index: DocumentIndex) -> None:
    store = MemoryFactStore()
    fact = pdf_proposal(index)
    run_write(index, store, fact)
    with pytest.raises(FactWriteRefused, match="already stored"):
        run_write(index, store, fact)


def test_store_itself_refuses_duplicates(index: DocumentIndex) -> None:
    store = MemoryFactStore()
    stored = run_write(index, store, pdf_proposal(index)).fact
    with pytest.raises(ImmutableFactError, match="already stored"):
        store.append(stored)


def test_registry_version_must_match(index: DocumentIndex) -> None:
    store = MemoryFactStore()
    fact = pdf_proposal(index, registry_version=2)
    with pytest.raises(FactWriteRefused, match="registry v2"):
        run_write(index, store, fact)


def test_basis_must_be_allowed_by_the_metric(index: DocumentIndex) -> None:
    store = MemoryFactStore()
    fact = pdf_proposal(index, basis=Basis.ESTIMATE)
    with pytest.raises(FactWriteRefused, match="basis estimate"):
        run_write(index, store, fact)


def test_unit_must_match_the_metric(index: DocumentIndex) -> None:
    store = MemoryFactStore()
    fact = pdf_proposal(index, unit=Unit.COUNT, currency=None)
    with pytest.raises(FactWriteRefused, match="does not match the registry unit"):
        run_write(index, store, fact)


def test_period_type_must_match_the_metric(index: DocumentIndex) -> None:
    store = MemoryFactStore()
    fact = pdf_proposal(index, period_start=None, period_end=None, instant=date(2024, 12, 31))
    with pytest.raises(FactWriteRefused, match="duration metric"):
        run_write(index, store, fact)


def test_xbrl_needs_a_resolver(index: DocumentIndex) -> None:
    store = MemoryFactStore()
    with pytest.raises(FactWriteRefused, match="locator resolver"):
        run_write(index, store, xbrl_proposal())


def test_xbrl_locator_must_resolve(index: DocumentIndex) -> None:
    store = MemoryFactStore()
    with pytest.raises(FactWriteRefused, match="does not resolve"):
        run_write(index, store, xbrl_proposal(), resolve_locator=lambda locator: False)
    assert store.all() == ()


def test_xbrl_resolved_fact_is_verified(index: DocumentIndex) -> None:
    store = MemoryFactStore()
    outcome = run_write(
        index,
        store,
        xbrl_proposal(),
        resolve_locator=lambda locator: locator.startswith("us-gaap:"),
    )
    assert outcome.verification is None
    assert outcome.fact.verified_locator_resolves is True
    assert outcome.fact.status is FactStatus.VERIFIED
    assert outcome.fact.verified_quote_on_page is None
    assert approve(outcome.fact).status is FactStatus.APPROVED


def test_conflicts_are_reported_not_blocking(index: DocumentIndex) -> None:
    store = MemoryFactStore()
    first = run_write(index, store, pdf_proposal(index, value=Decimal("1234")))
    assert first.conflicts == ()

    second = run_write(index, store, pdf_proposal(index, value=Decimal("1500")))
    assert len(second.conflicts) == 1
    assert {case.kind for case in second.conflicts} == {ConflictKind.VALUE}
    assert len(store.all()) == 2


# --- supersession and immutability ----------------------------------------


def _approved(index: DocumentIndex, store: MemoryFactStore, value: str = "1234") -> Fact:
    outcome = run_write(index, store, pdf_proposal(index, value=Decimal(value)))
    store.mark_approved(outcome.fact.fact_id)
    approved = store.get(outcome.fact.fact_id)
    assert approved is not None
    return approved


def test_approval_is_a_named_transition(index: DocumentIndex) -> None:
    store = MemoryFactStore()
    verified = run_write(index, store, pdf_proposal(index)).fact
    store.mark_approved(verified.fact_id)
    approved = store.get(verified.fact_id)
    assert approved is not None
    assert approved.status is FactStatus.APPROVED
    assert approved.evidence_verified
    with pytest.raises(ImmutableFactError, match="only verified facts"):
        store.mark_approved(verified.fact_id)


def test_store_refuses_to_approve_an_unverified_fact(index: DocumentIndex) -> None:
    store = MemoryFactStore()
    store.append(pdf_proposal(index))
    fact_id = store.all()[0].fact_id
    with pytest.raises(ImmutableFactError, match="only verified facts"):
        store.mark_approved(fact_id)


def test_store_rejects_a_verified_fact(index: DocumentIndex) -> None:
    store = MemoryFactStore()
    verified = run_write(index, store, pdf_proposal(index)).fact
    store.mark_rejected(verified.fact_id)
    rejected = store.get(verified.fact_id)
    assert rejected is not None
    assert rejected.status is FactStatus.REJECTED


def test_store_refuses_to_reject_an_approved_fact(index: DocumentIndex) -> None:
    store = MemoryFactStore()
    approved = _approved(index, store)
    with pytest.raises(ImmutableFactError, match="only verified"):
        store.mark_rejected(approved.fact_id)
    assert store.get(approved.fact_id) == approved


def test_store_refuses_to_reject_a_fact_twice(index: DocumentIndex) -> None:
    store = MemoryFactStore()
    verified = run_write(index, store, pdf_proposal(index)).fact
    store.mark_rejected(verified.fact_id)
    with pytest.raises(ImmutableFactError, match="only verified"):
        store.mark_rejected(verified.fact_id)


def test_store_refuses_to_overwrite_an_approved_fact(index: DocumentIndex) -> None:
    store = MemoryFactStore()
    approved = _approved(index, store)
    edited = pdf_proposal(index, fact_id=approved.fact_id, value=Decimal("9999"))
    with pytest.raises(ImmutableFactError, match="never edited"):
        store.append(edited)
    assert store.get(approved.fact_id) == approved


def test_stored_records_are_frozen(index: DocumentIndex) -> None:
    store = MemoryFactStore()
    stored = run_write(index, store, pdf_proposal(index)).fact
    with pytest.raises(ValidationError):
        stored.value = Decimal("1")  # type: ignore[misc]


def test_supersede_builder_clears_evidence_and_links(index: DocumentIndex) -> None:
    store = MemoryFactStore()
    approved = _approved(index, store)
    prior, replacement = supersede(approved, fact_id=uuid4(), created_at=NOW, created_by="reviewer")
    assert prior.status is FactStatus.SUPERSEDED
    assert replacement.status is FactStatus.PROPOSED
    assert replacement.supersedes_fact_id == approved.fact_id
    assert replacement.verified_quote_on_page is None
    assert replacement.verified_bbox_contains is None


def test_correction_replaces_the_prior_in_the_ledger(index: DocumentIndex) -> None:
    store = MemoryFactStore()
    approved = _approved(index, store, value="1234")
    proposal = pdf_proposal(
        index,
        fact_id=uuid4(),
        value=Decimal("1300"),
        supersedes_fact_id=approved.fact_id,
        created_by="reviewer",
    )
    outcome = run_write(index, store, proposal)
    assert outcome.fact.status is FactStatus.VERIFIED
    prior_now = store.get(approved.fact_id)
    assert prior_now is not None and prior_now.status is FactStatus.SUPERSEDED
    with pytest.raises(ExportBlocked):
        assert_exportable(prior_now)
    assert len(store.all()) == 2
    assert outcome.conflicts == ()


def test_correction_must_target_a_stored_fact(index: DocumentIndex) -> None:
    store = MemoryFactStore()
    proposal = pdf_proposal(index, supersedes_fact_id=uuid4())
    with pytest.raises(FactWriteRefused, match="not stored"):
        run_write(index, store, proposal)
    assert store.all() == ()


def test_correction_must_target_an_approved_fact(index: DocumentIndex) -> None:
    store = MemoryFactStore()
    verified = run_write(index, store, pdf_proposal(index)).fact
    proposal = pdf_proposal(index, supersedes_fact_id=verified.fact_id)
    with pytest.raises(FactWriteRefused, match="only approved facts can be superseded"):
        run_write(index, store, proposal)
    assert store.get(verified.fact_id) == verified
    assert len(store.all()) == 1


@pytest.mark.parametrize(
    "change",
    [
        {"metric_id": "gross_margin"},
        {"basis": Basis.ADJUSTED},
        {"period_start": date(2023, 1, 1), "period_end": date(2023, 12, 31)},
        {"client_id": UUID(int=9)},
    ],
)
def test_correction_cannot_change_the_series(index: DocumentIndex, change: dict) -> None:
    store = MemoryFactStore()
    approved = _approved(index, store)
    proposal = pdf_proposal(index, fact_id=uuid4(), supersedes_fact_id=approved.fact_id, **change)
    with pytest.raises(FactWriteRefused, match="must keep the series"):
        run_write(index, store, proposal)
    assert store.get(approved.fact_id).status is FactStatus.APPROVED


def test_store_supersede_refuses_an_unlinked_successor(index: DocumentIndex) -> None:
    store = MemoryFactStore()
    first = _approved(index, store)
    second = _approved(index, store, value="1500")
    with pytest.raises(ImmutableFactError, match="does not supersede"):
        store.supersede(first.fact_id, second.fact_id)
    assert store.get(first.fact_id).status is FactStatus.APPROVED


def test_store_supersede_refuses_an_unapproved_prior(index: DocumentIndex) -> None:
    store = MemoryFactStore()
    verified = run_write(index, store, pdf_proposal(index)).fact
    store.append(pdf_proposal(index, supersedes_fact_id=verified.fact_id))
    successor = store.all()[-1]
    with pytest.raises(ImmutableFactError, match="only approved facts"):
        store.supersede(verified.fact_id, successor.fact_id)
    assert store.get(verified.fact_id) == verified


# --- table reconciliation --------------------------------------------------


def test_table_fact_requires_a_reconciliation_check(index: DocumentIndex) -> None:
    store = MemoryFactStore()
    proposal = pdf_proposal(index, extraction_method=ExtractionMethod.TABLE)
    with pytest.raises(FactWriteRefused, match="needs a reconciliation check"):
        run_write(index, store, proposal)
    assert store.all() == ()


def test_failed_reconciliation_refuses_the_write(index: DocumentIndex) -> None:
    store = MemoryFactStore()
    proposal = pdf_proposal(index, extraction_method=ExtractionMethod.TABLE)
    with pytest.raises(FactWriteRefused, match="rows sum to 1000"):
        run_write(index, store, proposal, reconciliation=reconciliation(rows=("1000",)))
    assert store.all() == ()


def test_passing_reconciliation_marks_the_fact(index: DocumentIndex) -> None:
    store = MemoryFactStore()
    proposal = pdf_proposal(index, extraction_method=ExtractionMethod.TABLE)
    outcome = run_write(index, store, proposal, reconciliation=reconciliation(tolerance="0.5"))
    assert outcome.fact.status is FactStatus.VERIFIED
    assert outcome.fact.verified_table_reconciles is True
    assert outcome.fact.evidence_verified
    assert store.get(outcome.fact.fact_id) == outcome.fact


def test_reconciliation_on_a_text_fact_is_refused(index: DocumentIndex) -> None:
    store = MemoryFactStore()
    with pytest.raises(FactWriteRefused, match="table-extracted facts only"):
        run_write(index, store, pdf_proposal(index), reconciliation=reconciliation())


def test_page_checks_still_run_for_a_table_fact(index: DocumentIndex) -> None:
    store = MemoryFactStore()
    proposal = pdf_proposal(
        index,
        extraction_method=ExtractionMethod.TABLE,
        bbox=BBox(x0=0, y0=0, x1=1, y1=1),
    )
    with pytest.raises(FactWriteRefused, match="million"):
        run_write(index, store, proposal, reconciliation=reconciliation())
    assert store.all() == ()
