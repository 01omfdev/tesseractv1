from __future__ import annotations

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
    DocumentIndex,
    ExportBlocked,
    Fact,
    FactStatus,
    FactWriteRefused,
    FilingStamp,
    MemoryFactStore,
    RestatementError,
    RestatementPlan,
    Unit,
    WriteOutcome,
    assert_exportable,
    audit_fact,
    build_index,
    ingest_document,
    is_amendment,
    plan_restatement,
    write_fact,
)
from cddw.source_ledger.documents import LicenceClass

NOW = datetime(2026, 11, 21, 9, 0, tzinfo=UTC)
REGISTRY = default_registry(published_at=NOW)
ORIGINAL = FilingStamp(filing_id="0000320193-25-000001", form="10-K", filed=date(2025, 11, 1))
AMENDMENT = FilingStamp(filing_id="0000320193-26-000007", form="10-K/A", filed=date(2026, 3, 14))


def make_pdf(path: Path, lines: list[str]) -> Path:
    pdf = canvas.Canvas(str(path), pagesize=LETTER)
    y = 720
    for line in lines:
        pdf.drawString(72, y, line)
        y -= 20
    pdf.showPage()
    pdf.save()
    return path


def make_index(root: Path, name: str, lines: list[str]) -> DocumentIndex:
    path = make_pdf(root / name, lines)
    manifest = ingest_document(
        path, licence_class=LicenceClass.PUBLIC, retrieved_at=NOW, created_by="test"
    )
    return build_index(path, manifest, created_at=NOW)


@pytest.fixture(scope="module")
def docs(tmp_path_factory: pytest.TempPathFactory) -> tuple[DocumentIndex, DocumentIndex]:
    root = tmp_path_factory.mktemp("restatements")
    original = make_index(
        root,
        "10-k.pdf",
        ["Revenue for the year", "ended 31 December 2024 at 1,234 million dollars."],
    )
    amended = make_index(
        root,
        "10-k-a.pdf",
        ["Restated revenue for the year", "ended 31 December 2024 at 1,300 million dollars."],
    )
    return original, amended


def proposal(
    index: DocumentIndex,
    *,
    value: str,
    quote: str,
    **overrides: object,
) -> Fact:
    page = index.page(1)
    start = page.text.index(quote)
    end = start + len(quote)
    boxes = tuple(word.bbox for word in page.words_covering(start, end))
    data: dict[str, object] = {
        "fact_id": uuid4(),
        "client_id": UUID(int=2),
        "engagement_id": UUID(int=3),
        "entity_id": UUID(int=4),
        "metric_id": "revenue",
        "registry_version": 1,
        "period_start": date(2024, 1, 1),
        "period_end": date(2024, 12, 31),
        "value": Decimal(value),
        "unit": Unit.CURRENCY,
        "scale": 1_000_000,
        "currency": "USD",
        "basis": Basis.REPORTED,
        "source_doc_id": index.doc_id,
        "source_page": 1,
        "quote": quote,
        "quote_char_start": start,
        "quote_char_end": end,
        "bbox": BBox(
            x0=min(box.x0 for box in boxes),
            y0=min(box.y0 for box in boxes),
            x1=max(box.x1 for box in boxes),
            y1=max(box.y1 for box in boxes),
        ),
        "extraction_method": "text",
        "extractor_version": "test-0",
        "created_at": NOW,
        "created_by": "tester",
    }
    data.update(overrides)
    return Fact.model_validate(data)


def write(index: DocumentIndex, store: MemoryFactStore, fact: Fact) -> WriteOutcome:
    return write_fact(fact, index=index, store=store, registry=REGISTRY)


def approved_prior(index: DocumentIndex, store: MemoryFactStore) -> Fact:
    outcome = write(index, store, proposal(index, value="1234", quote="1,234 million"))
    store.mark_approved(outcome.fact.fact_id)
    prior = store.get(outcome.fact.fact_id)
    assert prior is not None
    return prior


@pytest.mark.parametrize(
    ("form", "expected"),
    [
        ("10-K/A", True),
        ("10-Q/A", True),
        (" 10-k/a ", True),
        ("10-K", False),
        ("8-K", False),
        ("10-K/AS", False),
    ],
)
def test_amendment_forms(form: str, expected: bool) -> None:
    assert is_amendment(form) is expected


