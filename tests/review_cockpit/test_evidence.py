from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from uuid import UUID

import pytest
from pydantic import ValidationError
from reportlab.lib.pagesizes import LETTER
from reportlab.pdfgen import canvas

from cddw.review_cockpit import EvidencePane, Highlight, PaneStatus, evidence_pane
from cddw.source_ledger import (
    Basis,
    BBox,
    DocumentManifest,
    ExtractionMethod,
    Fact,
    LicenceClass,
    Unit,
)
from cddw.source_ledger.documents import ingest_document
from cddw.source_ledger.index import PageIndex, build_index

NOW = datetime(2026, 11, 21, 9, 0, tzinfo=UTC)
TEXT = "Revenue for the year ended 31 December 2024"


def make_pdf(path: Path, text: str = TEXT) -> None:
    pdf = canvas.Canvas(str(path), pagesize=LETTER)
    pdf.drawString(72, 720, text)
    pdf.showPage()
    pdf.save()


def pdf_fact(
    manifest: DocumentManifest,
    page: PageIndex,
    *,
    quote: str = "Revenue",
    start: int = 0,
    end: int = 7,
    **overrides: object,
) -> Fact:
    boxes = [word.bbox for word in page.words_covering(start, end)] if end <= len(page.text) else []
    if boxes:
        bbox = BBox(
            x0=min(box.x0 for box in boxes),
            y0=min(box.y0 for box in boxes),
            x1=max(box.x1 for box in boxes),
            y1=max(box.y1 for box in boxes),
        )
    else:
        bbox = page.words[0].bbox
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
        "scale": 1,
        "currency": "USD",
        "basis": Basis.REPORTED,
        "source_doc_id": manifest.doc_id,
        "source_page": page.page_number,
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


def xbrl_fact(manifest: DocumentManifest) -> Fact:
    data: dict[str, object] = {
        "fact_id": UUID(int=102),
        "client_id": UUID(int=2),
        "engagement_id": UUID(int=3),
        "entity_id": UUID(int=4),
        "metric_id": "revenue",
        "registry_version": 1,
        "period_start": date(2024, 1, 1),
        "period_end": date(2024, 12, 31),
        "value": Decimal("1234"),
        "unit": Unit.CURRENCY,
        "scale": 1,
        "currency": "USD",
        "basis": Basis.REPORTED,
        "source_doc_id": manifest.doc_id,
        "source_locator": "ixbrl:test:Revenue|2024|USD",
        "extraction_method": ExtractionMethod.XBRL,
        "extractor_version": "test-0",
        "created_at": NOW,
        "created_by": "tester",
    }
    return Fact.model_validate(data)


class Sample:
    def __init__(self, path: Path) -> None:
        make_pdf(path)
        self.path = path
        self.manifest = ingest_document(
            path, licence_class=LicenceClass.PUBLIC, retrieved_at=NOW, created_by="tester"
        )
        self.page = build_index(path, self.manifest).page(1)
        self.fact = pdf_fact(self.manifest, self.page)


@pytest.fixture
def sample(tmp_path: Path) -> Sample:
    return Sample(tmp_path / "report.pdf")


def test_the_pane_shows_the_page_and_the_quote(sample: Sample) -> None:
    pane = evidence_pane(sample.fact, sample.manifest, sample.path)
    assert pane.status is PaneStatus.SHOWN
    assert pane.page == 1
    assert pane.image_url == f"/evidence/{sample.fact.fact_id}/page.png"
    assert pane.page_width == pytest.approx(612)
    assert pane.page_height == pytest.approx(792)
    assert pane.bbox is not None
    assert pane.bbox.left == pytest.approx(72 / 612, abs=1e-5)
    assert len(pane.quote_highlights) == 1
    assert pane.quote_highlights[0].top == pytest.approx(pane.bbox.top, abs=1e-4)


def test_a_two_word_quote_is_one_line(sample: Sample) -> None:
    fact = pdf_fact(sample.manifest, sample.page, quote="Revenue for", start=0, end=11)
    pane = evidence_pane(fact, sample.manifest, sample.path)
    single = evidence_pane(sample.fact, sample.manifest, sample.path)
    assert len(pane.quote_highlights) == 1
    assert pane.quote_highlights[0].width > single.quote_highlights[0].width


def test_the_pane_carries_the_verification_state(sample: Sample) -> None:
    fact = pdf_fact(
        sample.manifest,
        sample.page,
        verified_quote_on_page=True,
        verified_bbox_contains=True,
    )
    pane = evidence_pane(fact, sample.manifest, sample.path)
    assert pane.quote_verified is True
    assert pane.bbox_verified is True


def test_an_xbrl_fact_names_its_locator_instead_of_a_page(sample: Sample) -> None:
    pane = evidence_pane(xbrl_fact(sample.manifest), sample.manifest, sample.path)
    assert pane.status is PaneStatus.NO_PAGE
    assert "ixbrl:test:Revenue" in pane.detail
    assert pane.image_url is None
    assert pane.page is None


def test_a_missing_manifest_is_stated(sample: Sample) -> None:
    pane = evidence_pane(sample.fact, None, sample.path)
    assert pane.status is PaneStatus.UNAVAILABLE
    assert "has no manifest" in pane.detail
    assert pane.page == 1


