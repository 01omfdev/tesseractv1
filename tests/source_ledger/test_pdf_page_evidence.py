"""P1-20 first slice: page evidence from the Intuit FY2026 10-K PDF.

The positive tests run against the IR-published rendition recorded in
``eval/source_ledger/d2/renditions/renditions.json``; the negative tests pin
each refusal the fact contract and the page parser must make.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

import pytest
from reportlab.lib.pagesizes import LETTER
from reportlab.pdfgen import canvas

from cddw.analysis.registry import PeriodType
from cddw.analysis.seed import default_registry
from cddw.source_ledger.contract import ExportBlocked, assert_exportable
from cddw.source_ledger.documents import (
    DocumentManifest,
    LicenceClass,
    doc_id_for,
    ingest_document,
)
from cddw.source_ledger.enums import ExtractionMethod, FactStatus, Unit
from cddw.source_ledger.index import DocumentIndex, PageIndex, build_index
from cddw.source_ledger.models import BBox, Fact
from cddw.source_ledger.normalise import normalise_period
from cddw.source_ledger.pdfevidence import (
    PdfEvidenceError,
    cell_number,
    find_page,
    find_row,
    locate_quote,
    narrative_figure,
    page_fact,
    read_statement,
    spend_cell,
    statement_column,
)
from cddw.source_ledger.reconcile import TableReconciliation
from cddw.source_ledger.writer import FactWriteRefused, MemoryFactStore, write_fact

ROOT = Path(__file__).resolve().parents[2]
PDF = ROOT / "eval/source_ledger/d2/renditions/INTU-10K-FY2026-0000896878-26-000037.pdf"
RENDITIONS = PDF.parent / "renditions.json"
D2_MANIFEST = ROOT / "eval/source_ledger/d2/manifest.json"
NOW = datetime(2026, 11, 21, 17, 0, tzinfo=UTC)
CAPEX_LABEL = "Purchases of property and equipment"
START_LABEL = "Cash flows from investing activities:"
END_LABEL = "Net cash used in investing activities"
HEADCOUNT_QUOTE = "As of July 31, 2026, we had approximately 18,600 employees in seven countries."

pytestmark = pytest.mark.skipif(not PDF.is_file(), reason="the D2 PDF rendition is not present")


def _client() -> tuple:
    return (
        uuid5(NAMESPACE_URL, "cddw:demo:client:integrals"),
        uuid5(NAMESPACE_URL, "cddw:demo:engagement:intuit-fy2026"),
        uuid5(NAMESPACE_URL, "cddw:entity:cik:896878"),
    )


@pytest.fixture(scope="module")
def source() -> tuple[DocumentManifest, DocumentIndex]:
    record = json.loads(RENDITIONS.read_text(encoding="utf-8"))["documents"][0]
    manifest = ingest_document(
        PDF,
        licence_class=LicenceClass.PUBLIC,
        retrieved_at=datetime.fromisoformat(record["retrieved_at"]).replace(tzinfo=UTC),
        created_by="test",
        source_url=record["url"],
        created_at=NOW,
    )
    assert manifest.sha256 == record["sha256"]
    return manifest, build_index(PDF, manifest, created_at=NOW)


@pytest.fixture(scope="module")
def registry() -> object:
    return default_registry(published_at=NOW)


@pytest.fixture(scope="module")
def cash(source: tuple[DocumentManifest, DocumentIndex]):
    _, index = source
    page = index.page(find_page(index, CAPEX_LABEL))
    block = read_statement(PDF, page, start_label=START_LABEL, end_label=END_LABEL)
    row = find_row(PDF, page, CAPEX_LABEL)
    return page, block, row


@pytest.fixture(scope="module")
def head(source: tuple[DocumentManifest, DocumentIndex]):
    _, index = source
    return index.page(find_page(index, "approximately 18,600 employees"))


@pytest.fixture(scope="module")
def income(source: tuple[DocumentManifest, DocumentIndex]):
    _, index = source
    page = index.page(find_page(index, "CONSOLIDATED STATEMENTS OF OPERATIONS"))
    block = read_statement(PDF, page, start_label="Net revenue:", end_label="Total net revenue")
    return page, block


def _capex_fact(
    page: PageIndex,
    doc_id: object,
    block: object,
    row: object,
    year: int,
    created_at: datetime = NOW,
) -> Fact:
    client, engagement, entity = _client()
    period = normalise_period(
        f"twelve months ended July 31, {year}", period_type=PeriodType.DURATION
    )
    column = block.column(year)
    return page_fact(
        page=page,
        doc_id=doc_id,
        quote=row.quote,
        metric_id="capex",
        period=period,
        value=spend_cell(row.cells[column], unit=Unit.CURRENCY, currency="USD", scale=block.scale),
        unit=Unit.CURRENCY,
        currency="USD",
        scale=block.scale,
        extraction_method=ExtractionMethod.TABLE,
        extractor_version="test-table",
        registry_version=1,
        client_id=client,
        engagement_id=engagement,
        entity_id=entity,
        created_at=created_at,
        created_by="test",
    )


def _headcount_fact(page: PageIndex, doc_id: object, created_at: datetime = NOW) -> Fact:
    client, engagement, entity = _client()
    figure = narrative_figure(HEADCOUNT_QUOTE, r"approximately ([\d,]+) employees", unit=Unit.COUNT)
    return page_fact(
        page=page,
        doc_id=doc_id,
        quote=HEADCOUNT_QUOTE,
        metric_id="headcount",
        period=normalise_period("July 31, 2026", period_type=PeriodType.INSTANT),
        value=figure.value,
        unit=Unit.COUNT,
        currency=None,
        scale=1,
        extraction_method=ExtractionMethod.TEXT,
        extractor_version="test-text",
        registry_version=1,
        client_id=client,
        engagement_id=engagement,
        entity_id=entity,
        created_at=created_at,
        created_by="test",
    )


@pytest.fixture(scope="module")
def written(source, cash, head, registry) -> dict[str, Fact]:
    manifest, index = source
    store = MemoryFactStore()
    page, block, row = cash
    facts: dict[str, Fact] = {}
    for year in (2025, 2024):
        rows, total = statement_column(block, year, unit=Unit.CURRENCY, currency="USD")
        outcome = write_fact(
            _capex_fact(page, manifest.doc_id, block, row, year),
            index=index,
            store=store,
            registry=registry,
            reconciliation=TableReconciliation(rows=rows, stated_total=total, tolerance=Decimal(0)),
        )
        store.mark_approved(outcome.fact.fact_id)
        facts[f"capex_{year}"] = store.get(outcome.fact.fact_id)  # type: ignore[assignment]
    outcome = write_fact(
        _headcount_fact(head, manifest.doc_id),
        index=index,
        store=store,
        registry=registry,
    )
    store.mark_approved(outcome.fact.fact_id)
    facts["headcount"] = store.get(outcome.fact.fact_id)  # type: ignore[assignment]
    return facts


# --- positives -------------------------------------------------------------


def test_three_facts_are_approved_and_exportable(written: dict[str, Fact]) -> None:
    assert set(written) == {"capex_2025", "capex_2024", "headcount"}
    for fact in written.values():
        assert fact.status is FactStatus.APPROVED
        assert_exportable(fact)


def test_f1_each_fact_has_one_document_and_one_page(written: dict[str, Fact], source) -> None:
    manifest, _ = source
    for fact in written.values():
        assert fact.source_doc_id == manifest.doc_id
        assert fact.source_page is not None
        assert fact.quote is not None and fact.quote_char_start is not None
        assert fact.quote_char_end is not None


def test_f2_quote_sits_at_the_claimed_offsets(written, source) -> None:
    _, index = source
    for fact in written.values():
        page = index.page(fact.source_page)
        assert page.text[fact.quote_char_start : fact.quote_char_end] == fact.quote


def test_f3_bbox_contains_the_first_and_last_tokens(written, source) -> None:
    _, index = source
    for fact in written.values():
        page = index.page(fact.source_page)
        words = page.words_covering(fact.quote_char_start, fact.quote_char_end)
        assert words
        for word in (words[0], words[-1]):
            assert fact.bbox is not None
            assert fact.bbox.x0 <= word.bbox.x0 and fact.bbox.y0 <= word.bbox.y0
            assert fact.bbox.x1 >= word.bbox.x1 and fact.bbox.y1 >= word.bbox.y1


def test_f9_evidence_flags_were_set_by_the_writer(written: dict[str, Fact]) -> None:
    for key in ("capex_2025", "capex_2024"):
        fact = written[key]
        assert fact.verified_quote_on_page is True
        assert fact.verified_bbox_contains is True
        assert fact.verified_table_reconciles is True
    headcount = written["headcount"]
    assert headcount.verified_quote_on_page is True
    assert headcount.verified_bbox_contains is True
    assert headcount.verified_table_reconciles is None


def test_capex_values_come_from_the_cash_flow_columns(cash, written) -> None:
    _, block, row = cash
    year_2025 = written["capex_2025"]
    assert year_2025.value == Decimal(84_000_000)
    assert year_2025.period_start.isoformat() == "2024-08-01"
    assert year_2025.period_end.isoformat() == "2025-07-31"
    assert year_2025.scale == 1_000_000
    year_2024 = written["capex_2024"]
    assert year_2024.value == Decimal(191_000_000)
    assert year_2024.period_start.isoformat() == "2023-08-01"
    assert year_2024.period_end.isoformat() == "2024-07-31"
    assert row.cells == ("(175)", "(84)", "(191)")
    assert block.years == (2026, 2025, 2024)


def test_capex_columns_reconcile_to_the_stated_totals(cash) -> None:
    _, block, _ = cash
    rows_2025, total_2025 = statement_column(block, 2025, unit=Unit.CURRENCY, currency="USD")
    rows_2024, total_2024 = statement_column(block, 2024, unit=Unit.CURRENCY, currency="USD")
    assert sum(rows_2025, Decimal(0)) == total_2025 == Decimal(-2_318_000_000)
    assert sum(rows_2024, Decimal(0)) == total_2024 == Decimal(-227_000_000)


def test_headcount_is_parsed_from_the_sentence(head, written) -> None:
    fact = written["headcount"]
    assert fact.source_page == head.page_number == 12
    assert fact.value == Decimal(18_600)
    assert fact.instant.isoformat() == "2026-07-31"
    assert fact.extraction_method is ExtractionMethod.TEXT
    assert fact.quote == HEADCOUNT_QUOTE
    assert head.text[fact.quote_char_start : fact.quote_char_end] == HEADCOUNT_QUOTE


# --- negatives -------------------------------------------------------------


def test_a_quote_absent_from_the_page_is_refused(cash) -> None:
    page, _, _ = cash
    with pytest.raises(PdfEvidenceError, match="is not on page"):
        locate_quote(page, "Purchases of property and equipment (1) (2) (3)")


def test_a_quote_repeated_on_the_page_is_refused(cash) -> None:
    page, _, _ = cash
    with pytest.raises(PdfEvidenceError, match="repeats"):
        locate_quote(page, "2026")


def test_the_writer_refuses_a_quote_that_is_not_at_the_claimed_offsets(
    head, source, registry
) -> None:
    manifest, index = source
    fact = _headcount_fact(head, manifest.doc_id)
    shifted = fact.model_copy(
        update={
            "quote_char_start": fact.quote_char_start + 1,
            "quote_char_end": fact.quote_char_end + 1,
        }
    )
    with pytest.raises(FactWriteRefused, match="not at the claimed"):
        write_fact(shifted, index=index, store=MemoryFactStore(), registry=registry)


def test_the_writer_refuses_a_bbox_that_misses_the_words(head, source, registry) -> None:
    manifest, index = source
    fact = _headcount_fact(head, manifest.doc_id)
    missed = fact.model_copy(update={"bbox": BBox(x0=0.0, y0=0.0, x1=1.0, y1=1.0)})
    with pytest.raises(FactWriteRefused, match="claimed bbox"):
        write_fact(missed, index=index, store=MemoryFactStore(), registry=registry)


def test_the_writer_refuses_a_page_outside_the_document(head, source, registry) -> None:
    manifest, index = source
    fact = _headcount_fact(head, manifest.doc_id)
    outside = fact.model_copy(update={"source_page": 999})
    with pytest.raises(FactWriteRefused, match="outside 1"):
        write_fact(outside, index=index, store=MemoryFactStore(), registry=registry)


def test_the_writer_refuses_a_wrong_document_hash(head, source, registry) -> None:
    manifest, index = source
    fact = _headcount_fact(head, manifest.doc_id)
    wrong = fact.model_copy(update={"source_doc_id": doc_id_for("0" * 64)})
    with pytest.raises(FactWriteRefused, match="index is for"):
        write_fact(wrong, index=index, store=MemoryFactStore(), registry=registry)


def test_the_writer_refuses_a_page_cited_from_another_document(
    tmp_path: Path, source, registry
) -> None:
    _manifest, index = source
    other = tmp_path / "other.pdf"
    pdf = canvas.Canvas(str(other), pagesize=LETTER)
    pdf.drawString(72, 720, "Headcount was 18,600 employees at the year end.")
    pdf.showPage()
    pdf.save()
    other_manifest = ingest_document(
        other, licence_class=LicenceClass.PUBLIC, retrieved_at=NOW, created_by="test"
    )
    other_index = build_index(other, other_manifest, created_at=NOW)
    other_page = other_index.page(1)
    quote = "Headcount was 18,600 employees at the year end."
    start = other_page.text.find(quote)
    foreign = page_fact(
        page=other_page,
        doc_id=other_manifest.doc_id,
        quote=quote,
        metric_id="headcount",
        period=normalise_period("July 31, 2026", period_type=PeriodType.INSTANT),
        value=Decimal(18_600),
        unit=Unit.COUNT,
        currency=None,
        scale=1,
        extraction_method=ExtractionMethod.TEXT,
        extractor_version="test-text",
        registry_version=1,
        client_id=_client()[0],
        engagement_id=_client()[1],
        entity_id=_client()[2],
        created_at=NOW,
        created_by="test",
    )
    assert other_page.text[start : start + len(quote)] == quote
    with pytest.raises(FactWriteRefused, match="index is for"):
        write_fact(foreign, index=index, store=MemoryFactStore(), registry=registry)


def test_a_table_fact_without_a_reconciliation_is_refused(cash, source, registry) -> None:
    manifest, index = source
    page, block, row = cash
    with pytest.raises(FactWriteRefused, match="needs a reconciliation"):
        write_fact(
            _capex_fact(page, manifest.doc_id, block, row, 2025),
            index=index,
            store=MemoryFactStore(),
            registry=registry,
        )


def test_a_table_that_does_not_reconcile_is_refused(cash, source, registry) -> None:
    manifest, index = source
    page, block, row = cash
    rows, total = statement_column(block, 2025, unit=Unit.CURRENCY, currency="USD")
    with pytest.raises(FactWriteRefused, match="rows sum to"):
        write_fact(
            _capex_fact(page, manifest.doc_id, block, row, 2025),
            index=index,
            store=MemoryFactStore(),
            registry=registry,
            reconciliation=TableReconciliation(
                rows=rows, stated_total=total + Decimal(1), tolerance=Decimal(0)
            ),
        )


def test_a_dash_cell_is_nil_not_a_value(cash) -> None:
    _, block, _ = cash
    acquisitions = block.rows[5]
    assert acquisitions.label == "Acquisitions of businesses, net of cash acquired"
    assert acquisitions.cells[0] in {"\u2014", "\u2013", "-"}
    assert cell_number(
        acquisitions.cells[0], unit=Unit.CURRENCY, currency="USD", scale=block.scale
    ) == Decimal(0)
    assert cell_number(
        acquisitions.cells[1], unit=Unit.CURRENCY, currency="USD", scale=block.scale
    ) == Decimal(-184_000_000)


def test_narrative_parsing_refuses_no_figure_or_two_figures() -> None:
    with pytest.raises(PdfEvidenceError, match="matches 0 figures"):
        narrative_figure("We employ a large workforce.", r"([\d,]+) employees", unit=Unit.COUNT)
    with pytest.raises(PdfEvidenceError, match="matches 2 figures"):
        narrative_figure(
            "18,600 employees, up from 17,000 employees.",
            r"([\d,]+) employees",
            unit=Unit.COUNT,
        )


def test_a_statement_without_its_markers_is_refused(cash) -> None:
    page, _, _ = cash
    with pytest.raises(PdfEvidenceError, match="must each name one line"):
        read_statement(
            PDF,
            page,
            start_label="Cash flows from nowhere:",
            end_label=END_LABEL,
        )


def test_a_qualified_scale_header_is_read_as_millions(income) -> None:
    _, block = income
    assert block.years == (2026, 2025, 2024)
    assert block.scale == 1_000_000
    assert [row.label for row in block.rows] == ["Service", "Product and other"]


def test_a_currency_marker_is_not_a_cell(income) -> None:
    _, block = income
    service = block.rows[0]
    assert service.cells == ("18,911", "16,400", "13,861")
    assert service.quote.startswith("Service $ 18,911")
    rows, total = statement_column(block, 2026, unit=Unit.CURRENCY, currency="USD")
    assert rows == (Decimal("18911000000"), Decimal("2537000000"))
    assert total == Decimal("21448000000")


def test_an_unrecognised_scale_header_is_refused(tmp_path: Path) -> None:
    other = tmp_path / "shares.pdf"
    pdf = canvas.Canvas(str(other), pagesize=LETTER)
    pdf.drawString(72, 760, "(In shares) 2026 2025 2024")
    pdf.drawString(72, 740, "Revenue:")
    pdf.drawString(72, 720, "Product 1 2 3")
    pdf.drawString(72, 700, "Total revenue 1 2 3")
    pdf.showPage()
    pdf.save()
    manifest = ingest_document(
        other, licence_class=LicenceClass.PUBLIC, retrieved_at=NOW, created_by="test"
    )
    page = build_index(other, manifest, created_at=NOW).page(1)
    with pytest.raises(PdfEvidenceError, match="unrecognised scale"):
        read_statement(other, page, start_label="Revenue:", end_label="Total revenue")


def test_page_facts_refuse_the_xbrl_method(head) -> None:
    with pytest.raises(PdfEvidenceError, match="table or text only"):
        page_fact(
            page=head,
            doc_id=doc_id_for("0" * 64),
            quote=HEADCOUNT_QUOTE,
            metric_id="headcount",
            period=normalise_period("July 31, 2026", period_type=PeriodType.INSTANT),
            value=Decimal(18_600),
            unit=Unit.COUNT,
            currency=None,
            scale=1,
            extraction_method=ExtractionMethod.XBRL,
            extractor_version="test",
            registry_version=1,
            client_id=_client()[0],
            engagement_id=_client()[1],
            entity_id=_client()[2],
            created_at=NOW,
            created_by="test",
        )


def test_an_unverified_fact_is_not_exportable(head, source) -> None:
    manifest, _ = source
    proposed = _headcount_fact(head, manifest.doc_id)
    assert proposed.status is FactStatus.PROPOSED
    with pytest.raises(ExportBlocked, match="is not published"):
        assert_exportable(proposed)


def test_the_derived_id_repeats_for_the_same_evidence(cash, source) -> None:
    manifest, _ = source
    page, block, row = cash
    first = _capex_fact(page, manifest.doc_id, block, row, 2025)
    second = _capex_fact(page, manifest.doc_id, block, row, 2025)
    assert first.fact_id == second.fact_id
