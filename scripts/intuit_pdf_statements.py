"""P1-20 second slice: page evidence for the ten one-page Intuit facts.

Revenue, operating income and net income for FY2024-FY2026 come from the
consolidated statements of operations (PDF p56); FY2026 capital expenditure
comes from the cash-flow statement (PDF p60). Every value, quote, offset and
bbox is read from the IR-published PDF rendition. Each table fact reconciles
against the statement's own stated total, and every fact enters through
``write_fact`` before it is approved.

The XBRL facts for the same series stay in place: this rendition is a different
document, so the pair is corroboration, not a duplicate observation. The deck
cites these page facts when it must show a page.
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
    cell_number,
    find_page,
    find_row,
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
OUT_JSON = ROOT / "eval" / "reports" / "p1-pdf-statement-facts.json"
OUT_MD = ROOT / "eval" / "reports" / "p1-pdf-statement-provenance.md"
CREATED_BY = "agent:p1-pdf-statements"
CAPEX_LABEL = "Purchases of property and equipment"
CAPEX_YEAR = 2026
STATEMENT_YEARS = (2026, 2025, 2024)
INCOME_STATEMENT = "CONSOLIDATED STATEMENTS OF OPERATIONS"
ZERO = Decimal(0)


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


def _assert_exportable(store: MemoryFactStore, fact_id: UUID) -> Fact:
    stored = store.get(fact_id)
    if stored is None:
        raise RuntimeError(f"{fact_id} vanished from the store")
    assert_exportable(stored)
    return stored


@dataclass(frozen=True)
class Proposal:
    """One table fact the builder offers, with the column it reconciles against."""

    fact: Fact
    page: PageIndex
    rows: tuple[Decimal, ...]
    stated_total: Decimal


def build_proposals(
    pdf: Path,
    manifest: DocumentManifest,
    index: DocumentIndex,
    registry: MetricRegistry,
    *,
    ids: tuple[UUID, UUID, UUID],
    run_at: datetime,
) -> list[Proposal]:
    """The ten one-page facts, rebuilt from the rendition, in order."""
    client_id, engagement_id, entity_id = ids
    proposals: list[Proposal] = []

    income_page = index.page(find_page(index, INCOME_STATEMENT))
    month_day = _fiscal_month_day(pdf, income_page)
    revenue_block = read_statement(
        pdf,
        income_page,
        start_label="Net revenue:",
        end_label="Total net revenue",
    )
    costs_row = find_row(pdf, income_page, "Total costs and expenses")
    operating_row = find_row(pdf, income_page, "Operating income")
    pretax_row = find_row(pdf, income_page, "Income before income taxes")
    tax_row = find_row(pdf, income_page, "Income tax provision")
    net_row = find_row(pdf, income_page, "Net income")

    for year in STATEMENT_YEARS:
        if year not in revenue_block.years:
            raise PdfEvidenceError(f"FY{year} is not a column of the income statement")
        period = normalise_period(
            f"twelve months ended {month_day}, {year}", period_type=PeriodType.DURATION
        )
        column = revenue_block.column(year)
        revenue_rows, revenue_total = statement_column(
            revenue_block, year, unit=Unit.CURRENCY, currency="USD"
        )
        costs = cell_number(
            costs_row.cells[column], unit=Unit.CURRENCY, currency="USD", scale=1_000_000
        )
        operating = cell_number(
            operating_row.cells[column], unit=Unit.CURRENCY, currency="USD", scale=1_000_000
        )
        pretax = cell_number(
            pretax_row.cells[column], unit=Unit.CURRENCY, currency="USD", scale=1_000_000
        )
        tax = cell_number(
            tax_row.cells[column], unit=Unit.CURRENCY, currency="USD", scale=1_000_000
        )
        net = cell_number(
            net_row.cells[column], unit=Unit.CURRENCY, currency="USD", scale=1_000_000
        )

        for metric_id, value, quote, rows, stated in (
            ("revenue", revenue_total, revenue_block.total.quote, revenue_rows, revenue_total),
            (
                "ebit",
                operating,
                operating_row.quote,
                (revenue_total, -costs),
                operating,
            ),
            ("net_income", net, net_row.quote, (pretax, -tax), net),
        ):
            fact = page_fact(
                page=income_page,
                doc_id=manifest.doc_id,
                quote=quote,
                metric_id=metric_id,
                period=period,
                value=value,
                unit=Unit.CURRENCY,
                currency="USD",
                scale=1_000_000,
                extraction_method=ExtractionMethod.TABLE,
                extractor_version="pdf-table-1",
                registry_version=registry.version,
                client_id=client_id,
                engagement_id=engagement_id,
                entity_id=entity_id,
                created_at=run_at,
                created_by=CREATED_BY,
            )
            proposals.append(Proposal(fact=fact, page=income_page, rows=rows, stated_total=stated))

    cash_page = index.page(find_page(index, CAPEX_LABEL))
    cash_block = read_statement(
        pdf,
        cash_page,
        start_label="Cash flows from investing activities:",
        end_label="Net cash used in investing activities",
    )
    capex_row = find_row(pdf, cash_page, CAPEX_LABEL)
    cash_month_day = _fiscal_month_day(pdf, cash_page)
    if cash_month_day != month_day:
        raise PdfEvidenceError("the two statements disagree on the fiscal period end")
    capex_column = cash_block.column(CAPEX_YEAR)
    capex_rows, capex_total = statement_column(
        cash_block, CAPEX_YEAR, unit=Unit.CURRENCY, currency="USD"
    )
    capex = spend_cell(
        capex_row.cells[capex_column], unit=Unit.CURRENCY, currency="USD", scale=cash_block.scale
    )
    capex_period = normalise_period(
        f"twelve months ended {month_day}, {CAPEX_YEAR}", period_type=PeriodType.DURATION
    )
    capex_fact = page_fact(
        page=cash_page,
        doc_id=manifest.doc_id,
        quote=capex_row.quote,
        metric_id="capex",
        period=capex_period,
        value=capex,
        unit=Unit.CURRENCY,
        currency="USD",
        scale=1_000_000,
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
        Proposal(fact=capex_fact, page=cash_page, rows=capex_rows, stated_total=capex_total)
    )
    return proposals


def _write(
    proposal: Proposal,
    *,
    index: DocumentIndex,
    store: MemoryFactStore,
    registry: Any,
) -> tuple[Fact, WriteOutcome]:
    outcome = write_fact(
        proposal.fact,
        index=index,
        store=store,
        registry=registry,
        reconciliation=TableReconciliation(
            rows=proposal.rows, stated_total=proposal.stated_total, tolerance=ZERO
        ),
    )
    store.mark_approved(outcome.fact.fact_id)
    return _assert_exportable(store, outcome.fact.fact_id), outcome


def _record(
    fact: Fact,
    *,
    page: PageIndex,
    rows: tuple[Decimal, ...],
    stated_total: Decimal,
) -> dict[str, Any]:
    if fact.source_page != page.page_number:
        raise RuntimeError(f"{fact.fact_id}: stored page is not the sourced page")
    if page.text[fact.quote_char_start or 0 : fact.quote_char_end or 0] != fact.quote:
        raise RuntimeError(f"{fact.fact_id}: offsets no longer select the quote")
    return {
        "metric_id": fact.metric_id,
        "period_start": None if fact.period_start is None else fact.period_start.isoformat(),
        "period_end": None if fact.period_end is None else fact.period_end.isoformat(),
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
        },
        "reconciliation": {
            "rows": [str(value) for value in rows],
            "computed_total": str(sum(rows, ZERO)),
            "stated_total": str(stated_total),
            "tolerance": "0",
        },
    }


def _thousands(value: str) -> str:
    return f"{Decimal(value) / Decimal(1_000_000):,.0f}"


def _markdown(
    *,
    rendition: dict[str, Any],
    manifest: DocumentManifest,
    index_path: Path,
    run_at: datetime,
    records: list[dict[str, Any]],
) -> str:
    lines = [
        "# P1-20 second slice — page evidence for the ten one-page facts",
        "",
        f"Run: {run_at.isoformat()}.",
        "",
        "## Rendition",
        "",
        f"- URL: {rendition['url']}",
        f"- sha256: `{rendition['sha256']}` ({rendition['bytes']:,} bytes), "
        f"{rendition['page_count']} pages",
        f"- Manifest doc_id: `{manifest.doc_id}`; "
        f"index: `{index_path.relative_to(ROOT).as_posix()}`",
        "- The SEC-filed HTM remains the source of record; this PDF is the page-addressable "
        "rendition of the same accession. The XBRL facts for the same series stay in place, so "
        "each pair is corroboration across two documents, not a duplicate.",
        "",
        "## Facts",
        "",
        "| Metric | Period | Value (USD m) | Page | Status |",
        "|---|---|---|---|---|",
    ]
    for record in records:
        lines.append(
            f"| `{record['metric_id']}` | {record['period_start']} to {record['period_end']} | "
            f"{_thousands(record['value'])} | p{record['page']} | {record['status']} |"
        )
    lines += [
        "",
        "## Reconciliation",
        "",
        "| Metric | Period | Rows | Computed | Stated | Difference |",
        "|---|---|---|---|---|---|",
    ]
    for record in records:
        rec = record["reconciliation"]
        difference = Decimal(rec["computed_total"]) - Decimal(rec["stated_total"])
        lines.append(
            f"| `{record['metric_id']}` | {record['period_start']} | "
            f"{', '.join(_thousands(row) for row in rec['rows'])} | "
            f"{_thousands(rec['computed_total'])} | {_thousands(rec['stated_total'])} | "
            f"{difference} |"
        )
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
    lines += [
        "",
        "## Verification",
        "",
        "Every fact is written through `write_fact`: quote-on-page, bbox containment and the "
        "table reconciliation above run before the fact is stored, and approval is refused "
        "unless all three held. `assert_exportable` then passes on each stored fact.",
        "",
        "## Limits",
        "",
        "- The ten facts are corroboration of the XBRL facts, not a replacement; the ledger "
        "still holds both observations.",
        "- The same figures repeat on the MD&A page (p39) and the selected-data pages (p94-95). "
        "Only the statement page is cited, because it is the audited statement.",
        "- Revenue reconciles from service plus product; operating income from revenue less "
        "total costs and expenses; net income from pre-tax income less tax. These are row-wise "
        "differences against stated totals, not a single column sum.",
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

    index: DocumentIndex = build_index(pdf, manifest, created_at=run_at)
    text_chars = sum(len(page.text) for page in index.pages)
    if text_chars != source["text_chars"]:
        raise RuntimeError(f"{pdf.name}: text layer does not match renditions.json")
    INDEX_DIR.mkdir(parents=True, exist_ok=True)
    index_path = INDEX_DIR / f"{manifest.sha256}.json"
    save_index(index, index_path)

    registry = default_registry(published_at=run_at)
    ids = _ids(D2_MANIFEST)
    store = MemoryFactStore()

    records: list[dict[str, Any]] = []
    for proposal in build_proposals(pdf, manifest, index, registry, ids=ids, run_at=run_at):
        fact, _ = _write(proposal, index=index, store=store, registry=registry)
        records.append(
            _record(
                fact,
                page=proposal.page,
                rows=proposal.rows,
                stated_total=proposal.stated_total,
            )
        )

    document = {
        "run_at": run_at.isoformat(),
        "rendition": source,
        "manifest": {
            "doc_id": str(manifest.doc_id),
            "sha256": manifest.sha256,
            "page_count": manifest.text_layer.page_count if manifest.text_layer else None,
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
            f"{record['metric_id']:>10} {record['period_end']} "
            f"{_thousands(record['value']):>6} p{record['page']} {record['fact_id']}"
        )
    print(f"wrote {OUT_JSON.relative_to(ROOT)} and {OUT_MD.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
