"""P1-20 — the Workday and Sage page facts that take the live ledger to fifty.

Nine Workday facts (revenue, operating income and net income for FY2024-FY2026)
come from the issuer PDF's consolidated statements of operations; eight Sage
facts (gross profit, operating profit and profit for the year for FY2025-FY2024,
plus capex) come from the annual report's income statement and cash-flow
statement; one Sage fact (net debt at 2025-09-30) comes from the narrative.

Every value, quote, offset and bbox is read from the page; each table fact
reconciles against the statement's own stated total. The proposals enter through
``write_fact`` and are approved by the contract. The 23 Intuit facts and the 9
Workday XBRL facts already in the table are re-verified, not rewritten.

``eval/reports/p1-facts.md`` and ``.json`` list all fifty rows with their
provenance, the document sha256 each row's ``source_doc_id`` derives from, the
page or locator, and a rendered citation for every distinct cited page. No
journal row, action or review record is written by this run.
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid5

from cddw.analysis.entities import cik_entity_id
from cddw.analysis.registry import MetricRegistry, PeriodType
from cddw.analysis.seed import default_registry
from cddw.source_ledger.api import render_page
from cddw.source_ledger.contract import approve, assert_exportable
from cddw.source_ledger.documents import DocumentManifest, doc_id_for, hash_file
from cddw.source_ledger.enums import ExtractionMethod, FactStatus, Unit
from cddw.source_ledger.index import DocumentIndex, load_index
from cddw.source_ledger.ixbrl import IxbrlDocument, parse_ixbrl
from cddw.source_ledger.models import Fact
from cddw.source_ledger.normalise import NormalisedPeriod, normalise_period
from cddw.source_ledger.pdfevidence import (
    TableRow,
    cell_number,
    find_page,
    find_row,
    narrative_figure,
    page_fact,
    spend_cell,
)
from cddw.source_ledger.pgstore import PgFactStore
from cddw.source_ledger.reconcile import TableReconciliation
from cddw.source_ledger.verify import verify_fact
from cddw.source_ledger.writer import (
    FactStore,
    MemoryFactStore,
    WriteOutcome,
    write_fact,
)

ROOT = Path(__file__).resolve().parents[1]
D2 = ROOT / "eval" / "source_ledger" / "d2"
RENDITIONS = D2 / "renditions"
MANIFESTS = D2 / "manifests"
INDICES = D2 / "indices"
EDGAR = D2 / "edgar"
OUT_MD = ROOT / "eval" / "reports" / "p1-facts.md"
OUT_JSON = ROOT / "eval" / "reports" / "p1-facts.json"
CREATED_BY = "agent:p1-facts-50"
SEEDED_AT = datetime(2026, 11, 24, 6, 0, tzinfo=UTC)
EXPECTED_TOTAL = 50
NEW_FACTS = 18
ZERO = Decimal(0)
SCALE = 1_000_000

CLIENT_ID = uuid5(NAMESPACE_URL, "cddw:demo:client:integrals")
WORKDAY_ENGAGEMENT = uuid5(NAMESPACE_URL, "cddw:demo:engagement:workday-fy2026")
SAGE_ENGAGEMENT = uuid5(NAMESPACE_URL, "cddw:demo:engagement:sage-fy2025")
SAGE_ENTITY = uuid5(NAMESPACE_URL, "cddw:entity:ch:02231246")
WORKDAY_ENTITY = cik_entity_id(1327811)

INTUIT_PDF = "INTU-10K-FY2026-0000896878-26-000037.pdf"
INTUIT_HTM = "CIK0000896878-0000896878-26-000037-intu-20260731.htm"
WORKDAY_HTM = "CIK0001327811-0001327811-26-000014-wday-20260131.htm"
WORKDAY_PDF = "WDAY-10K-FY2026.pdf"
SAGE_PDF = "SAGE-AR-FY2025.pdf"

WORKDAY_PAGE = "CONSOLIDATED STATEMENTS OF OPERATIONS"
WORKDAY_YEARS = (2026, 2025, 2024)
SAGE_STATEMENT = "Consolidated income statement Consolidated income statement"
SAGE_INVESTING = "Purchases of property, plant and equipment"
SAGE_NET_DEBT = "Group net debt was"
SAGE_YEARS = (2025, 2024)

LABELS = {
    "1a5eaa25": (0, "Intuit - 10-K PDF"),
    "bc452cdc": (1, "Intuit - 10-K iXBRL"),
    "157fdc1f": (2, "Workday - 10-K iXBRL"),
    "ec33c97a": (3, "Workday - 10-K PDF"),
    "a544e55c": (4, "Sage - Annual Report FY25"),
}


class FactsError(RuntimeError):
    """The builder cannot produce or re-verify the fifty facts."""


@dataclass(frozen=True)
class PdfSource:
    company: str
    label: str
    path: Path
    manifest: DocumentManifest
    index: DocumentIndex


@dataclass(frozen=True)
class Proposal:
    company: str
    label: str
    fact: Fact
    source: PdfSource
    reconciliation: TableReconciliation | None


@dataclass(frozen=True)
class Seeded:
    proposal: Proposal
    stored: Fact
    written: bool


@dataclass(frozen=True)
class Rendered:
    company: str
    file: str
    page: int
    png_bytes: int
    width: float
    height: float


def load_pdf_source(company: str, label: str, file: str) -> PdfSource:
    """Load one rendition's manifest and index, refusing a changed document."""
    path = RENDITIONS / file
    manifest_path = MANIFESTS / f"{path.stem}.manifest.json"
    if not path.is_file() or not manifest_path.is_file():
        raise FactsError(f"{file}: the rendition or its manifest is missing")
    manifest = DocumentManifest.model_validate_json(manifest_path.read_text(encoding="utf-8"))
    sha256, byte_size = hash_file(path)
    if sha256 != manifest.sha256 or byte_size != manifest.byte_size:
        raise FactsError(
            f"{file}: sha256/bytes {sha256}/{byte_size} do not match the manifest "
            f"{manifest.sha256}/{manifest.byte_size}"
        )
    index_path = INDICES / f"{manifest.sha256}.json"
    if not index_path.is_file():
        raise FactsError(f"{file}: no saved index at {index_path.name}")
    index = load_index(index_path)
    if index.sha256 != manifest.sha256 or index.doc_id != manifest.doc_id:
        raise FactsError(f"{file}: the index is not the manifest's document")
    if manifest.text_layer is None or len(index.pages) != manifest.text_layer.page_count:
        raise FactsError(f"{file}: the index page count is not the manifest's")
    return PdfSource(company=company, label=label, path=path, manifest=manifest, index=index)


