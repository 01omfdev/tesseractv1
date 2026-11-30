from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from reportlab.lib.pagesizes import LETTER
from reportlab.pdfgen import canvas

from cddw.analysis.seed import default_registry
from cddw.source_ledger import (
    Basis,
    BBox,
    DocumentIndex,
    ExtractionMethod,
    Fact,
    FactStatus,
    FactWriteRefused,
    MemoryFactStore,
    Unit,
    build_index,
    derive_fact_id,
    identity_payload,
    ingest_document,
    with_derived_id,
    write_fact,
)
from cddw.source_ledger.documents import LicenceClass

NOW = datetime(2026, 11, 21, 9, 0, tzinfo=UTC)
REGISTRY = default_registry(published_at=NOW)
LINE_ONE = "Revenue for the year"
LINE_TWO = "ended 31 December 2024 at 1,234 million dollars."
QUOTE = "1,234 million"
INSTANT_QUOTE = "net debt of 330 million"


def pdf_fact(**overrides: object) -> Fact:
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
        "source_page": 1,
        "quote": QUOTE,
        "quote_char_start": 10,
        "quote_char_end": 10 + len(QUOTE),
        "bbox": BBox(x0=72, y0=700, x1=160, y1=712),
        "extraction_method": ExtractionMethod.TEXT,
        "extractor_version": "test-0",
        "created_at": NOW,
        "created_by": "tester",
    }
    data.update(overrides)
    return Fact.model_validate(data)


def xbrl_fact(**overrides: object) -> Fact:
    data: dict[str, object] = {
        "fact_id": uuid4(),
        "client_id": UUID(int=2),
        "engagement_id": UUID(int=3),
        "entity_id": UUID(int=4),
        "metric_id": "revenue",
        "registry_version": 1,
        "period_start": date(2024, 1, 1),
        "period_end": date(2024, 12, 31),
        "value": Decimal("1234000000"),
        "unit": Unit.CURRENCY,
        "scale": 1,
        "currency": "GBP",
        "basis": Basis.REPORTED,
        "source_doc_id": UUID(int=5),
        "source_locator": "ixbrl:uk-core:Revenue|d-2024-01-01-2024-12-31|GBP|1",
        "extraction_method": ExtractionMethod.XBRL,
        "extractor_version": "test-0",
        "created_at": NOW,
        "created_by": "tester",
    }
    data.update(overrides)
    return Fact.model_validate(data)


def instant_fact(**overrides: object) -> Fact:
    data: dict[str, object] = {
        "fact_id": uuid4(),
        "client_id": UUID(int=2),
        "engagement_id": UUID(int=3),
        "entity_id": UUID(int=4),
        "metric_id": "net_debt",
        "registry_version": 1,
        "instant": date(2024, 12, 31),
        "value": Decimal("330"),
        "unit": Unit.CURRENCY,
        "scale": 1_000_000,
        "currency": "USD",
        "basis": Basis.REPORTED,
        "source_doc_id": UUID(int=5),
        "source_page": 2,
        "quote": INSTANT_QUOTE,
        "quote_char_start": 10,
        "quote_char_end": 10 + len(INSTANT_QUOTE),
        "bbox": BBox(x0=72, y0=600, x1=220, y1=612),
        "extraction_method": ExtractionMethod.TEXT,
        "extractor_version": "test-0",
        "created_at": NOW,
        "created_by": "tester",
    }
    data.update(overrides)
    return Fact.model_validate(data)


def test_same_inputs_produce_the_same_id() -> None:
    first = pdf_fact()
    second = pdf_fact()
    assert first.fact_id != second.fact_id
    assert derive_fact_id(first) == derive_fact_id(second)


def test_with_derived_id_stamps_a_copy_and_leaves_the_input_alone() -> None:
    fact = pdf_fact()
    original_id = fact.fact_id
    stamped = with_derived_id(fact)
    assert stamped.fact_id == derive_fact_id(fact)
    assert stamped.fact_id != original_id
    assert fact.fact_id == original_id
    assert stamped.model_dump(exclude={"fact_id"}) == fact.model_dump(exclude={"fact_id"})


def test_verification_and_lifecycle_do_not_change_the_id() -> None:
    fact = pdf_fact()
    verified = fact.model_copy(
        update={
            "status": FactStatus.VERIFIED,
            "verified_quote_on_page": True,
            "verified_bbox_contains": True,
        }
    )
    approved = verified.model_copy(update={"status": FactStatus.APPROVED})
    assert derive_fact_id(verified) == derive_fact_id(fact)
    assert derive_fact_id(approved) == derive_fact_id(fact)


def test_presentation_and_review_metadata_do_not_change_the_id() -> None:
    fact = pdf_fact()
    other = fact.model_copy(
        update={
            "scale": 1,
            "confidence": Decimal("0.9"),
            "quote_char_start": 0,
            "quote_char_end": len(QUOTE),
            "bbox": BBox(x0=1, y0=2, x1=3, y1=4),
            "extractor_version": "other-2",
            "registry_version": 2,
            "created_at": datetime(2025, 1, 1, tzinfo=UTC),
            "created_by": "someone else",
        }
    )
    assert derive_fact_id(other) == derive_fact_id(fact)


def test_a_supersession_link_does_not_change_the_id() -> None:
    assert derive_fact_id(pdf_fact(supersedes_fact_id=UUID(int=99))) == derive_fact_id(pdf_fact())


