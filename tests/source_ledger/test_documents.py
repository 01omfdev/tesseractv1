from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from pypdf import PdfWriter
from reportlab.lib.pagesizes import LETTER
from reportlab.pdfgen import canvas

from cddw.source_ledger.cli import main
from cddw.source_ledger.documents import (
    DEFAULT_TEXT_THRESHOLD,
    DocumentIngestError,
    DocumentManifest,
    LicenceClass,
    LicenceNotAllowed,
    UnsupportedDocumentType,
    hash_file,
    ingest_document,
)

NOW = datetime(2026, 11, 21, 9, 0, tzinfo=UTC)

LONG = (
    "Revenue for the year ended 31 December 2024 was 1,234 million US dollars, "
    "an increase of 12 per cent on the prior year, driven by volume growth in "
    "the industrial segment and favourable foreign exchange movements."
)
SHORT = "Note 3"


def make_pdf(path: Path, pages: list[str | None]) -> Path:
    pdf = canvas.Canvas(str(path), pagesize=LETTER)
    for body in pages:
        if body is not None:
            pdf.drawString(72, 720, body)
        pdf.showPage()
    pdf.save()
    return path


def ingest(
    path: Path,
    *,
    licence_class: LicenceClass = LicenceClass.PUBLIC,
    threshold_chars: int = DEFAULT_TEXT_THRESHOLD,
    source_url: str | None = None,
    language: str | None = None,
) -> DocumentManifest:
    return ingest_document(
        path,
        licence_class=licence_class,
        retrieved_at=NOW,
        created_by="test",
        source_url=source_url,
        language=language,
        threshold_chars=threshold_chars,
    )


def test_hash_matches_hashlib(tmp_path: Path) -> None:
    path = tmp_path / "blob.pdf"
    path.write_bytes(b"%PDF-1.4 fake bytes")
    assert hash_file(path) == (hashlib.sha256(path.read_bytes()).hexdigest(), path.stat().st_size)


def test_empty_file_rejected(tmp_path: Path) -> None:
    path = tmp_path / "empty.pdf"
    path.touch()
    with pytest.raises(DocumentIngestError, match="empty file"):
        hash_file(path)


def test_manifest_fields(tmp_path: Path) -> None:
    path = make_pdf(tmp_path / "a.pdf", [LONG, LONG, None])
    manifest = ingest(path, source_url="https://example.gov/report.pdf", language="en-GB")
    assert manifest.filename == "a.pdf"
    assert manifest.media_type == "application/pdf"
    assert manifest.byte_size == path.stat().st_size
    assert manifest.sha256 == hashlib.sha256(path.read_bytes()).hexdigest()
    assert manifest.licence_class is LicenceClass.PUBLIC
    assert manifest.text_layer.page_count == 3
    assert manifest.text_layer.pages_with_text == 2
    assert manifest.text_layer.threshold_chars == 200
    assert manifest.text_layer.total_chars >= 2 * len(LONG)
    assert manifest.text_layer.coverage() == Decimal(2) / Decimal(3)
    assert manifest.source_url == "https://example.gov/report.pdf"
    assert manifest.language == "en-GB"


def test_short_text_pages_do_not_count(tmp_path: Path) -> None:
    path = make_pdf(tmp_path / "short.pdf", [SHORT, None])
    manifest = ingest(path)
    assert manifest.text_layer.pages_with_text == 0
    assert manifest.text_layer.total_chars == len(SHORT)


def test_threshold_override(tmp_path: Path) -> None:
    path = make_pdf(tmp_path / "short.pdf", [SHORT, None])
    manifest = ingest(path, threshold_chars=2)
    assert manifest.text_layer.pages_with_text == 1


def test_doc_id_is_content_addressed(tmp_path: Path) -> None:
    path = make_pdf(tmp_path / "a.pdf", [LONG])
    first = ingest(path)
    second = ingest(path)
    assert first.doc_id == second.doc_id
    assert first.sha256 == second.sha256

    other = make_pdf(tmp_path / "b.pdf", [LONG, LONG])
    assert ingest(other).doc_id != first.doc_id


def test_doc_id_ignores_filename(tmp_path: Path) -> None:
    original = make_pdf(tmp_path / "a.pdf", [LONG])
    copy = tmp_path / "renamed.pdf"
    copy.write_bytes(original.read_bytes())
    assert ingest(original).doc_id == ingest(copy).doc_id


def test_encrypted_pdf_rejected(tmp_path: Path) -> None:
    path = tmp_path / "locked.pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    writer.encrypt("secret")
    with path.open("wb") as handle:
        writer.write(handle)
    with pytest.raises(DocumentIngestError, match="encrypted"):
        ingest(path)


def test_corrupt_pdf_rejected(tmp_path: Path) -> None:
    path = tmp_path / "broken.pdf"
    path.write_bytes(b"%PDF-1.4\nnot really a pdf")
    with pytest.raises(DocumentIngestError):
        ingest(path)


