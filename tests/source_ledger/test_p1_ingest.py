"""P1-19 — the page-addressable ingest refuses a changed file and a missing page.

Offline: synthetic PDFs only, no database and no D2 corpus. Each test is the
negative side of a guard the ingest script relies on.
"""

from __future__ import annotations

import runpy
from datetime import UTC, datetime
from pathlib import Path

import pytest
from reportlab.lib.pagesizes import LETTER
from reportlab.pdfgen import canvas

from cddw.source_ledger import LicenceClass, build_index, ingest_document
from cddw.source_ledger.index import IndexIntegrityError

ROOT = Path(__file__).resolve().parents[2]
_INGEST = runpy.run_path(str(ROOT / "scripts" / "p1_ingest.py"))
IngestError = _INGEST["IngestError"]
check_citation = _INGEST["check_citation"]

NOW = datetime(2026, 11, 23, 12, 0, tzinfo=UTC)


def make_pdf(path: Path, pages: list[str]) -> Path:
    pdf = canvas.Canvas(str(path), pagesize=LETTER)
    for body in pages:
        pdf.drawString(72, 720, body)
        pdf.showPage()
    pdf.save()
    return path


def manifest_for(path: Path):
    return ingest_document(
        path,
        licence_class=LicenceClass.PUBLIC,
        retrieved_at=NOW,
        created_by="test",
        created_at=NOW,
    )


def test_a_changed_file_is_refused_by_name(tmp_path: Path) -> None:
    path = make_pdf(tmp_path / "report.pdf", ["Revenue was 1,234 million.", "Note 3."])
    manifest = manifest_for(path)
    with path.open("ab") as handle:
        handle.write(b"\n")

    with pytest.raises(IndexIntegrityError) as caught:
        build_index(path, manifest, created_at=NOW)

    message = str(caught.value)
    assert "report.pdf" in message
    assert "sha256 does not match the manifest; the file changed" in message


def test_a_page_outside_the_box_index_is_refused(tmp_path: Path) -> None:
    path = make_pdf(tmp_path / "report.pdf", ["Revenue was 1,234 million.", "Note 3."])
    index = build_index(path, manifest_for(path), created_at=NOW)

    check_citation(index, 2)
    with pytest.raises(IngestError, match=r"page 3 is outside the box index 1\.\.2"):
        check_citation(index, 3)
    with pytest.raises(KeyError, match=r"page 3 is outside 1\.\.2"):
        index.page(3)