def test_amendment_supersedes_the_approved_fact(
    docs: tuple[DocumentIndex, DocumentIndex],
) -> None:
    original, amended = docs
    store = MemoryFactStore()
    prior = approved_prior(original, store)

    plan = plan_restatement(
        prior,
        proposal(amended, value="1300", quote="1,300 million"),
        prior_filing=ORIGINAL,
        amending_filing=AMENDMENT,
    )
    outcome = write(amended, store, plan.successor)

    assert outcome.fact.status is FactStatus.VERIFIED
    assert outcome.fact.supersedes_fact_id == prior.fact_id
    assert outcome.fact.source_doc_id == amended.doc_id
    assert outcome.fact.source_doc_id != prior.source_doc_id
    assert outcome.conflicts == ()

    prior_now = store.get(prior.fact_id)
    assert prior_now is not None and prior_now.status is FactStatus.SUPERSEDED
    with pytest.raises(ExportBlocked):
        assert_exportable(prior_now)

    chain = audit_fact(outcome.fact.fact_id, store.all())
    assert chain.predecessors == (prior_now,)
    assert chain.successor is None


def test_plan_links_an_unlinked_successor_without_mutating_it(
    docs: tuple[DocumentIndex, DocumentIndex],
) -> None:
    original, amended = docs
    store = MemoryFactStore()
    prior = approved_prior(original, store)
    unlinked = proposal(amended, value="1300", quote="1,300 million")

    plan = plan_restatement(prior, unlinked, prior_filing=ORIGINAL, amending_filing=AMENDMENT)

    assert plan.successor.supersedes_fact_id == prior.fact_id
    assert unlinked.supersedes_fact_id is None


def test_plan_accepts_an_already_linked_successor(
    docs: tuple[DocumentIndex, DocumentIndex],
) -> None:
    original, amended = docs
    store = MemoryFactStore()
    prior = approved_prior(original, store)
    linked = proposal(
        amended, value="1300", quote="1,300 million", supersedes_fact_id=prior.fact_id
    )

    plan = plan_restatement(prior, linked, prior_filing=ORIGINAL, amending_filing=AMENDMENT)
    assert plan.successor is linked


def test_non_amendment_cannot_restate(
    docs: tuple[DocumentIndex, DocumentIndex],
) -> None:
    original, amended = docs
    store = MemoryFactStore()
    prior = approved_prior(original, store)
    base = FilingStamp(filing_id="0000320193-25-000002", form="8-K", filed=date(2025, 12, 1))
    with pytest.raises(RestatementError, match="not an amendment"):
        plan_restatement(
            prior,
            proposal(amended, value="1300", quote="1,300 million"),
            prior_filing=ORIGINAL,
            amending_filing=base,
        )


def test_amendment_must_be_a_different_filing(
    docs: tuple[DocumentIndex, DocumentIndex],
) -> None:
    original, amended = docs
    store = MemoryFactStore()
    prior = approved_prior(original, store)
    same = ORIGINAL.model_copy(update={"form": "10-K/A", "filed": date(2026, 3, 14)})
    with pytest.raises(RestatementError, match="different filing"):
        plan_restatement(
            prior,
            proposal(amended, value="1300", quote="1,300 million"),
            prior_filing=ORIGINAL,
            amending_filing=same,
        )


@pytest.mark.parametrize("filed", [date(2025, 11, 1), date(2025, 10, 31)])
def test_amendment_must_be_filed_after_the_original(
    docs: tuple[DocumentIndex, DocumentIndex], filed: date
) -> None:
    original, amended = docs
    store = MemoryFactStore()
    prior = approved_prior(original, store)
    early = AMENDMENT.model_copy(update={"filed": filed})
    with pytest.raises(RestatementError, match="not after"):
        plan_restatement(
            prior,
            proposal(amended, value="1300", quote="1,300 million"),
            prior_filing=ORIGINAL,
            amending_filing=early,
        )