def test_an_unserved_document_is_stated(sample: Sample) -> None:
    pane = evidence_pane(sample.fact, sample.manifest, None)
    assert pane.status is PaneStatus.UNAVAILABLE
    assert "is not served" in pane.detail


def test_a_changed_file_is_not_rendered(sample: Sample) -> None:
    replacement = sample.path.with_name("replacement.pdf")
    make_pdf(replacement, "A different report")
    sample.path.write_bytes(replacement.read_bytes())
    pane = evidence_pane(sample.fact, sample.manifest, sample.path)
    assert pane.status is PaneStatus.UNAVAILABLE
    assert "changed" in pane.detail


def test_a_page_outside_the_document_is_stated(sample: Sample) -> None:
    fact = pdf_fact(sample.manifest, sample.page, source_page=2)
    pane = evidence_pane(fact, sample.manifest, sample.path)
    assert pane.status is PaneStatus.UNAVAILABLE
    assert "outside 1..1" in pane.detail


def test_a_bbox_past_the_page_edge_is_clamped(sample: Sample) -> None:
    boxes = [word.bbox for word in sample.page.words_covering(0, 7)]
    wide = BBox(
        x0=boxes[0].x0,
        y0=boxes[0].y0,
        x1=sample.page.width + 50,
        y1=boxes[0].y1,
    )
    fact = pdf_fact(sample.manifest, sample.page, bbox=wide)
    pane = evidence_pane(fact, sample.manifest, sample.path)
    assert pane.bbox is not None
    assert pane.bbox.left + pane.bbox.width == pytest.approx(1.0)


def test_a_bbox_outside_the_page_is_not_drawn(sample: Sample) -> None:
    outside = BBox(x0=sample.page.width + 10, y0=10, x1=sample.page.width + 50, y1=30)
    fact = pdf_fact(sample.manifest, sample.page, bbox=outside)
    pane = evidence_pane(fact, sample.manifest, sample.path)
    assert pane.status is PaneStatus.SHOWN
    assert pane.bbox is None
    assert len(pane.quote_highlights) == 1


def test_a_quote_not_on_the_page_still_shows_the_page(sample: Sample) -> None:
    fact = pdf_fact(sample.manifest, sample.page, quote="zzzzz", start=9999, end=10004)
    pane = evidence_pane(fact, sample.manifest, sample.path)
    assert pane.status is PaneStatus.SHOWN
    assert pane.quote_highlights == ()
    assert pane.bbox is not None


def test_the_pane_is_deterministic(sample: Sample) -> None:
    once = evidence_pane(sample.fact, sample.manifest, sample.path)
    twice = evidence_pane(sample.fact, sample.manifest, sample.path)
    assert once == twice


@pytest.mark.parametrize(
    "payload",
    [
        {"left": -0.1, "top": 0, "width": 0.1, "height": 0.1},
        {"left": 0, "top": -0.1, "width": 0.1, "height": 0.1},
        {"left": 0, "top": 0, "width": 0, "height": 0.1},
        {"left": 0.8, "top": 0, "width": 0.3, "height": 0.1},
        {"left": 0, "top": 0.8, "width": 0.1, "height": 0.3},
    ],
)
def test_a_highlight_outside_the_page_is_refused(payload: dict[str, float]) -> None:
    with pytest.raises(ValidationError):
        Highlight.model_validate(payload)


def shown(sample: Sample) -> EvidencePane:
    return evidence_pane(sample.fact, sample.manifest, sample.path)


def test_a_shown_pane_needs_its_page(sample: Sample) -> None:
    payload = shown(sample).model_dump()
    payload["image_url"] = None
    with pytest.raises(ValidationError, match="needs a page"):
        EvidencePane.model_validate(payload)


def test_a_hidden_pane_carries_no_image(sample: Sample) -> None:
    pane = evidence_pane(sample.fact, None, sample.path)
    payload = pane.model_dump()
    payload["image_url"] = f"/evidence/{sample.fact.fact_id}/page.png"
    with pytest.raises(ValidationError, match="carries no image"):
        EvidencePane.model_validate(payload)


def test_a_forged_image_url_is_refused(sample: Sample) -> None:
    payload = shown(sample).model_dump()
    payload["image_url"] = "/evidence/someone-else/page.png"
    with pytest.raises(ValidationError, match="does not match the fact"):
        EvidencePane.model_validate(payload)


def test_a_multiline_detail_is_refused(sample: Sample) -> None:
    payload = shown(sample).model_dump()
    payload["detail"] = "page 1\nsecond line"
    with pytest.raises(ValidationError, match="single line"):
        EvidencePane.model_validate(payload)


def test_the_pane_is_frozen_and_closed(sample: Sample) -> None:
    pane = shown(sample)
    with pytest.raises(ValidationError):
        pane.status = PaneStatus.NO_PAGE  # type: ignore[misc]
    payload = pane.model_dump()
    payload["confidence"] = "0.9"
    with pytest.raises(ValidationError):
        EvidencePane.model_validate(payload)
