"""P1-20 first slice: page-evidenced facts from the Intuit FY2026 10-K PDF.

Three registered-metric facts are selected from the IR-published PDF rendition
(see eval/source_ledger/d2/renditions/renditions.json): two capital-expenditure
figures from the consolidated cash-flow table, each reconciled against the
stated net-cash total for its column, and one headcount figure from narrative
text. Values, periods, quotes, offsets and bboxes all come from the parser; the
facts enter only through ``write_fact`` and are approved through the contract.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid5

from cddw.analysis.registry import MetricRegistry, PeriodType
from cddw.analysis.seed import default_registry
from cddw.source_ledger.contract import assert_exportable
from cddw.source_ledger.documents import DocumentManifest, LicenceClass, ingest_document
from cddw.source_ledger.enums import ExtractionMethod, Unit
from cddw.source_ledger.index import DocumentIndex, PageIndex, build_index, save_index
from cddw.source_ledger.models import Fact
from cddw.source_ledger.normalise import normalise_period
from cddw.source_ledger.pdfevidence import (
    PdfEvidenceError,
    find_page,
    find_row,
    narrative_figure,
    page_fact,
    read_lines,
    read_statement,
    spend_cell,
    statement_column,
)
from cddw.source_ledger.reconcile import TableReconciliation
from cddw.source_ledger.writer import MemoryFactStore, WriteOutcome, write_fact

ROOT = Path(__file__).resolve().parents[1]
RENDITIONS = ROOT / "eval" / "source_ledger" / "d2" / "renditions"
D2_MANIFEST = ROOT / "eval" / "source_ledger" / "d2" / "manifest.json"
INDEX_DIR = ROOT / "eval" / "source_ledger" / "d2" / "indices"
OUT_JSON = ROOT / "eval" / "reports" / "p1-pdf-facts.json"
OUT_MD = ROOT / "eval" / "reports" / "p1-pdf-provenance.md"
CREATED_BY = "agent:p1-pdf"
CAPEX_LABEL = "Purchases of property and equipment"
CAPEX_YEARS = (2025, 2024)


def _ids(d2_manifest: Path) -> tuple[UUID, UUID, UUID]:
    d2 = json.loads(d2_manifest.read_text(encoding="utf-8"))
    entry = next(item for item in d2["edgar"] if item["company"] == "INTUIT")
    return (
        uuid5(NAMESPACE_URL, "cddw:demo:client:integrals"),
        uuid5(NAMESPACE_URL, "cddw:demo:engagement:intuit-fy2026"),
        uuid5(NAMESPACE_URL, f"cddw:entity:cik:{entry['cik']}"),
    )


def _fiscal_month_day(pdf: Path, page: PageIndex) -> str:
    headers = [line for line in read_lines(pdf, page.page_number) if "Twelve Months Ended" in line]
    if len(headers) != 1:
        raise PdfEvidenceError(f"expected one 'Twelve Months Ended' header, found {len(headers)}")
    match = re.search(r"Twelve Months Ended ([A-Z][a-z]+ \d{1,2}),", headers[0])
    if match is None:
        raise PdfEvidenceError(f"{headers[0]!r}: no month and day in the header")
    return match.group(1)


def _headcount_quote(page: PageIndex) -> str:
    marker = "As of July 31, 2026, we had"
    if page.text.count(marker) != 1:
        raise PdfEvidenceError(f"{marker!r} must occur exactly once on page {page.page_number}")
    start = page.text.find(marker)
    stop = page.text.find(".", page.text.find("employees", start))
    if stop < 0:
        raise PdfEvidenceError("the headcount sentence does not reach a full stop")
    return page.text[start : stop + 1]


@dataclass(frozen=True)
class Proposal:
    """One fact the builder offers; ``reconciliation`` is None for a text fact."""

    fact: Fact
    page: PageIndex
    reconciliation: TableReconciliation | None
    label: str


def build_proposals(
    pdf: Path,
    manifest: DocumentManifest,
    index: DocumentIndex,
    registry: MetricRegistry,
    *,
    ids: tuple[UUID, UUID, UUID],
    run_at: datetime,
) -> list[Proposal]:
    """The three page-evidenced facts, rebuilt from the rendition, in order."""
    client_id, engagement_id, entity_id = ids
    proposals: list[Proposal] = []

    cash_page_number = find_page(index, CAPEX_LABEL)
    cash_page = index.page(cash_page_number)
    block = read_statement(
        pdf,
        cash_page,
        start_label="Cash flows from investing activities:",
        end_label="Net cash used in investing activities",
    )
    capex_row = find_row(pdf, cash_page, CAPEX_LABEL)
    month_day = _fiscal_month_day(pdf, cash_page)
    for year in CAPEX_YEARS:
        period = normalise_period(
            f"twelve months ended {month_day}, {year}", period_type=PeriodType.DURATION
        )
        rows, total = statement_column(block, year, unit=Unit.CURRENCY, currency="USD")
        column = block.column(year)
        value = spend_cell(
            capex_row.cells[column], unit=Unit.CURRENCY, currency="USD", scale=block.scale
        )
        fact = page_fact(
            page=cash_page,
            doc_id=manifest.doc_id,
            quote=capex_row.quote,
            metric_id="capex",
            period=period,
            value=value,
            unit=Unit.CURRENCY,
            currency="USD",
            scale=block.scale,
            extraction_method=ExtractionMethod.TABLE,
            extractor_version="pdf-table-1",
            registry_version=registry.version,
            client_id=client_id,
            engagement_id=engagement_id,
            entity_id=entity_id,
            created_at=run_at,
            created_by=CREATED_BY,
        )
        proposals.append(
            Proposal(
                fact=fact,
                page=cash_page,
                reconciliation=TableReconciliation(
                    rows=rows, stated_total=total, tolerance=Decimal(0)
                ),
                label=f"Capital expenditure FY{year}",
            )
        )

    head_page = index.page(find_page(index, "approximately 18,600 employees"))
    quote = _headcount_quote(head_page)
    figure = narrative_figure(quote, r"approximately ([\d,]+) employees", unit=Unit.COUNT)
    as_of = re.search(r"As of ([A-Z][a-z]+ \d{1,2}, \d{4})", quote)
    if as_of is None:
        raise PdfEvidenceError("the headcount quote does not state its date")
    instant = normalise_period(as_of.group(1), period_type=PeriodType.INSTANT)
    headcount = page_fact(
        page=head_page,
        doc_id=manifest.doc_id,
        quote=quote,
        metric_id="headcount",
        period=instant,
        value=figure.value,
        unit=Unit.COUNT,
        currency=None,
        scale=1,
        extraction_method=ExtractionMethod.TEXT,
        extractor_version="pdf-text-1",
        registry_version=registry.version,
        client_id=client_id,
        engagement_id=engagement_id,
        entity_id=entity_id,
        created_at=run_at,
        created_by=CREATED_BY,
    )
    proposals.append(
        Proposal(
            fact=headcount,
            page=head_page,
            reconciliation=None,
            label="Headcount at 2026-07-31",
        )
    )
    return proposals


def _check_exportable(store: MemoryFactStore, fact_id: UUID) -> Fact:
    stored = store.get(fact_id)
    if stored is None:
        raise RuntimeError(f"{fact_id} vanished from the store")
    assert_exportable(stored)
    return stored


def _record(
    outcome: WriteOutcome,
    stored: Fact,
    *,
    label: str,
    page: PageIndex,
    table: tuple[tuple[Decimal, ...], Decimal] | None,
) -> dict[str, Any]:
    fact = stored
    if fact.source_page != page.page_number:
        raise RuntimeError(f"{fact.fact_id}: stored page does not match the sourced page")
    if page.text[fact.quote_char_start or 0 : fact.quote_char_end or 0] != fact.quote:
        raise RuntimeError(f"{fact.fact_id}: stored offsets no longer select the quote")
    return {
        "label": label,
        "metric_id": fact.metric_id,
        "period_start": None if fact.period_start is None else fact.period_start.isoformat(),
        "period_end": None if fact.period_end is None else fact.period_end.isoformat(),
        "instant": None if fact.instant is None else fact.instant.isoformat(),
        "value": str(fact.value),
        "unit": fact.unit.value,
        "scale": fact.scale,
        "currency": fact.currency,
        "page": fact.source_page,
        "quote": fact.quote,
        "char_start": fact.quote_char_start,
        "char_end": fact.quote_char_end,
        "bbox": None if fact.bbox is None else fact.bbox.model_dump(),
        "extraction_method": fact.extraction_method.value,
        "extractor_version": fact.extractor_version,
        "fact_id": str(fact.fact_id),
        "status": fact.status.value,
        "verified": {
            "quote_on_page": fact.verified_quote_on_page,
            "bbox_contains": fact.verified_bbox_contains,
            "table_reconciles": fact.verified_table_reconciles,
            "locator_resolves": fact.verified_locator_resolves,
        },
        "reconciliation": None
        if table is None
        else {
            "rows": [str(value) for value in table[0]],
            "computed_total": str(sum(table[0], Decimal(0))),
            "stated_total": str(table[1]),
            "tolerance": "0",
        },
        "conflicts": [[str(fact_id) for fact_id in case.fact_ids] for case in outcome.conflicts],
    }


def _millions(value: str) -> str:
    return f"{Decimal(value) / Decimal(1_000_000):,}"


def _markdown(
    *,
    rendition: dict[str, Any],
    manifest: DocumentManifest,
    index_path: Path,
    run_at: datetime,
    records: list[dict[str, Any]],
) -> str:
    lines = [
        "# P1-20 first slice — page evidence from the Intuit FY2026 10-K PDF",
        "",
        f"Run: {run_at.isoformat()}. Brief: P1-20 first slice (PDF page evidence).",
        "",
        "## Rendition",
        "",
        f"- URL: {rendition['url']}",
        f"- sha256: `{rendition['sha256']}` ({rendition['bytes']:,} bytes)",
        f"- Retrieved: {rendition['retrieved_at']}, licence: {rendition['licence']}",
        f"- Pages: {rendition['page_count']} ({rendition['pages_with_text']} with text, "
        f"{rendition['text_chars']:,} characters)",
        "- The filed HTM in `eval/source_ledger/d2/manifest.json` remains the source of record; "
        "this PDF is page-addressable evidence from the same accession.",
        "",
        "## Pins",
        "",
        f"- Manifest doc_id: `{manifest.doc_id}`",
        f"- Index: `{index_path.relative_to(ROOT).as_posix()}`",
        "- Registry: v1 (provisional), published by the founder",
        "",
        "## Facts",
        "",
        "| Metric | Period | Value | Page | Method | Status |",
        "|---|---|---|---|---|---|",
    ]
    for record in records:
        period = record["instant"] or f"{record['period_start']} to {record['period_end']}"
        value = (
            f"{record['value']} ({_millions(record['value'])} USD m)"
            if record["currency"] == "USD"
            else record["value"]
        )
        lines.append(
            f"| `{record['metric_id']}` | {period} | {value} | p{record['page']} | "
            f"{record['extraction_method']} | {record['status']} |"
        )
    lines += [
        "",
        "Cash-flow outflows are bracketed so the statement's column adds up. Capex is recorded "
        "as spend, the positive magnitude (the same convention as the XBRL FY2026 capex fact); "
        "the reconciliation below keeps the statement's signed cells.",
    ]
    lines += ["", "## Evidence", "", "| Metric | Quote | Offsets | bbox |", "|---|---|---|---|"]
    for record in records:
        bbox = record["bbox"]
        box = (
            f"({bbox['x0']:.1f}, {bbox['y0']:.1f}, {bbox['x1']:.1f}, {bbox['y1']:.1f})"
            if bbox
            else "-"
        )
        lines.append(
            f"| `{record['metric_id']}` | {record['quote']} | "
            f"{record['char_start']}..{record['char_end']} | {box} |"
        )
    lines += ["", "## Table reconciliation", ""]
    for record in records:
        table = record["reconciliation"]
        if table is None:
            continue
        lines.append(
            f"- `{record['metric_id']}` {record['period_end']}: {len(table['rows'])} "
            f"investing rows sum to {table['computed_total']}, stated total "
            f"{table['stated_total']}, difference 0 (tolerance {table['tolerance']})."
        )
    lines += [
        "",
        "## Negative tests",
        "",
        "`tests/source_ledger/test_pdf_page_evidence.py`: quote absent from the page; a quote "
        "repeated on the page; offsets moved off the quote; bbox that misses the quote's first "
        "and last token; page outside the document; wrong document hash; a fact citing a page of "
        "a different document; TABLE fact without reconciliation; TABLE fact whose column does "
        "not reconcile; a dash row misread as a value; narrative pattern matching no figure or "
        "two figures; and an unverified fact that is not exportable.",
        "",
        "## Fourth fact — blocked on the registry, not on the filing",
        "",
        "The founder's call is four facts. The filing offers no fourth that can be stated on a "
        "registered metric without misstating it:",
        "",
        "| Candidate | Where | Why it cannot be stated cleanly |",
        "|---|---|---|",
        "| `working_capital` 5,148 / 3,737 | p47 liquidity table | The stated line is total "
        "current assets less total current liabilities (15,311 - 10,163 = 5,148; 14,107 - 10,370 "
        "= 3,737), which includes cash (4,705) and short-term debt (1,249). The registry metric "
        "excludes both; on that definition the values would be 443 and 853, which the filing does "
        "not state. Recording 5,148 would misstate the metric. |",
        '| `headcount_average` 12,300 | p12 | "on average approximately 12,300 seasonal '
        'employees from January to April" — a seasonal subset, not total average headcount. |',
        "| `gross_profit` | p56 income statement | No consolidated gross-profit line; net "
        "revenue is followed by cost of revenue and then operating expenses. Deriving it would "
        'not be "as reported". |',
        "| `net_debt` | p58 balance sheet | Not stated; only components (short-term debt 1,249, "
        "long-term debt 6,420, cash 4,705). A TABLE fact needs a stated total to reconcile to; "
        "there is none. |",
        "| `ebitda` | p49 / p79 covenant | Named in a debt covenant, with no value disclosed. |",
        "| `market_size`, `order_backlog`, `churn` | — | No figures; backlog is stated to be "
        '"minimal". |',
        "| `revenue`, `ebit`, `net_income` | p56, p39 | Only FY2024-FY2026, all in the ten "
        "one-page facts; the MD&A table on p39 repeats the same three values, which is a "
        "duplicate observation, not a fourth fact. |",
        "",
        "Unblocking is a founder decision, not a parser change: publish registry v2 with the "
        "filer's working-capital definition, or add a derived-metric contract that lets a "
        "computed value reconcile to the balance sheet. Until then this slice is three facts and "
        "P1-20 stays at 3 of 50.",
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    run_at = datetime.now(UTC)
    rendition = json.loads((RENDITIONS / "renditions.json").read_text(encoding="utf-8"))
    source = rendition["documents"][0]
    pdf = RENDITIONS / source["file"]

    manifest = ingest_document(
        pdf,
        licence_class=LicenceClass.PUBLIC,
        retrieved_at=datetime.fromisoformat(source["retrieved_at"]).replace(tzinfo=UTC),
        created_by=CREATED_BY,
        source_url=source["url"],
        created_at=run_at,
    )
    if manifest.sha256 != source["sha256"]:
        raise RuntimeError(f"{pdf.name}: sha256 does not match renditions.json")
    if manifest.text_layer is None:
        raise RuntimeError(f"{pdf.name}: no text layer")
    page_count = manifest.text_layer.page_count
    if page_count != source["page_count"]:
        raise RuntimeError(f"{pdf.name}: page count does not match renditions.json")

    index = build_index(pdf, manifest, created_at=run_at)
    text_chars = sum(len(page.text) for page in index.pages)
    if text_chars != source["text_chars"]:
        raise RuntimeError(
            f"{pdf.name}: text layer has {text_chars} chars, record says {source['text_chars']}"
        )
    INDEX_DIR.mkdir(parents=True, exist_ok=True)
    index_path = INDEX_DIR / f"{manifest.sha256}.json"
    save_index(index, index_path)

    registry = default_registry(published_at=run_at)
    ids = _ids(D2_MANIFEST)
    store = MemoryFactStore()

    records: list[dict[str, Any]] = []
    for proposal in build_proposals(pdf, manifest, index, registry, ids=ids, run_at=run_at):
        outcome = write_fact(
            proposal.fact,
            index=index,
            store=store,
            registry=registry,
            reconciliation=proposal.reconciliation,
        )
        store.mark_approved(outcome.fact.fact_id)
        stored = _check_exportable(store, outcome.fact.fact_id)
        table = (
            None
            if proposal.reconciliation is None
            else (proposal.reconciliation.rows, proposal.reconciliation.stated_total)
        )
        records.append(
            _record(
                outcome,
                stored,
                label=proposal.label,
                page=proposal.page,
                table=table,
            )
        )

    document = {
        "run_at": run_at.isoformat(),
        "rendition": source,
        "manifest": {
            "doc_id": str(manifest.doc_id),
            "sha256": manifest.sha256,
            "page_count": page_count,
        },
        "index": index_path.relative_to(ROOT).as_posix(),
        "registry_version": registry.version,
        "facts": records,
    }
    OUT_JSON.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    OUT_MD.write_text(
        _markdown(
            rendition=source,
            manifest=manifest,
            index_path=index_path,
            run_at=run_at,
            records=records,
        ),
        encoding="utf-8",
    )

    for record in records:
        print(
            f"{record['metric_id']:>10} "
            f"{record['period_start'] or record['instant']} "
            f"{record['value']:>12} p{record['page']} {record['fact_id']}"
        )
    print(f"wrote {OUT_JSON.relative_to(ROOT)} and {OUT_MD.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