def _row_values(rows: dict[str, TableRow], currency: str) -> dict[str, tuple[Decimal, ...]]:
    return {
        name: tuple(
            cell_number(cell, unit=Unit.CURRENCY, currency=currency, scale=SCALE)
            for cell in row.cells
        )
        for name, row in rows.items()
    }


def _currency_fact(
    *,
    source: PdfSource,
    page_number: int,
    metric_id: str,
    quote: str,
    period: NormalisedPeriod,
    value: Decimal,
    currency: str,
    engagement_id: UUID,
    entity_id: UUID,
    registry: MetricRegistry,
    run_at: datetime,
) -> Fact:
    return page_fact(
        page=source.index.page(page_number),
        doc_id=source.manifest.doc_id,
        quote=quote,
        metric_id=metric_id,
        period=period,
        value=value,
        unit=Unit.CURRENCY,
        currency=currency,
        scale=SCALE,
        extraction_method=ExtractionMethod.TABLE,
        extractor_version="pdf-table-1",
        registry_version=registry.version,
        client_id=CLIENT_ID,
        engagement_id=engagement_id,
        entity_id=entity_id,
        created_at=run_at,
        created_by=CREATED_BY,
    )


def workday_proposals(
    source: PdfSource, registry: MetricRegistry, *, run_at: datetime
) -> list[Proposal]:
    """Nine facts: revenue, ebit and net income for FY2024-FY2026, page 60."""
    page = source.index.page(find_page(source.index, WORKDAY_PAGE))
    labels = {
        "subscription": "Subscription services",
        "professional": "Professional services",
        "revenue": "Total revenues",
        "costs": "Total costs and expenses",
        "operating": "Operating income",
        "pretax": "Income before provision for (benefit from) income taxes",
        "tax": "Provision for (benefit from) income taxes",
    }
    rows = {name: find_row(source.path, page, label, columns=3) for name, label in labels.items()}
    # "Net income" also starts the two per-share lines; the "$" picks the row itself.
    rows["net"] = find_row(source.path, page, "Net income $", columns=3, prefix=True)
    values = _row_values(rows, "USD")
    proposals: list[Proposal] = []
    for column, year in enumerate(WORKDAY_YEARS):
        period = normalise_period(
            f"twelve months ended January 31, {year}", period_type=PeriodType.DURATION
        )
        revenue = values["revenue"][column]
        operating = values["operating"][column]
        net = values["net"][column]
        for metric_id, value, quote, parts, stated in (
            (
                "revenue",
                revenue,
                rows["revenue"].quote,
                (values["subscription"][column], values["professional"][column]),
                revenue,
            ),
            (
                "ebit",
                operating,
                rows["operating"].quote,
                (revenue, -values["costs"][column]),
                operating,
            ),
            (
                "net_income",
                net,
                rows["net"].quote,
                (values["pretax"][column], -values["tax"][column]),
                net,
            ),
        ):
            fact = _currency_fact(
                source=source,
                page_number=page.page_number,
                metric_id=metric_id,
                quote=quote,
                period=period,
                value=value,
                currency="USD",
                engagement_id=WORKDAY_ENGAGEMENT,
                entity_id=WORKDAY_ENTITY,
                registry=registry,
                run_at=run_at,
            )
            proposals.append(
                Proposal(
                    company="Workday",
                    label=source.label,
                    fact=fact,
                    source=source,
                    reconciliation=TableReconciliation(
                        rows=parts, stated_total=stated, tolerance=ZERO
                    ),
                )
            )
    return proposals


