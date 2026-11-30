from __future__ import annotations

import hashlib
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4, uuid5

from cddw.analysis.seed import default_registry
from cddw.competitor_teardown.audit import AuditCode, AuditDefect, audit_matrix
from cddw.competitor_teardown.dimensions import default_dimension_set
from cddw.competitor_teardown.matrix import (
    CompetitorInput,
    CompetitorMatrix,
    build_matrix,
    write_matrix,
)
from cddw.source_ledger.documents import DocumentManifest, LicenceClass, doc_id_for
from cddw.source_ledger.enums import Basis, ExtractionMethod, FactStatus, Unit
from cddw.source_ledger.models import BBox, Fact

NOW = datetime(2026, 11, 21, tzinfo=UTC)
END = date(2026, 7, 31)
START = date(2025, 8, 1)
REGISTRY = default_registry(published_at=NOW)
DIMENSIONS = default_dimension_set(published_at=NOW)
ENTITY = uuid5(UUID(int=0), "audit-entity-1")
CONTENT = b"<html>synthetic filing</html>"


def _document(content: bytes = CONTENT) -> DocumentManifest:
    sha256 = hashlib.sha256(content).hexdigest()
    return DocumentManifest(
        doc_id=doc_id_for(sha256),
        sha256=sha256,
        filename="filing.htm",
        media_type="text/html",
        byte_size=len(content),
        language="en",
        source_url="https://example.com/filing.htm",
        retrieved_at=NOW,
        licence_class=LicenceClass.PUBLIC,
        created_at=NOW,
        created_by="tester",
    )


def _tagged(doc_id: UUID) -> Fact:
    return Fact(
        fact_id=uuid4(),
        client_id=UUID(int=900),
        engagement_id=UUID(int=901),
        entity_id=ENTITY,
        metric_id="revenue",
        registry_version=REGISTRY.version,
        period_start=START,
        period_end=END,
        value=Decimal("100"),
        unit=Unit.CURRENCY,
        scale=1_000_000,
        currency="USD",
        basis=Basis.REPORTED,
        source_doc_id=doc_id,
        source_locator="us-gaap:Revenue|test",
        extraction_method=ExtractionMethod.XBRL,
        extractor_version="test-0",
        verified_locator_resolves=True,
        status=FactStatus.APPROVED,
        created_at=NOW,
        created_by="tester",
    )


def _page(doc_id: UUID) -> Fact:
    quote = "headcount 18600"
    return Fact(
        fact_id=uuid4(),
        client_id=UUID(int=900),
        engagement_id=UUID(int=901),
        entity_id=ENTITY,
        metric_id="headcount",
        registry_version=REGISTRY.version,
        instant=END,
        value=Decimal("18600"),
        unit=Unit.COUNT,
        scale=1,
        basis=Basis.REPORTED,
        source_doc_id=doc_id,
        source_page=7,
        quote=quote,
        quote_char_start=0,
        quote_char_end=len(quote),
        bbox=BBox(x0=1.0, y0=2.0, x1=30.0, y1=12.0),
        extraction_method=ExtractionMethod.TEXT,
        extractor_version="test-0",
        verified_quote_on_page=True,
        verified_bbox_contains=True,
        status=FactStatus.APPROVED,
        created_at=NOW,
        created_by="tester",
    )


def _fixture(tmp_path: Path) -> tuple[CompetitorMatrix, Path, DocumentManifest, Path, Fact, Fact]:
    doc = _document()
    file = tmp_path / "filing.htm"
    file.write_bytes(CONTENT)
    revenue = _tagged(doc.doc_id)
    headcount = _page(doc.doc_id)
    matrix = build_matrix(
        (CompetitorInput(ENTITY, "Company 1", (revenue, headcount)),),
        dimension_set=DIMENSIONS,
        registry=REGISTRY,
        documents=[doc],
        built_at=NOW,
    )
    path = tmp_path / "matrix.xlsx"
    write_matrix(matrix, path)
    return matrix, path, doc, file, revenue, headcount


def _codes(defects: tuple[AuditDefect, ...]) -> set[AuditCode]:
    return {defect.code for defect in defects}


def test_a_written_matrix_audits_clean(tmp_path: Path) -> None:
    matrix, path, doc, file, revenue, headcount = _fixture(tmp_path)
    defects = audit_matrix(
        path, matrix, ledger=[revenue, headcount], documents=[doc], files={doc.doc_id: file}
    )
    assert defects == ()


def test_files_may_be_omitted_and_only_the_ledger_is_checked(tmp_path: Path) -> None:
    matrix, path, doc, _file, revenue, headcount = _fixture(tmp_path)
    assert audit_matrix(path, matrix, ledger=[revenue, headcount], documents=[doc]) == ()


