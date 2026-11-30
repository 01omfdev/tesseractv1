"""P1-20 — the fifty-fact builder refuses a bad page and a changed document.

Offline: synthetic PDFs only, no database and no D2 corpus. Each test is the
negative side of a guard the Workday/Sage builder relies on.
"""

from __future__ import annotations

import runpy
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from uuid import NAMESPACE_URL, UUID, uuid5

import pytest
from reportlab.lib.pagesizes import LETTER
from reportlab.pdfgen import canvas

from cddw.analysis.registry import PeriodType
from cddw.analysis.seed import default_registry
from cddw.source_ledger import LicenceClass, build_index, ingest_document, save_index
from cddw.source_ledger.enums import ExtractionMethod, Unit
from cddw.source_ledger.normalise import normalise_period
from cddw.source_ledger.pdfevidence import page_fact
from cddw.source_ledger.reconcile import TableReconciliation
from cddw.source_ledger.writer import FactWriteRefused, MemoryFactStore, write_fact

ROOT = Path(__file__).resolve().parents[2]
MODULE = runpy.run_path(str(ROOT / "scripts" / "p1_facts_50.py"))
FactsError = MODULE["FactsError"]
NOW = datetime(2026, 11, 24, 6, 0, tzinfo=UTC)
CLIENT = uuid5(NAMESPACE_URL, "cddw:demo:client:integrals")
ENGAGEMENT = uuid5(NAMESPACE_URL, "cddw:demo:engagement:sage-fy2025")
ENTITY = uuid5(NAMESPACE_URL, "cddw:entity:ch:02231246")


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


def proposal(index, *, doc_id: UUID | None = None, page: int = 1):
    registry = default_registry(published_at=NOW)
    return page_fact(
        page=index.page(page),
        doc_id=doc_id if doc_id is not None else index.doc_id,
        quote="Revenue 100",
        metric_id="revenue",
        period=normalise_period("year ended 31 December 2025", period_type=PeriodType.DURATION),
        value=Decimal(100),
        unit=Unit.CURRENCY,
        currency="USD",
        scale=1,
        extraction_method=ExtractionMethod.TABLE,
        extractor_version="test",
        registry_version=registry.version,
        client_id=CLIENT,
        engagement_id=ENGAGEMENT,
        entity_id=ENTITY,
        created_at=NOW,
        created_by="test",
    )


def reconciliation() -> TableReconciliation:
    return TableReconciliation(
        rows=(Decimal(50), Decimal(50)), stated_total=Decimal(100), tolerance=Decimal(0)
    )


def test_a_fact_citing_a_page_outside_the_index_is_refused(tmp_path: Path) -> None:
    path = make_pdf(tmp_path / "report.pdf", ["Revenue 100", "Note 3."])
    index = build_index(path, manifest_for(path), created_at=NOW)
    fact = proposal(index).model_copy(update={"source_page": 3})

    with pytest.raises(FactWriteRefused, match=r"source_page 3 is outside 1\.\.2"):
        write_fact(
            fact,
            index=index,
            store=MemoryFactStore(),
            registry=default_registry(published_at=NOW),
            reconciliation=reconciliation(),
        )


def test_a_fact_citing_another_document_is_refused(tmp_path: Path) -> None:
    path = make_pdf(tmp_path / "report.pdf", ["Revenue 100", "Note 3."])
    index = build_index(path, manifest_for(path), created_at=NOW)
    fact = proposal(index, doc_id=UUID(int=7))

    with pytest.raises(FactWriteRefused, match="fact cites document"):
        write_fact(
            fact,
            index=index,
            store=MemoryFactStore(),
            registry=default_registry(published_at=NOW),
            reconciliation=reconciliation(),
        )


def test_a_changed_document_is_refused_by_hash_before_a_fact_is_built(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    renditions = tmp_path / "renditions"
    manifests = tmp_path / "manifests"
    indices = tmp_path / "indices"
    for directory in (renditions, manifests, indices):
        directory.mkdir()
    path = make_pdf(renditions / "report.pdf", ["Revenue 100", "Note 3."])
    manifest = manifest_for(path)
    (manifests / "report.manifest.json").write_text(manifest.model_dump_json(), encoding="utf-8")
    save_index(build_index(path, manifest, created_at=NOW), indices / f"{manifest.sha256}.json")
    globals_used = MODULE["load_pdf_source"].__globals__
    monkeypatch.setitem(globals_used, "RENDITIONS", renditions)
    monkeypatch.setitem(globals_used, "MANIFESTS", manifests)
    monkeypatch.setitem(globals_used, "INDICES", indices)
    with path.open("ab") as handle:
        handle.write(b"\n")

    with pytest.raises(FactsError, match=r"do not match the manifest"):
        MODULE["load_pdf_source"]("Test", "synthetic", "report.pdf")