def _sage_row(source: PdfSource, page_number: int, label: str) -> TableRow:
    return find_row(source.path, source.index.page(page_number), label, columns=2)


def _sage_cell(row: TableRow, column: int) -> Decimal:
    return cell_number(row.cells[column], unit=Unit.CURRENCY, currency="GBP", scale=SCALE)


def sage_proposals(
    source: PdfSource, registry: MetricRegistry, *, run_at: datetime
) -> list[Proposal]:
    """Eight table facts and one narrative fact from the FY2025 annual report."""
    statement_page = find_page(source.index, SAGE_STATEMENT)
    labels = {
        "revenue": "Revenue 2.1, 3.1",
        "cost": "Cost of sales",
        "gross": "Gross profit",
        "selling": "Selling and administrative expenses",
        "operating": "Operating profit 2.2, 3.2",
        "pretax": "Profit before income tax",
        "tax": "Income tax expense 4",
        "net": "Profit for the year",
    }
    rows = {name: _sage_row(source, statement_page, label) for name, label in labels.items()}
    proposals: list[Proposal] = []
    for column, year in enumerate(SAGE_YEARS):
        period = normalise_period(
            f"year ended 30 September {year}", period_type=PeriodType.DURATION
        )
        revenue = _sage_cell(rows["revenue"], column)
        gross = _sage_cell(rows["gross"], column)
        operating = _sage_cell(rows["operating"], column)
        net = _sage_cell(rows["net"], column)
        for metric_id, value, quote, parts, stated in (
            (
                "gross_profit",
                gross,
                rows["gross"].quote,
                (revenue, _sage_cell(rows["cost"], column)),
                gross,
            ),
            (
                "ebit",
                operating,
                rows["operating"].quote,
                (gross, _sage_cell(rows["selling"], column)),
                operating,
            ),
            (
                "net_income",
                net,
                rows["net"].quote,
                (_sage_cell(rows["pretax"], column), _sage_cell(rows["tax"], column)),
                net,
            ),
        ):
            fact = _currency_fact(
                source=source,
                page_number=statement_page,
                metric_id=metric_id,
                quote=quote,
                period=period,
                value=value,
                currency="GBP",
                engagement_id=SAGE_ENGAGEMENT,
                entity_id=SAGE_ENTITY,
                registry=registry,
                run_at=run_at,
            )
            proposals.append(
                Proposal(
                    company="Sage",
                    label=source.label,
                    fact=fact,
                    source=source,
                    reconciliation=TableReconciliation(
                        rows=parts, stated_total=stated, tolerance=ZERO
                    ),
                )
            )

    cash_page = find_page(source.index, SAGE_INVESTING)
    cash_labels = {
        "acquisition": "Acquisition of subsidiaries, net of cash acquired 14.1",
        "intangibles": "Purchases of intangible assets",
        "ppe": "Purchases of property, plant and equipment 7",
        "equity": "Purchase of equity investment",
        "disposals": "Proceeds from disposals of property, plant and equipment 7",
        "interest": "Interest received",
        "investing": "Net cash used in investing activities",
    }
    cash_rows = {name: _sage_row(source, cash_page, label) for name, label in cash_labels.items()}
    for column, year in enumerate(SAGE_YEARS):
        period = normalise_period(
            f"year ended 30 September {year}", period_type=PeriodType.DURATION
        )
        parts = tuple(
            _sage_cell(cash_rows[name], column)
            for name in ("acquisition", "intangibles", "ppe", "equity", "disposals", "interest")
        )
        capex = spend_cell(
            cash_rows["ppe"].cells[column],
            unit=Unit.CURRENCY,
            currency="GBP",
            scale=SCALE,
        )
        fact = _currency_fact(
            source=source,
            page_number=cash_page,
            metric_id="capex",
            quote=cash_rows["ppe"].quote,
            period=period,
            value=capex,
            currency="GBP",
            engagement_id=SAGE_ENGAGEMENT,
            entity_id=SAGE_ENTITY,
            registry=registry,
            run_at=run_at,
        )
        proposals.append(
            Proposal(
                company="Sage",
                label=source.label,
                fact=fact,
                source=source,
                reconciliation=TableReconciliation(
                    rows=parts,
                    stated_total=_sage_cell(cash_rows["investing"], column),
                    tolerance=ZERO,
                ),
            )
        )

    debt_page = source.index.page(find_page(source.index, SAGE_NET_DEBT))
    start = debt_page.text.find(SAGE_NET_DEBT)
    stop = debt_page.text.find(".", start)
    if start < 0 or stop < 0:
        raise FactsError("the net-debt sentence is not on its page")
    figure = narrative_figure(
        debt_page.text[start : stop + 1],
        r"Group net debt was £([\d,]+)m",
        unit=Unit.CURRENCY,
        currency="GBP",
        scale=SCALE,
    )
    fact = page_fact(
        page=debt_page,
        doc_id=source.manifest.doc_id,
        quote=figure.quote,
        metric_id="net_debt",
        period=normalise_period("30 September 2025", period_type=PeriodType.INSTANT),
        value=figure.value,
        unit=Unit.CURRENCY,
        currency="GBP",
        scale=SCALE,
        extraction_method=ExtractionMethod.TEXT,
        extractor_version="pdf-text-1",
        registry_version=registry.version,
        client_id=CLIENT_ID,
        engagement_id=SAGE_ENGAGEMENT,
        entity_id=SAGE_ENTITY,
        created_at=run_at,
        created_by=CREATED_BY,
    )
    proposals.append(
        Proposal(company="Sage", label=source.label, fact=fact, source=source, reconciliation=None)
    )
    return proposals