def test_a_missing_fact_is_named(tmp_path: Path) -> None:
    matrix, path, doc, _file, _revenue, headcount = _fixture(tmp_path)
    defects = audit_matrix(path, matrix, ledger=[headcount], documents=[doc])
    assert _codes(defects) == {AuditCode.FACT_MISSING}
    assert {defect.where for defect in defects} == {"Company 1/revenue"}


def test_an_unapproved_fact_is_named(tmp_path: Path) -> None:
    matrix, path, doc, _file, revenue, headcount = _fixture(tmp_path)
    proposed = revenue.model_copy(update={"status": FactStatus.PROPOSED})
    defects = audit_matrix(path, matrix, ledger=[proposed, headcount], documents=[doc])
    assert AuditCode.FACT_NOT_APPROVED in _codes(defects)


def test_a_changed_value_is_named(tmp_path: Path) -> None:
    matrix, path, doc, _file, revenue, headcount = _fixture(tmp_path)
    changed = revenue.model_copy(update={"value": Decimal("101")})
    defects = audit_matrix(path, matrix, ledger=[changed, headcount], documents=[doc])
    assert AuditCode.FACT_VALUE_MISMATCH in _codes(defects)


def test_a_fact_from_another_competitor_is_named(tmp_path: Path) -> None:
    matrix, path, doc, _file, revenue, headcount = _fixture(tmp_path)
    foreign = revenue.model_copy(update={"entity_id": uuid5(UUID(int=0), "someone-else")})
    defects = audit_matrix(path, matrix, ledger=[foreign, headcount], documents=[doc])
    assert AuditCode.FACT_FOREIGN in _codes(defects)


def test_a_missing_document_is_named(tmp_path: Path) -> None:
    matrix, path, _doc, _file, revenue, headcount = _fixture(tmp_path)
    defects = audit_matrix(path, matrix, ledger=[revenue, headcount], documents=[])
    assert _codes(defects) == {AuditCode.DOCUMENT_MISSING}


def test_a_changed_manifest_url_is_named(tmp_path: Path) -> None:
    matrix, path, doc, _file, revenue, headcount = _fixture(tmp_path)
    moved = doc.model_copy(update={"source_url": "https://example.com/elsewhere.pdf"})
    defects = audit_matrix(path, matrix, ledger=[revenue, headcount], documents=[moved])
    assert AuditCode.DOCUMENT_MISMATCH in _codes(defects)


def test_a_changed_file_is_named(tmp_path: Path) -> None:
    matrix, path, doc, file, revenue, headcount = _fixture(tmp_path)
    file.write_bytes(b"%PDF-1.4 rewritten")
    defects = audit_matrix(
        path, matrix, ledger=[revenue, headcount], documents=[doc], files={doc.doc_id: file}
    )
    assert AuditCode.DOCUMENT_HASH_MISMATCH in _codes(defects)


def test_a_supplied_document_without_its_file_is_named(tmp_path: Path) -> None:
    matrix, path, doc, _file, revenue, headcount = _fixture(tmp_path)
    defects = audit_matrix(
        path,
        matrix,
        ledger=[revenue, headcount],
        documents=[doc],
        files={doc.doc_id: tmp_path / "gone.pdf"},
    )
    assert _codes(defects) == {AuditCode.DOCUMENT_FILE_MISSING}


def test_a_page_fact_without_its_checks_is_named(tmp_path: Path) -> None:
    matrix, path, doc, _file, revenue, headcount = _fixture(tmp_path)
    unchecked = headcount.model_copy(update={"verified_quote_on_page": None})
    defects = audit_matrix(path, matrix, ledger=[revenue, unchecked], documents=[doc])
    assert AuditCode.EVIDENCE_UNVERIFIED in _codes(defects)


def test_an_xbrl_fact_without_a_verified_locator_is_named(tmp_path: Path) -> None:
    matrix, path, doc, _file, revenue, headcount = _fixture(tmp_path)
    unchecked = revenue.model_copy(update={"verified_locator_resolves": None})
    defects = audit_matrix(path, matrix, ledger=[unchecked, headcount], documents=[doc])
    assert AuditCode.EVIDENCE_UNVERIFIED in _codes(defects)


def test_a_tampered_workbook_is_named(tmp_path: Path) -> None:
    from openpyxl import load_workbook

    matrix, path, doc, _file, revenue, headcount = _fixture(tmp_path)
    wb = load_workbook(path)
    wb["Matrix"]["B2"].value = 1
    wb.save(path)
    defects = audit_matrix(path, matrix, ledger=[revenue, headcount], documents=[doc])
    assert AuditCode.WORKBOOK_MISMATCH in _codes(defects)
