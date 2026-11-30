from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from reportlab.lib.pagesizes import LETTER
from reportlab.pdfgen import canvas

from cddw.source_ledger import (
    Basis,
    BBox,
    Check,
    DocumentIndex,
    ExtractionMethod,
    Fact,
    Unit,
    VerificationNotApplicable,
    build_index,
    ingest_document,
    verify_fact,
)
from cddw.source_ledger.documents import LicenceClass
from cddw.source_ledger.index import normalise_whitespace

NOW = datetime(2026, 11, 21, 9, 0, tzinfo=UTC)
LINE_ONE = "Revenue for the year"
LINE_TWO = "ended 31 December 2024 at 1,234 million dollars."
PAGE_TEXT = f"{LINE_ONE} {LINE_TWO}"


def make_pdf(path: Path, lines_per_page: list[list[str]]) -> Path:
    pdf = canvas.Canvas(str(path), pagesize=LETTER)
    for lines in lines_per_page:
        y = 720
        for line in lines:
            pdf.drawString(72, y, line)
            y -= 20
        pdf.showPage()
    pdf.save()
    return path


def union(boxes: tuple[BBox, ...]) -> BBox:
    return BBox(
        x0=min(box.x0 for box in boxes),
        y0=min(box.y0 for box in boxes),
        x1=max(box.x1 for box in boxes),
        y1=max(box.y1 for box in boxes),
    )


@pytest.fixture
def index(tmp_path: Path) -> DocumentIndex:
    path = make_pdf(
        tmp_path / "report.pdf",
        [[LINE_ONE, LINE_TWO], ["Gross margin was 42 per cent."]],
    )
    manifest = ingest_document(
        path, licence_class=LicenceClass.PUBLIC, retrieved_at=NOW, created_by="test"
    )
    return build_index(path, manifest, created_at=NOW)