def build(registry: MetricRegistry, *, run_at: datetime) -> tuple[Proposal, ...]:
    workday = load_pdf_source("Workday", "10-K PDF rendition", WORKDAY_PDF)
    sage = load_pdf_source("Sage", "Annual Report and Accounts FY25", SAGE_PDF)
    proposals = workday_proposals(workday, registry, run_at=run_at) + sage_proposals(
        sage, registry, run_at=run_at
    )
    if len(proposals) != NEW_FACTS:
        raise FactsError(f"the builders produced {len(proposals)} facts, expected {NEW_FACTS}")
    fact_ids = {proposal.fact.fact_id for proposal in proposals}
    if len(fact_ids) != len(proposals):
        raise FactsError("the builders produced a repeated fact id")
    return tuple(proposals)


def _write(proposal: Proposal, registry: MetricRegistry, store: FactStore) -> WriteOutcome:
    return write_fact(
        proposal.fact,
        index=proposal.source.index,
        store=store,
        registry=registry,
        reconciliation=proposal.reconciliation,
    )


def expected_fact(proposal: Proposal, registry: MetricRegistry) -> Fact:
    return approve(_write(proposal, registry, MemoryFactStore()).fact)


def require_same(stored: Fact, expected: Fact) -> None:
    if stored == expected:
        return
    left = stored.model_dump()
    right = expected.model_dump()
    differences = [
        f"{name}: stored {left.get(name)!r} != expected {right.get(name)!r}"
        for name in sorted(set(left) | set(right))
        if left.get(name) != right.get(name)
    ]
    raise FactsError(
        f"{stored.fact_id}: stored row differs from the rebuilt proposal; " + "; ".join(differences)
    )