@pytest.mark.parametrize(
    "overrides",
    [
        {"value": Decimal("1235")},
        {"client_id": UUID(int=20)},
        {"engagement_id": UUID(int=21)},
        {"entity_id": UUID(int=22)},
        {"metric_id": "gross_profit"},
        {"basis": Basis.ADJUSTED},
        {"period_start": date(2024, 2, 1)},
        {"period_end": date(2025, 1, 31)},
        {"unit": Unit.COUNT, "currency": None},
        {"currency": "EUR"},
        {"source_doc_id": UUID(int=23)},
        {"source_page": 2},
        {"quote": "1,234", "quote_char_start": 5, "quote_char_end": 10},
    ],
)
def test_a_changed_input_changes_the_id(overrides: dict[str, object]) -> None:
    assert derive_fact_id(pdf_fact(**overrides)) != derive_fact_id(pdf_fact())


def test_a_changed_instant_changes_the_id() -> None:
    assert derive_fact_id(instant_fact(instant=date(2025, 3, 31))) != derive_fact_id(instant_fact())


def test_a_changed_xbrl_locator_changes_the_id() -> None:
    other = xbrl_fact(source_locator="ixbrl:uk-core:Revenue|d-2024-01-01-2024-12-31|GBP|2")
    assert derive_fact_id(other) != derive_fact_id(xbrl_fact())


def test_the_same_number_in_different_decimal_spellings_is_one_fact() -> None:
    assert derive_fact_id(pdf_fact(value=Decimal("1234.000"))) == derive_fact_id(
        pdf_fact(value=Decimal("1234"))
    )


def test_positive_and_negative_zero_are_one_fact() -> None:
    assert derive_fact_id(pdf_fact(value=Decimal("0"))) == derive_fact_id(
        pdf_fact(value=Decimal("-0.0"))
    )


def test_the_payload_holds_identity_and_nothing_else() -> None:
    payload = identity_payload(pdf_fact())
    assert set(payload) == {
        "client_id",
        "engagement_id",
        "entity_id",
        "metric_id",
        "basis",
        "period_start",
        "period_end",
        "instant",
        "value",
        "unit",
        "currency",
        "source_doc_id",
        "source_page",
        "source_locator",
        "quote",
    }
    assert payload["value"] == "1234"
    assert payload["period_start"] == "2024-01-01"
    assert payload["period_end"] == "2024-12-31"
    assert payload["instant"] is None
    assert payload["basis"] == "reported"
    assert payload["quote"] == QUOTE


def test_the_id_is_a_uuid5_that_does_not_move_between_machines() -> None:
    assert str(derive_fact_id(pdf_fact())) == "57d47ac7-3b5c-54dd-b44c-9f52d2a44584"


def make_pdf(path: Path) -> Path:
    pdf = canvas.Canvas(str(path), pagesize=LETTER)
    pdf.drawString(72, 720, LINE_ONE)
    pdf.drawString(72, 700, LINE_TWO)
    pdf.showPage()
    pdf.save()
    return path


@pytest.fixture
def index(tmp_path: Path) -> DocumentIndex:
    path = make_pdf(tmp_path / "report.pdf")
    manifest = ingest_document(
        path, licence_class=LicenceClass.PUBLIC, retrieved_at=NOW, created_by="test"
    )
    return build_index(path, manifest, created_at=NOW)


def proposal(index: DocumentIndex) -> dict[str, object]:
    page = index.page(1)
    start = page.text.index(QUOTE)
    end = start + len(QUOTE)
    boxes = tuple(word.bbox for word in page.words_covering(start, end))
    bbox = BBox(
        x0=min(box.x0 for box in boxes),
        y0=min(box.y0 for box in boxes),
        x1=max(box.x1 for box in boxes),
        y1=max(box.y1 for box in boxes),
    )
    return {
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
        "quote": QUOTE,
        "quote_char_start": start,
        "quote_char_end": end,
        "bbox": bbox,
        "extraction_method": ExtractionMethod.TEXT,
        "extractor_version": "test-0",
        "created_at": NOW,
        "created_by": "tester",
    }


def test_replaying_the_same_extraction_writes_identical_facts(index: DocumentIndex) -> None:
    first_store = MemoryFactStore()
    second_store = MemoryFactStore()
    first = write_fact(
        with_derived_id(Fact.model_validate(proposal(index))),
        index=index,
        store=first_store,
        registry=REGISTRY,
    )
    second = write_fact(
        with_derived_id(Fact.model_validate(proposal(index))),
        index=index,
        store=second_store,
        registry=REGISTRY,
    )
    assert first.fact == second.fact
    assert first.fact.fact_id == second.fact.fact_id
    assert first.fact.value == second.fact.value == Decimal("1234")
    assert first.fact.status is FactStatus.VERIFIED
    assert first.fact.unit is Unit.CURRENCY
    assert derive_fact_id(first.fact) == first.fact.fact_id


def test_replaying_into_the_same_store_is_refused_and_changes_nothing(
    index: DocumentIndex,
) -> None:
    store = MemoryFactStore()
    data = proposal(index)
    write_fact(
        with_derived_id(Fact.model_validate(data)), index=index, store=store, registry=REGISTRY
    )
    before = store.all()
    with pytest.raises(FactWriteRefused, match="already stored"):
        write_fact(
            with_derived_id(Fact.model_validate(data)),
            index=index,
            store=store,
            registry=REGISTRY,
        )
    assert store.all() == before
