"""P1-22 — the phase report counts evidence and fails on a regression.

Offline: synthetic facts and a synthetic index, no database. The live numbers
are produced by ``scripts/p1_phase_report.py``; these tests pin the counting
rules and the non-zero exit when a metric drops.
"""

from __future__ import annotations

import runpy
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from uuid import NAMESPACE_URL, UUID, uuid5

import pytest
from reportlab.lib.pagesizes import LETTER
from reportlab.pdfgen import canvas

from cddw.analysis.registry import PeriodType
from cddw.source_ledger.documents import LicenceClass, ingest_document
from cddw.source_ledger.enums import Basis, ExtractionMethod, FactStatus, Unit
from cddw.source_ledger.index import build_index
from cddw.source_ledger.models import Fact
from cddw.source_ledger.normalise import normalise_period
from cddw.source_ledger.pdfevidence import page_fact

ROOT = Path(__file__).resolve().parents[2]
MODULE = runpy.run_path(str(ROOT / "scripts" / "p1_phase_report.py"))
measure = MODULE["measure"]
metric_regressions = MODULE["metric_regressions"]
provenance_complete = MODULE["provenance_complete"]
main = MODULE["main"]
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


def source_index(tmp_path: Path):
    path = make_pdf(tmp_path / "report.pdf", ["Revenue 100", "Note 3."])
    manifest = ingest_document(
        path,
        licence_class=LicenceClass.PUBLIC,
        retrieved_at=NOW,
        created_by="test",
        created_at=NOW,
    )
    return manifest, build_index(path, manifest, created_at=NOW)


def approved_page_fact(index) -> Fact:
    fact = page_fact(
        page=index.page(1),
        doc_id=index.doc_id,
        quote="Revenue 100",
        metric_id="revenue",
        period=normalise_period("year ended 31 December 2025", period_type=PeriodType.DURATION),
        value=Decimal(100),
        unit=Unit.CURRENCY,
        currency="USD",
        scale=1,
        extraction_method=ExtractionMethod.TEXT,
        extractor_version="test",
        registry_version=1,
        client_id=CLIENT,
        engagement_id=ENGAGEMENT,
        entity_id=ENTITY,
        created_at=NOW,
        created_by="test",
    )
    return fact.model_copy(
        update={
            "verified_quote_on_page": True,
            "verified_bbox_contains": True,
            "status": FactStatus.APPROVED,
        }
    )


def approved_xbrl_fact(resolved: bool = True) -> Fact:
    return Fact(
        fact_id=UUID(int=11),
        client_id=CLIENT,
        engagement_id=ENGAGEMENT,
        entity_id=ENTITY,
        metric_id="revenue",
        registry_version=1,
        period_start=date(2024, 1, 1),
        period_end=date(2024, 12, 31),
        value=Decimal(100),
        unit=Unit.CURRENCY,
        scale=1,
        currency="USD",
        basis=Basis.REPORTED,
        source_doc_id=UUID(int=12),
        source_locator="ixbrl:us-gaap:Revenue|d-2024-01-01-2024-12-31|USD|1",
        extraction_method=ExtractionMethod.XBRL,
        extractor_version="test",
        verified_locator_resolves=resolved,
        status=FactStatus.APPROVED if resolved else FactStatus.PROPOSED,
        created_at=NOW,
        created_by="test",
    )


def test_an_xbrl_fact_counts_by_its_resolved_locator() -> None:
    fact = approved_xbrl_fact()
    assert provenance_complete(fact)

    report = measure((fact,), {})
    assert report.m1.numerator == 1
    assert report.m1.denominator == 1
    assert report.m2.denominator == 0


def test_a_shifted_quote_fails_m2_and_exits_non_zero(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _manifest, index = source_index(tmp_path)
    clean = approved_page_fact(index)
    shifted = clean.model_copy(
        update={
            "quote_char_start": clean.quote_char_start + 1,
            "quote_char_end": clean.quote_char_end + 1,
        }
    )

    report = measure((shifted,), {index.doc_id: index})
    assert report.m1.numerator == 1
    assert report.m2.numerator == 0
    assert any(problem.startswith("M2:") for problem in metric_regressions(report))

    globals_used = main.__globals__
    monkeypatch.setitem(globals_used, "PgFactStore", lambda: _FakeStore((shifted,)))
    monkeypatch.setitem(globals_used, "load_indices", lambda: {index.doc_id: index})
    monkeypatch.setitem(globals_used, "document_labels", lambda: {})
    monkeypatch.setitem(globals_used, "EXPECTED_APPROVED", 1)
    monkeypatch.setitem(globals_used, "EXPECTED_PAGE", 1)
    monkeypatch.setitem(globals_used, "EXPECTED_XBRL", 0)

    out = tmp_path / "p1.md"
    assert main(["--out", str(out)]) == 1
    assert "## Regressions" in out.read_text(encoding="utf-8")


def test_a_clean_page_fact_passes_all_three_and_exits_zero(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _manifest, index = source_index(tmp_path)
    clean = approved_page_fact(index)

    report = measure((clean,), {index.doc_id: index})
    assert (report.m1.numerator, report.m2.numerator, report.m3.numerator) == (1, 1, 1)
    assert metric_regressions(report) == ()

    globals_used = main.__globals__
    monkeypatch.setitem(globals_used, "PgFactStore", lambda: _FakeStore((clean,)))
    monkeypatch.setitem(globals_used, "load_indices", lambda: {index.doc_id: index})
    monkeypatch.setitem(globals_used, "document_labels", lambda: {})
    monkeypatch.setitem(globals_used, "EXPECTED_APPROVED", 1)
    monkeypatch.setitem(globals_used, "EXPECTED_PAGE", 1)
    monkeypatch.setitem(globals_used, "EXPECTED_XBRL", 0)

    out = tmp_path / "p1.md"
    assert main(["--out", str(out)]) == 0
    assert "| M2 | Quote-on-page pass rate | 1 | 1 | 100.00% | 100% | PASS |" in out.read_text(
        encoding="utf-8"
    )


class _FakeStore:
    def __init__(self, facts: tuple[Fact, ...]) -> None:
        self._facts = facts

    def all(self) -> tuple[Fact, ...]:
        return self._facts