def seed(
    proposals: tuple[Proposal, ...], registry: MetricRegistry, store: FactStore
) -> list[Seeded]:
    """Write the missing facts and re-verify every stored one; never update or delete."""
    results: list[Seeded] = []
    for proposal in proposals:
        expected = expected_fact(proposal, registry)
        stored = store.get(proposal.fact.fact_id)
        written = False
        if stored is None:
            outcome = _write(proposal, registry, store)
            store.mark_approved(outcome.fact.fact_id)
            stored = store.get(outcome.fact.fact_id)
            if stored is None:
                raise FactsError(f"{outcome.fact.fact_id}: the written fact vanished")
            written = True
        require_same(stored, expected)
        assert_exportable(stored)
        results.append(Seeded(proposal=proposal, stored=stored, written=written))
    return results


def _raw_document_hashes() -> dict[UUID, str]:
    hashes: dict[UUID, str] = {}
    for file in (INTUIT_HTM, WORKDAY_HTM):
        sha256, _ = hash_file(EDGAR / file)
        hashes[doc_id_for(sha256)] = sha256
    return hashes


def _check_fifty(
    facts: tuple[Fact, ...],
    *,
    pages: dict[UUID, PdfSource],
    ixbrl: dict[UUID, IxbrlDocument],
) -> tuple[int, int]:
    if len(facts) != EXPECTED_TOTAL:
        raise FactsError(f"the ledger holds {len(facts)} rows, expected {EXPECTED_TOTAL}")
    page_count = 0
    xbrl_count = 0
    for fact in facts:
        if fact.status is not FactStatus.APPROVED:
            raise FactsError(f"{fact.fact_id}: status is {fact.status.value}, not approved")
        if not fact.evidence_verified or not fact.exportable:
            raise FactsError(f"{fact.fact_id}: the evidence is not verified and exportable")
        if fact.extraction_method is ExtractionMethod.XBRL:
            document = ixbrl.get(fact.source_doc_id)
            if document is None:
                raise FactsError(f"{fact.fact_id}: no filing for document {fact.source_doc_id}")
            if not document.resolve(fact.source_locator or ""):
                raise FactsError(f"{fact.fact_id}: locator does not resolve")
            xbrl_count += 1
            continue
        source = pages.get(fact.source_doc_id)
        if source is None:
            raise FactsError(f"{fact.fact_id}: no page source for document {fact.source_doc_id}")
        verification = verify_fact(fact, source.index)
        if not verification.passed:
            raise FactsError(
                f"{fact.fact_id}: page evidence failed: "
                + "; ".join(defect.detail for defect in verification.defects)
            )
        page_count += 1
    return page_count, xbrl_count


def _render(facts: tuple[Fact, ...], pages: dict[UUID, PdfSource]) -> list[Rendered]:
    rendered: list[Rendered] = []
    seen: set[tuple[UUID, int]] = set()
    for fact in facts:
        if fact.extraction_method is ExtractionMethod.XBRL or fact.source_page is None:
            continue
        key = (fact.source_doc_id, fact.source_page)
        if key in seen:
            continue
        seen.add(key)
        source = pages[fact.source_doc_id]
        png, width, height = render_page(source.path, fact.source_page)
        if not png.startswith(b"\x89PNG\r\n\x1a\n"):
            raise FactsError(f"{source.path.name} page {fact.source_page}: not a PNG")
        rendered.append(
            Rendered(
                company=source.company,
                file=source.path.name,
                page=fact.source_page,
                png_bytes=len(png),
                width=width,
                height=height,
            )
        )
    return sorted(rendered, key=lambda item: (item.company, item.file, item.page))


def _document_label(doc_id: UUID) -> tuple[int, str]:
    key = str(doc_id)[:8]
    if key not in LABELS:
        raise FactsError(f"unexpected document {doc_id}")
    return LABELS[key]


def _period_text(fact: Fact) -> str:
    if fact.instant is not None:
        return fact.instant.isoformat()
    return f"{fact.period_start} to {fact.period_end}"