def test_prior_must_be_approved(docs: tuple[DocumentIndex, DocumentIndex]) -> None:
    original, amended = docs
    store = MemoryFactStore()
    verified = write(original, store, proposal(original, value="1234", quote="1,234 million")).fact
    with pytest.raises(RestatementError, match="only approved facts"):
        plan_restatement(
            verified,
            proposal(amended, value="1300", quote="1,300 million"),
            prior_filing=ORIGINAL,
            amending_filing=AMENDMENT,
        )


@pytest.mark.parametrize(
    "overrides",
    [
        {"status": FactStatus.VERIFIED},
        {"status": FactStatus.SUPERSEDED},
        {
            "status": FactStatus.APPROVED,
            "verified_quote_on_page": True,
            "verified_bbox_contains": True,
        },
    ],
    ids=["verified", "superseded", "approved"],
)
def test_successor_must_be_proposed(
    docs: tuple[DocumentIndex, DocumentIndex], overrides: dict[str, object]
) -> None:
    original, amended = docs
    store = MemoryFactStore()
    prior = approved_prior(original, store)
    with pytest.raises(RestatementError, match="written as proposed"):
        plan_restatement(
            prior,
            proposal(amended, value="1300", quote="1,300 million", **overrides),
            prior_filing=ORIGINAL,
            amending_filing=AMENDMENT,
        )


def test_successor_cannot_supersede_a_third_fact(
    docs: tuple[DocumentIndex, DocumentIndex],
) -> None:
    original, amended = docs
    store = MemoryFactStore()
    prior = approved_prior(original, store)
    stranger = uuid4()
    with pytest.raises(RestatementError, match="already supersedes"):
        plan_restatement(
            prior,
            proposal(amended, value="1300", quote="1,300 million", supersedes_fact_id=stranger),
            prior_filing=ORIGINAL,
            amending_filing=AMENDMENT,
        )


def test_restated_fact_must_cite_the_amending_document(
    docs: tuple[DocumentIndex, DocumentIndex],
) -> None:
    original, _ = docs
    store = MemoryFactStore()
    prior = approved_prior(original, store)
    with pytest.raises(RestatementError, match="its own document"):
        plan_restatement(
            prior,
            proposal(original, value="1300", quote="1,234 million"),
            prior_filing=ORIGINAL,
            amending_filing=AMENDMENT,
        )


@pytest.mark.parametrize(
    "change",
    [
        {"metric_id": "gross_margin"},
        {"basis": Basis.ADJUSTED},
        {"period_start": date(2023, 1, 1), "period_end": date(2023, 12, 31)},
        {"currency": "EUR"},
    ],
)
def test_restatement_cannot_change_the_series(
    docs: tuple[DocumentIndex, DocumentIndex], change: dict[str, object]
) -> None:
    original, amended = docs
    store = MemoryFactStore()
    prior = approved_prior(original, store)
    with pytest.raises(RestatementError, match="must keep the series"):
        plan_restatement(
            prior,
            proposal(amended, value="1300", quote="1,300 million", **change),
            prior_filing=ORIGINAL,
            amending_filing=AMENDMENT,
        )


def test_plan_model_requires_the_link(docs: tuple[DocumentIndex, DocumentIndex]) -> None:
    original, amended = docs
    store = MemoryFactStore()
    prior = approved_prior(original, store)
    unlinked = proposal(amended, value="1300", quote="1,300 million")
    with pytest.raises(ValidationError, match="must supersede the prior"):
        RestatementPlan(
            prior=prior,
            successor=unlinked,
            prior_filing=ORIGINAL,
            amending_filing=AMENDMENT,
        )


def test_write_path_still_refuses_a_broken_amendment_link(
    docs: tuple[DocumentIndex, DocumentIndex],
) -> None:
    """The plan sets the link, but the write path remains the last gate."""
    original, amended = docs
    store = MemoryFactStore()
    prior = approved_prior(original, store)
    plan = plan_restatement(
        prior,
        proposal(amended, value="1300", quote="1,300 million"),
        prior_filing=ORIGINAL,
        amending_filing=AMENDMENT,
    )
    forged = proposal(amended, value="1300", quote="1,300 million", supersedes_fact_id=uuid4())
    with pytest.raises(FactWriteRefused, match="not stored"):
        write(amended, store, forged)
    assert store.get(prior.fact_id) == prior
    assert plan.successor.supersedes_fact_id == prior.fact_id