def make_fact(
    index: DocumentIndex,
    quote: str,
    *,
    page: int = 1,
    spans: tuple[int, int] | None = None,
    bbox: BBox | None = None,
    doc_id: UUID | None = None,
    **overrides: object,
) -> Fact:
    target = index.page(page) if 1 <= page <= index.page_count else None
    if spans is None:
        if target is None:
            raise ValueError("spans are required when the page is outside the index")
        start = target.text.index(quote)
        spans = (start, start + len(quote))
    start, end = spans
    if bbox is None:
        if target is None:
            raise ValueError("bbox is required when the page is outside the index")
        bbox = union(tuple(word.bbox for word in target.words_covering(start, end)))
    data: dict[str, object] = {
        "fact_id": UUID(int=101),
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
        "source_doc_id": doc_id or index.doc_id,
        "source_page": page,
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


def test_page_text_is_whitespace_normalised(index: DocumentIndex) -> None:
    assert index.page(1).text == PAGE_TEXT
    assert "\n" not in index.page(1).text
    assert normalise_whitespace("a\n\t b   c ") == "a b c"


def test_clean_fact_passes(index: DocumentIndex) -> None:
    fact = make_fact(index, "1,234 million")
    result = verify_fact(fact, index)
    assert result.passed
    assert result.defects == ()
    assert result.quote_span == (
        PAGE_TEXT.index("1,234 million"),
        PAGE_TEXT.index("1,234 million") + len("1,234 million"),
    )
    assert result.first_word is not None and result.first_word.text == "1,234"
    assert result.last_word is not None and result.last_word.text == "million"


def test_quote_spanning_a_line_break(index: DocumentIndex) -> None:
    fact = make_fact(index, "year ended")
    assert verify_fact(fact, index).passed


def test_quote_must_be_case_sensitive(index: DocumentIndex) -> None:
    start = PAGE_TEXT.index("Revenue")
    fact = make_fact(index, "revenue", spans=(start, start + len("revenue")))
    result = verify_fact(fact, index)
    assert not result.quote_on_page
    assert [d.check for d in result.defects] == [Check.QUOTE_ON_PAGE, Check.BBOX_CONTAINS]
    assert "not found" in result.defects[0].detail


def test_mislocated_quote_is_a_defect(index: DocumentIndex) -> None:
    start = PAGE_TEXT.index("1,234 million")
    fact = make_fact(index, "1,234 million", spans=(0, len("1,234 million")))
    result = verify_fact(fact, index)
    assert not result.passed
    assert result.defects[0].check is Check.QUOTE_ON_PAGE
    assert "occurs at" in result.defects[0].detail
    assert str(start) in result.defects[0].detail


def test_repeated_quote_uses_the_claimed_occurrence(tmp_path: Path) -> None:
    path = make_pdf(tmp_path / "repeat.pdf", [["alpha beta alpha beta"]])
    manifest = ingest_document(
        path, licence_class=LicenceClass.PUBLIC, retrieved_at=NOW, created_by="test"
    )
    index = build_index(path, manifest, created_at=NOW)
    page = index.page(1)
    second = page.text.index("alpha", page.text.index("alpha") + 1)
    fact = make_fact(index, "alpha", spans=(second, second + len("alpha")))
    result = verify_fact(fact, index)
    assert result.passed
    assert result.quote_span == (second, second + len("alpha"))


def test_bbox_must_contain_last_token(index: DocumentIndex) -> None:
    page = index.page(1)
    start = page.text.index("1,234 million")
    first_boxes = page.words_covering(start, start + len("1,234"))
    narrow = union(tuple(word.bbox for word in first_boxes))
    fact = make_fact(index, "1,234 million", bbox=narrow)
    result = verify_fact(fact, index)
    assert result.quote_on_page
    assert not result.bbox_contains
    assert result.defects[0].check is Check.BBOX_CONTAINS
    assert "million" in result.defects[0].detail


def test_bbox_boundary_equality_passes(index: DocumentIndex) -> None:
    page = index.page(1)
    start = page.text.index("1,234 million")
    boxes = page.words_covering(start, start + len("1,234 million"))
    exact = BBox(
        x0=boxes[0].bbox.x0,
        y0=min(box.bbox.y0 for box in boxes),
        x1=boxes[-1].bbox.x1,
        y1=max(box.bbox.y1 for box in boxes),
    )
    tight = make_fact(index, "1,234 million", bbox=exact)
    assert verify_fact(tight, index).passed


def test_wrong_document_fails_both_checks(index: DocumentIndex) -> None:
    fact = make_fact(index, "1,234", doc_id=uuid4())
    result = verify_fact(fact, index)
    assert not result.quote_on_page and not result.bbox_contains
    assert {defect.check for defect in result.defects} == {
        Check.QUOTE_ON_PAGE,
        Check.BBOX_CONTAINS,
    }
    assert "another document" in result.defects[1].detail


def test_page_out_of_range_fails_both_checks(index: DocumentIndex) -> None:
    fact = make_fact(
        index, "Revenue", page=9, spans=(0, 7), bbox=BBox(x0=0, y0=0, x1=1000, y1=1000)
    )
    result = verify_fact(fact, index)
    assert not result.passed
    assert {defect.check for defect in result.defects} == {
        Check.QUOTE_ON_PAGE,
        Check.BBOX_CONTAINS,
    }


def test_defect_names_fact_document_page_and_check(index: DocumentIndex) -> None:
    fact = make_fact(index, "revenue", spans=(0, len("revenue")))
    result = verify_fact(fact, index)
    defect = result.defects[0]
    assert defect.fact_id == fact.fact_id
    assert defect.doc_id == index.doc_id
    assert defect.source_page == 1
    assert defect.check is Check.QUOTE_ON_PAGE
    assert defect.detail


def test_xbrl_fact_is_not_page_verified(index: DocumentIndex) -> None:
    data = {
        "fact_id": UUID(int=7),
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
        "source_locator": "us-gaap:Revenues|c-2024|USD|0000000000-24-000001",
        "extraction_method": ExtractionMethod.XBRL,
        "extractor_version": "test-0",
        "created_at": NOW,
        "created_by": "tester",
    }
    fact = Fact.model_validate(data)
    with pytest.raises(VerificationNotApplicable):
        verify_fact(fact, index)