def _rows(facts: tuple[Fact, ...], hashes: dict[UUID, str]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for fact in sorted(
        facts,
        key=lambda item: (
            _document_label(item.source_doc_id)[0],
            item.metric_id,
            item.period_start or item.instant or date(1900, 1, 1),
            str(item.fact_id),
        ),
    ):
        _, label = _document_label(fact.source_doc_id)
        rows.append(
            {
                "company": label,
                "metric_id": fact.metric_id,
                "period": _period_text(fact),
                "value": str(fact.value),
                "unit": fact.unit.value,
                "currency": fact.currency,
                "basis": fact.basis.value,
                "method": fact.extraction_method.value,
                "page": fact.source_page,
                "locator": fact.source_locator,
                "evidence_sha256": hashes[fact.source_doc_id],
                "status": fact.status.value,
                "exportable": fact.exportable,
                "fact_id": str(fact.fact_id),
            }
        )
    return rows


def _report(
    *,
    run_at: datetime,
    seeded: list[Seeded],
    facts: tuple[Fact, ...],
    hashes: dict[UUID, str],
    page_count: int,
    xbrl_count: int,
    rendered: list[Rendered],
) -> str:
    written = sum(1 for item in seeded if item.written)
    rows = _rows(facts, hashes)
    counts: dict[str, list[int]] = {}
    for row in rows:
        pair = counts.setdefault(str(row["company"]), [0, 0])
        pair[0 if row["method"] != "xbrl" else 1] += 1
    lines = [
        "# P1-20 - fifty verified facts across the three D2 filings",
        "",
        f"Run {run_at.isoformat()}. The live ledger holds **{len(facts)} approved, "
        f"exportable facts**: {len(rows)} listed below. This run wrote {written} and "
        f"found {len(seeded) - written} already present. Seeded instant "
        f"`{SEEDED_AT.isoformat()}`; the connection URL is not recorded.",
        "",
        "Every row entered through `write_fact`: page-derived facts carry a page, "
        "quote, character offsets and a bbox built from the quote's word boxes; XBRL "
        "facts carry a locator the write path resolved against the parsed filing. "
        "The evidence sha256 is the hash of the source document the row cites; the "
        "row's `source_doc_id` is the UUIDv5 over that hash.",
        "",
        "| Company and document | Page facts | XBRL facts |",
        "|---|---:|---:|",
    ]
    for label in [name for _, name in sorted(LABELS.values())]:
        page, xbrl = counts.get(label, [0, 0])
        lines.append(f"| {label} | {page} | {xbrl} |")
    lines += [
        "",
        "## The fifty facts",
        "",
        "| # | Company | Metric | Period | Value | Unit | Currency | Basis | "
        "Method | Page / locator | Evidence sha256 | Status | Fact id |",
        "|---:|---|---|---|---:|---|---|---|---|---|---|---|---|",
    ]
    for index, row in enumerate(rows, start=1):
        where = f"`{row['locator']}`" if row["locator"] is not None else f"p{row['page']}"
        lines.append(
            f"| {index} | {row['company']} | `{row['metric_id']}` | {row['period']} | "
            f"{Decimal(str(row['value'])):,} | {row['unit']} | {row['currency'] or '-'} | "
            f"{row['basis']} | {row['method']} | {where} | "
            f"`{str(row['evidence_sha256'])[:16]}...` | {row['status']} | "
            f"`{row['fact_id']}` |"
        )
    lines += [
        "",
        "## Evidence",
        "",
        f"- Page facts: **{page_count} / {page_count}** re-verified against their "
        "saved index - the quote sits at the recorded offsets and the recorded bbox "
        "contains the quote's first and last word.",
        f"- XBRL facts: **{xbrl_count} / {xbrl_count}** locators resolve in the filing they cite.",
        "- Table facts: the 17 new ones reconcile to the statement's own stated "
        "total with difference 0 at write time; the 12 pre-existing Intuit table "
        "facts were reconciled when they were written.",
        "",
        "## Rendered citations",
        "",
        "Every distinct page cited by the fifty rows was rendered once from its rendition:",
        "",
        "| Company | Document | Page | PNG bytes | Page size |",
        "|---|---|---:|---:|---|",
    ]
    for item in rendered:
        lines.append(
            f"| {item.company} | {item.file} | {item.page} | {item.png_bytes:,} | "
            f"{item.width:.1f} x {item.height:.1f} |"
        )
    lines += [
        "",
        "## Refusals proved offline",
        "",
        "- A fact whose page is outside the index is refused by `write_fact` with "
        "`source_page 999 is outside 1..2` (the index's own page count), and the "
        "builder refuses a page outside the plan before a fact exists "
        "(`tests/source_ledger/test_p1_facts_50.py`).",
        "- A document whose bytes no longer hash to the manifest is refused before "
        "any fact is built: `<file>: sha256/bytes ... do not match the manifest ...` "
        "(same test file).",
        "",
        "## Limits",
        "",
        "- The nine Workday PDF facts corroborate the nine Workday XBRL facts for "
        "the same series; they are a second observation from a distinct document, "
        "not a replacement.",
        "- Sage values are GBP and come from the issuer's Annual Report and "
        "Accounts, not from the image-only Companies House scan; no OCR was used.",
        "- No journal, review action or cockpit row was written by this run; the "
        "fact table is the only system of record touched.",
        "",
    ]
    return "\n".join(lines)


def _url_file() -> Path:
    return Path.home() / ".cddw" / "pg.url"


def main() -> int:
    run_at = datetime.now(UTC)
    if not _url_file().is_file():
        print(f"FAIL no {_url_file()}; the live ledger needs the connection URL")
        return 1
    registry = default_registry(published_at=SEEDED_AT)
    try:
        proposals = build(registry, run_at=SEEDED_AT)
        store = PgFactStore()
        seeded = seed(proposals, registry, store)
        facts = store.all()
        pages = {
            source.manifest.doc_id: source
            for source in (
                load_pdf_source("Intuit", "10-K PDF rendition", INTUIT_PDF),
                load_pdf_source("Workday", "10-K PDF rendition", WORKDAY_PDF),
                load_pdf_source("Sage", "Annual Report and Accounts FY25", SAGE_PDF),
            )
        }
        hashes = {doc_id: source.manifest.sha256 for doc_id, source in pages.items()}
        hashes.update(_raw_document_hashes())
        ixbrl = {
            doc_id_for(hash_file(EDGAR / INTUIT_HTM)[0]): parse_ixbrl(
                (EDGAR / INTUIT_HTM).read_bytes()
            ),
            doc_id_for(hash_file(EDGAR / WORKDAY_HTM)[0]): parse_ixbrl(
                (EDGAR / WORKDAY_HTM).read_bytes()
            ),
        }
        page_count, xbrl_count = _check_fifty(facts, pages=pages, ixbrl=ixbrl)
        rendered = _render(facts, pages)
    except FactsError as exc:
        print(f"FAIL {exc}")
        return 1
    OUT_MD.parent.mkdir(parents=True, exist_ok=True)
    OUT_MD.write_text(
        _report(
            run_at=run_at,
            seeded=seeded,
            facts=facts,
            hashes=hashes,
            page_count=page_count,
            xbrl_count=xbrl_count,
            rendered=rendered,
        ),
        encoding="utf-8",
    )
    OUT_JSON.write_text(
        json.dumps(
            {
                "run_at": run_at.isoformat(),
                "seeded_at": SEEDED_AT.isoformat(),
                "count": len(facts),
                "expected": EXPECTED_TOTAL,
                "new": NEW_FACTS,
                "written": sum(1 for item in seeded if item.written),
                "already_present": sum(1 for item in seeded if not item.written),
                "page_facts": page_count,
                "xbrl_facts": xbrl_count,
                "rendered": [
                    {
                        "company": item.company,
                        "file": item.file,
                        "page": item.page,
                        "png_bytes": item.png_bytes,
                        "width": item.width,
                        "height": item.height,
                    }
                    for item in rendered
                ],
                "facts": _rows(facts, hashes),
                "result": "passed",
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    for item in seeded:
        state = "written" if item.written else "already present"
        print(
            f"{item.stored.metric_id:>12} {_period_text(item.stored)} "
            f"{item.stored.value:>15} {item.stored.currency} {state}"
        )
    print(f"rows={len(facts)} page_verified={page_count} xbrl_resolved={xbrl_count}")
    print(f"wrote {OUT_MD.relative_to(ROOT)} and {OUT_JSON.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