def test_unsupported_type_rejected(tmp_path: Path) -> None:
    path = tmp_path / "memo.docx"
    path.write_bytes(b"PK\x03\x04")
    with pytest.raises(UnsupportedDocumentType, match="only PDFs and iXBRL/HTML"):
        ingest(path)


def test_html_document_manifest(tmp_path: Path) -> None:
    path = tmp_path / "filing.htm"
    path.write_text("<html><body><p>Revenue 1,234</p></body></html>", encoding="utf-8")
    manifest = ingest(path, source_url="https://www.sec.gov/Archives/edgar/data/1/a.htm")

    assert manifest.media_type == "text/html"
    assert manifest.text_layer is None
    assert manifest.sha256 == hashlib.sha256(path.read_bytes()).hexdigest()
    assert manifest.byte_size == path.stat().st_size
    assert DocumentManifest.model_validate_json(manifest.model_dump_json()) == manifest


def test_html_document_keeps_its_identity_when_renamed(tmp_path: Path) -> None:
    path = tmp_path / "filing.htm"
    path.write_text("<html><body>Revenue 1,234</body></html>", encoding="utf-8")
    copy = tmp_path / "renamed.html"
    copy.write_bytes(path.read_bytes())
    assert ingest(path).doc_id == ingest(copy).doc_id


def test_a_pdf_manifest_needs_text_layer(tmp_path: Path) -> None:
    manifest = ingest(make_pdf(tmp_path / "a.pdf", [LONG]))
    data = manifest.model_dump()
    data["text_layer"] = None
    with pytest.raises(ValueError, match="text-layer"):
        DocumentManifest.model_validate(data)


def test_an_html_manifest_refuses_page_stats(tmp_path: Path) -> None:
    path = tmp_path / "filing.htm"
    path.write_text("<html><body>Revenue 1,234</body></html>", encoding="utf-8")
    data = ingest(path).model_dump(mode="json")
    data["text_layer"] = {
        "page_count": 1,
        "pages_with_text": 1,
        "total_chars": 10,
        "threshold_chars": 200,
    }
    with pytest.raises(ValueError, match="no page text layer"):
        DocumentManifest.model_validate(data)


def test_missing_file_rejected(tmp_path: Path) -> None:
    with pytest.raises(DocumentIngestError, match="file not found"):
        ingest(tmp_path / "absent.pdf")


@pytest.mark.parametrize(
    "licence", [LicenceClass.CLIENT_CONFIDENTIAL, LicenceClass.LICENSED_RESTRICTED]
)
def test_v1_licence_guard(tmp_path: Path, licence: LicenceClass) -> None:
    path = make_pdf(tmp_path / "a.pdf", [LONG])
    with pytest.raises(LicenceNotAllowed):
        ingest(path, licence_class=licence)


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("sha256", "nothex", "sha256"),
        ("source_url", "ftp://example.gov/a.pdf", "source_url"),
        ("language", "english", "language"),
    ],
)
def test_manifest_validators(tmp_path: Path, field: str, value: str, message: str) -> None:
    manifest = ingest(make_pdf(tmp_path / "a.pdf", [LONG]))
    data = manifest.model_dump()
    data[field] = value
    with pytest.raises(ValueError, match=message):
        DocumentManifest.model_validate(data)


def test_manifest_rejects_naive_timestamps(tmp_path: Path) -> None:
    manifest = ingest(make_pdf(tmp_path / "a.pdf", [LONG]))
    data = manifest.model_dump()
    data["retrieved_at"] = datetime(2026, 11, 21, 9, 0)
    with pytest.raises(ValueError, match="timezone-aware"):
        DocumentManifest.model_validate(data)


def test_manifest_roundtrip(tmp_path: Path) -> None:
    manifest = ingest(make_pdf(tmp_path / "a.pdf", [LONG]))
    assert DocumentManifest.model_validate_json(manifest.model_dump_json()) == manifest


def test_cli_prints_manifest(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = make_pdf(tmp_path / "a.pdf", [LONG, None])
    code = main(["ingest", str(path), "--licence", "public", "--created-by", "pytest"])
    assert code == 0
    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert payload["filename"] == "a.pdf"
    assert payload["created_by"] == "pytest"
    assert "coverage" not in payload["text_layer"]
    assert DocumentManifest.model_validate_json(captured.out).sha256 == payload["sha256"]
    assert "text layer 50%" in captured.err


def test_cli_writes_out_file(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = make_pdf(tmp_path / "a.pdf", [LONG])
    out = tmp_path / "manifest.json"
    code = main(["ingest", str(path), "--licence", "public", "--out", str(out)])
    assert code == 0
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()


def test_cli_reports_errors(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "memo.txt"
    path.write_text("x", encoding="utf-8")
    code = main(["ingest", str(path), "--licence", "public"])
    assert code == 2
    assert "only PDFs and iXBRL/HTML" in capsys.readouterr().err
