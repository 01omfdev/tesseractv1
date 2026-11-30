from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from reportlab.lib.pagesizes import LETTER
from reportlab.pdfgen import canvas

from cddw.review_cockpit.api import EvidenceSources, Request, Response, handle_request
from cddw.source_ledger import Basis, ExtractionMethod, Fact, LicenceClass, Unit
from cddw.source_ledger.documents import ingest_document
from cddw.source_ledger.index import build_index

NOW = datetime(2026, 11, 21, 9, 0, tzinfo=UTC)
PNG = b"\x89PNG\r\n\x1a\n"


def make_pdf(path: Path) -> None:
    pdf = canvas.Canvas(str(path), pagesize=LETTER)
    pdf.drawString(72, 720, "Revenue for the year ended 31 December 2024")
    pdf.showPage()
    pdf.save()


def fact_data(doc_id: UUID) -> dict[str, object]:
    return {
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
        "source_doc_id": doc_id,
        "extractor_version": "test-0",
        "created_at": NOW,
        "created_by": "tester",
    }


class Source:
    def __init__(self, tmp_path: Path) -> None:
        path = tmp_path / "report.pdf"
        make_pdf(path)
        manifest = ingest_document(
            path, licence_class=LicenceClass.PUBLIC, retrieved_at=NOW, created_by="tester"
        )
        page = build_index(path, manifest).page(1)
        (word,) = page.words_covering(0, 7)

        pdf_data = fact_data(manifest.doc_id)
        pdf_data.update(
            {
                "fact_id": UUID(int=101),
                "source_page": 1,
                "quote": "Revenue",
                "quote_char_start": 0,
                "quote_char_end": 7,
                "bbox": word.bbox,
                "extraction_method": ExtractionMethod.TEXT,
            }
        )
        self.pdf_fact = Fact.model_validate(pdf_data)

        xbrl_data = fact_data(manifest.doc_id)
        xbrl_data.update(
            {
                "fact_id": UUID(int=102),
                "source_locator": "ixbrl:test:Revenue|2024|USD",
                "extraction_method": ExtractionMethod.XBRL,
            }
        )
        self.xbrl_fact = Fact.model_validate(xbrl_data)

        self.sources = EvidenceSources(
            facts={self.pdf_fact.fact_id: self.pdf_fact, self.xbrl_fact.fact_id: self.xbrl_fact},
            documents={manifest.doc_id: path},
            manifests={manifest.doc_id: manifest},
        )


@pytest.fixture
def source(tmp_path: Path) -> Source:
    return Source(tmp_path)


def get(target: str, sources: EvidenceSources | None) -> Response:
    return handle_request(Request("GET", target), (), sources)


def test_the_pane_is_served_as_json(source: Source) -> None:
    response = get(f"/evidence/{source.pdf_fact.fact_id}", source.sources)
    assert response.status == 200
    assert isinstance(response.body, dict)
    pane = response.body["pane"]
    assert pane["status"] == "shown"
    assert pane["page"] == 1
    assert pane["image_url"] == f"/evidence/{source.pdf_fact.fact_id}/page.png"
    assert pane["quote"] == "Revenue"
    assert len(pane["quote_highlights"]) == 1


def test_the_page_image_is_png(source: Source) -> None:
    response = get(f"/evidence/{source.pdf_fact.fact_id}/page.png", source.sources)
    assert response.status == 200
    assert response.content_type == "image/png"
    assert isinstance(response.body, bytes)
    assert response.body.startswith(PNG)


def test_an_xbrl_fact_has_no_page_image(source: Source) -> None:
    pane = get(f"/evidence/{source.xbrl_fact.fact_id}", source.sources).body["pane"]
    assert pane["status"] == "no_page"
    response = get(f"/evidence/{source.xbrl_fact.fact_id}/page.png", source.sources)
    assert response.status == 404
    assert "ixbrl" in response.body["error"]


def test_an_unknown_fact_is_not_found(source: Source) -> None:
    assert get(f"/evidence/{uuid4()}", source.sources).status == 404


def test_a_malformed_fact_id_is_a_bad_request(source: Source) -> None:
    assert get("/evidence/not-a-uuid", source.sources).status == 400


def test_without_an_evidence_source_the_route_is_not_found(source: Source) -> None:
    response = get(f"/evidence/{source.pdf_fact.fact_id}", None)
    assert response.status == 404
    assert "no evidence source" in response.body["error"]


def test_a_trailing_slash_is_tolerated(source: Source) -> None:
    assert (
        get(f"/evidence/{source.pdf_fact.fact_id}/", source.sources).body
        == get(f"/evidence/{source.pdf_fact.fact_id}", source.sources).body
    )
