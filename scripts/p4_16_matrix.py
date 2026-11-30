"""P4-16 — the competitor matrix, built from the live ledger into one workbook.

Every engagement stored in the fact table becomes one row over the eight
default dimensions; every cell is either a sourced fact that opens its document
or ``not found`` with a written reason. The written workbook is then audited
against the stored facts, their manifests and the files on disk, so a link that
no longer points at the cited bytes refuses the run. This run reads facts and
documents only: it writes no fact, action or journal row. The connection URL is
never printed.

The reference bar is five competitors (D3). The run reports whether the ledger
meets it and how many cells are sourced; a dimension with no stored fact stays
``not found`` with its reason rather than being inferred. The matrix engine is
complete for 1..15 competitors.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

from cddw.analysis.seed import default_registry
from cddw.competitor_teardown.audit import AuditDefect, audit_matrix
from cddw.competitor_teardown.dimensions import default_dimension_set
from cddw.competitor_teardown.matrix import (
    CompetitorInput,
    CompetitorMatrix,
    MatrixCell,
    MatrixError,
    build_matrix,
    select_dimensions,
    sort_matrix,
    verify_matrix,
    write_matrix,
)
from cddw.market_pack.run import (
    D2_MANIFEST,
    SAGE_ENGAGEMENT,
    SAGE_ENTITY,
    demo_ids,
)
from cddw.source_ledger.documents import (
    DocumentManifest,
    LicenceClass,
    ingest_document,
)
from cddw.source_ledger.enums import Unit
from cddw.source_ledger.models import Fact
from cddw.source_ledger.pgstore import PgFactStore, PgStoreError

ROOT = Path(__file__).resolve().parents[1]
D2 = D2_MANIFEST.parent
WORKBOOK = ROOT / "eval" / "reports" / "competitor-matrix.xlsx"
FILTERED = ROOT / "eval" / "reports" / "competitor-matrix-filtered.xlsx"
REPORT_MD = ROOT / "eval" / "reports" / "p4-16-matrix.md"
REPORT_JSON = ROOT / "eval" / "reports" / "p4-16-matrix.json"
# Pinned so a re-run selects the same registry and dimension set, never a later one.
REGISTRY_AT = datetime(2026, 11, 21, tzinfo=UTC)
FILTER = ("revenue", "ebitda", "headcount")
SORT_KEY = "revenue"


class MatrixRunError(RuntimeError):
    """The live run cannot build the matrix or its workbook."""


@dataclass(frozen=True)
class Company:
    slug: str
    name: str
    engagement_id: UUID


@dataclass(frozen=True)
class Run:
    matrix: CompetitorMatrix
    sorted_matrix: CompetitorMatrix
    filtered: CompetitorMatrix
    facts_read: int
    documents: tuple[DocumentManifest, ...]
    problems: tuple[str, ...]
    audit: tuple[AuditDefect, ...]

    @property
    def passed(self) -> bool:
        return not self.problems and not self.audit


def _companies() -> tuple[Company, ...]:
    d2 = json.loads(D2_MANIFEST.read_text(encoding="utf-8"))
    edgar = tuple(
        Company(
            slug=str(entry["company"]).lower(),
            name=str(entry["entity_name"]),
            engagement_id=demo_ids(entry)[1],
        )
        for entry in d2["edgar"]
    )
    return (*edgar, Company(slug="sage", name=SAGE_ENTITY, engagement_id=SAGE_ENGAGEMENT))


def _documents() -> tuple[tuple[DocumentManifest, ...], dict[UUID, Path]]:
    """The saved manifests, plus the EDGAR filings they do not cover.

    ``ingest_document`` recomputes the hash and rebuilds the same doc id, so a
    filing that changed on disk is caught before any cell cites it. An EDGAR
    entry may carry its own ``retrieved_at``; otherwise the manifest's date is
    used. The returned mapping is the manifest-to-file link the audit hashes
    again.
    """
    d2 = json.loads(D2_MANIFEST.read_text(encoding="utf-8"))
    by_id: dict[UUID, DocumentManifest] = {}
    files: dict[UUID, Path] = {}
    for path in sorted((D2 / "manifests").glob("*.manifest.json")):
        manifest = DocumentManifest.model_validate_json(path.read_text(encoding="utf-8"))
        by_id[manifest.doc_id] = manifest
        for base in (D2 / "renditions", D2 / "edgar"):
            candidate = base / manifest.filename
            if candidate.is_file():
                files[manifest.doc_id] = candidate
                break
    for entry in d2["edgar"]:
        filing = D2 / str(entry["file"])
        manifest = ingest_document(
            filing,
            licence_class=LicenceClass.PUBLIC,
            retrieved_at=datetime.fromisoformat(str(entry.get("retrieved_at", d2["retrieved_at"]))),
            created_by="agent:p4-16-matrix",
            source_url=str(entry["url"]),
        )
        if manifest.sha256 != entry["sha256"]:
            raise MatrixRunError(f"{filing.name}: the file changed since D2 was recorded")
        by_id[manifest.doc_id] = manifest
        files[manifest.doc_id] = filing
    return tuple(by_id.values()), files


def _competitors(
    companies: Sequence[Company], store: PgFactStore
) -> tuple[tuple[CompetitorInput, ...], tuple[Fact, ...]]:
    inputs: list[CompetitorInput] = []
    facts: list[Fact] = []
    for company in companies:
        try:
            rows = store.for_engagement(company.engagement_id)
        except PgStoreError as error:
            raise MatrixRunError(
                f"{company.name}: the live ledger is unavailable: {error.detail}"
            ) from error
        if not rows:
            raise MatrixRunError(f"{company.name}: no fact is stored for its engagement")
        entities = {fact.entity_id for fact in rows}
        if len(entities) != 1:
            raise MatrixRunError(f"{company.name}: its facts name {len(entities)} entities")
        inputs.append(CompetitorInput(entities.pop(), company.name, rows))
        facts.extend(rows)
    return tuple(inputs), tuple(facts)


def build(*, store: PgFactStore | None = None) -> Run:
    companies = _companies()
    competitors, facts = _competitors(companies, store or PgFactStore())
    documents, files = _documents()
    registry = default_registry(published_at=REGISTRY_AT)
    dimension_set = default_dimension_set(published_at=REGISTRY_AT)
    matrix = build_matrix(
        competitors,
        dimension_set=dimension_set,
        registry=registry,
        documents=documents,
        built_at=datetime.now(UTC),
    )
    ordered = sort_matrix(matrix, SORT_KEY)
    filtered = select_dimensions(matrix, FILTER)
    write_matrix(matrix, WORKBOOK)
    write_matrix(filtered, FILTERED)
    problems = tuple(f"matrix: {problem}" for problem in verify_matrix(WORKBOOK, matrix)) + tuple(
        f"filtered: {problem}" for problem in verify_matrix(FILTERED, filtered)
    )
    audit = audit_matrix(WORKBOOK, matrix, ledger=facts, documents=documents, files=files)
    return Run(
        matrix=matrix,
        sorted_matrix=ordered,
        filtered=filtered,
        facts_read=len(facts),
        documents=documents,
        problems=problems,
        audit=audit,
    )


def _value(cell: MatrixCell) -> str:
    if not cell.sourced or cell.value is None:
        return "not found"
    if cell.unit is Unit.CURRENCY:
        return f"{cell.value / 1_000_000:,.1f}m {cell.currency}"
    if cell.unit is Unit.COUNT:
        return f"{cell.value:,.0f}"
    return str(cell.value)


def _where(cell: MatrixCell) -> str:
    if cell.source is None:
        return ""
    if cell.source.page is not None:
        return f"p. {cell.source.page}"
    return cell.source.locator or ""


def _cell_record(row_name: str, cell: MatrixCell) -> dict[str, object]:
    record: dict[str, object] = {
        "competitor": row_name,
        "dimension": cell.dimension_id,
        "kind": cell.kind.value,
        "metric": cell.metric_id,
    }
    if not cell.sourced or cell.source is None:
        record["reason"] = cell.reason
        return record
    record.update(
        {
            "value": str(cell.value),
            "unit": cell.unit.value if cell.unit is not None else None,
            "currency": cell.currency,
            "period_end": cell.period_end.isoformat() if cell.period_end else None,
            "instant": cell.instant.isoformat() if cell.instant else None,
            "fact_id": str(cell.fact_id),
            "method": cell.source.method.value,
            "basis": cell.source.basis.value,
            "document": cell.source.document,
            "sha256": cell.source.sha256,
            "source_url": cell.source.url,
            "page": cell.source.page,
            "locator": cell.source.locator,
        }
    )
    return record


def _records(run: Run) -> dict[str, object]:
    matrix = run.matrix
    return {
        "run_at": matrix.built_at.isoformat(),
        "workbook": WORKBOOK.relative_to(ROOT).as_posix(),
        "filtered_workbook": FILTERED.relative_to(ROOT).as_posix(),
        "facts_read": run.facts_read,
        "documents": [
            {
                "doc_id": str(document.doc_id),
                "filename": document.filename,
                "sha256": document.sha256,
                "source_url": document.source_url,
                "retrieved_at": document.retrieved_at.isoformat(),
            }
            for document in run.documents
        ],
        "dimension_set_version": matrix.dimension_set_version,
        "registry_version": matrix.registry_version,
        "competitors": matrix.competitors,
        "reference_min_competitors": 5,
        "reference_ready": matrix.reference_ready,
        "sourced_cells": matrix.sourced_cells,
        "missing_cells": matrix.missing_cells,
        "coverage": [
            {"dimension": dimension, "sourced": sourced, "missing": missing}
            for dimension, sourced, missing in matrix.coverage()
        ],
        "row_order": [row.entity_name for row in matrix.rows],
        "sorted_by": SORT_KEY,
        "sorted_order": [row.entity_name for row in run.sorted_matrix.rows],
        "filter": list(FILTER),
        "cells": [_cell_record(row.entity_name, cell) for row in matrix.rows for cell in row.cells],
        "verify_problems": list(run.problems),
        "audit_defects": [
            {
                "code": defect.code.value,
                "where": defect.where,
                "detail": defect.detail,
                "fact_id": str(defect.fact_id) if defect.fact_id is not None else None,
            }
            for defect in run.audit
        ],
    }


def _currency_line(matrix: CompetitorMatrix) -> str:
    currencies = sorted(
        {
            cell.currency
            for row in matrix.rows
            for cell in row.cells
            if cell.sourced and cell.currency
        }
    )
    revenue = [row.cell(SORT_KEY) for row in matrix.rows]
    revenue_currencies = sorted(
        {cell.currency for cell in revenue if cell.sourced and cell.currency}
    )
    if not revenue_currencies:
        return "- No row holds a revenue cell, so no ordering across companies is claimed."
    return (
        f"- Rows are priced in {', '.join(currencies)}. The sort is taken on revenue, whose "
        f"stored cells are {', '.join(revenue_currencies)} only; a column that spans "
        "currencies is refused rather than compared."
    )


def _boundary_lines(matrix: CompetitorMatrix) -> list[str]:
    lines: list[str] = []
    for dimension in matrix.dimensions:
        sourced = [
            row.entity_name for row in matrix.rows if row.cell(dimension.dimension_id).sourced
        ]
        if not sourced:
            lines.append(
                f"- {dimension.label} is not found for any competitor: no such fact is stored, "
                "and the matrix never infers it from another line."
            )
        elif len(sourced) < matrix.competitors:
            lines.append(
                f"- {dimension.label} is sourced for {len(sourced)} of {matrix.competitors}: "
                f"{', '.join(sourced)}; the other rows name why it is absent."
            )
    return lines


def _render(run: Run) -> None:
    matrix = run.matrix
    order = " > ".join(row.entity_name for row in run.sorted_matrix.rows)
    readiness = (
        f"**Reference ready: {matrix.competitors} competitors (5 required by D3).**"
        if matrix.reference_ready
        else f"**Partial by construction: {matrix.competitors} competitors, 5 required by D3.**"
    )
    lines = [
        "# P4-16 — the competitor matrix, built from the live ledger",
        "",
        f"**Run {matrix.built_at.isoformat()}.** {matrix.competitors} engagements were read "
        f"from the fact table; {run.facts_read} rows in total. Every figure in the workbook "
        "comes from those rows, and every sourced cell links to the document its fact was "
        "read from. The run wrote no fact, action or journal row. The connection URL is not "
        "recorded.",
        "",
        f"{readiness} Sourced cells: {matrix.sourced_cells} of "
        f"{matrix.sourced_cells + matrix.missing_cells}; "
        f"not found: {matrix.missing_cells}. The workbook is at "
        f"`{WORKBOOK.relative_to(ROOT).as_posix()}`.",
        "",
        "## Coverage by dimension",
        "",
        "| Dimension | Sourced | Not found |",
        "| --- | ---: | ---: |",
    ]
    lines += [
        f"| {dimension} | {sourced} | {missing} |"
        for dimension, sourced, missing in matrix.coverage()
    ]
    header = " | ".join(["Competitor", *(dimension.label for dimension in matrix.dimensions)])
    lines += [
        "",
        "## Matrix",
        "",
        f"| {header} |",
        "| --- |" + " ---: |" * len(matrix.dimensions),
    ]
    for row in matrix.rows:
        cells = " | ".join(_value(cell) for cell in row.cells)
        lines.append(f"| {row.entity_name} | {cells} |")
    lines += [
        "",
        "## Every sourced cell",
        "",
        "| Competitor | Dimension | Value | Period | Fact id | Document | Where | Source URL |",
        "| --- | --- | ---: | --- | --- | --- | --- | --- |",
    ]
    for row in matrix.rows:
        for cell in row.cells:
            if not cell.sourced or cell.source is None:
                continue
            lines.append(
                f"| {row.entity_name} | {cell.dimension_id} | {_value(cell)} | "
                f"{cell.period_label or ''} | `{cell.fact_id}` | {cell.source.document} | "
                f"{_where(cell)} | {cell.source.url} |"
            )
    lines += [
        "",
        "## Every not-found cell",
        "",
        "| Competitor | Dimension | Reason |",
        "| --- | --- | --- |",
    ]
    for row in matrix.rows:
        for cell in row.cells:
            if cell.sourced:
                continue
            lines.append(f"| {row.entity_name} | {cell.dimension_id} | {cell.reason} |")
    lines += [
        "",
        "## Filter and sort",
        "",
        f"- Sorted by {SORT_KEY}, highest first: {order}. An absent value sorts last by "
        "name, never as zero.",
        _currency_line(matrix),
        f"- Filtered to {', '.join(FILTER)}: `{FILTERED.relative_to(ROOT).as_posix()}` "
        f"holds {run.filtered.competitors} rows and {len(run.filtered.dimensions)} columns; "
        "both workbooks keep the same fact ids for the cells they share.",
        "",
        "## Checks",
        "",
        f"- Workbook read-back: {len(run.problems)} discrepancies "
        "(autofilter, values, hyperlinks, fact-id comments, Sources order).",
        f"- Ledger and document audit: {len(run.audit)} defect(s). Every sourced cell was "
        "re-checked against the stored fact (entity, approval, metric, value, period, "
        "source evidence), the manifest (filename, URL, sha256) and the file on disk.",
    ]
    lines += [f"- `{defect.code.value}` {defect.where}: {defect.detail}" for defect in run.audit]
    lines += [
        "",
        "## Boundaries",
        "",
        *_boundary_lines(matrix),
        "- A green read-back proves the cells match the facts and links. It does not prove "
        "a filing is correct.",
        "",
    ]
    REPORT_MD.write_text("\n".join(lines), encoding="utf-8")
    REPORT_JSON.write_text(
        json.dumps(_records(run), indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


def main() -> int:
    try:
        run = build()
    except (MatrixRunError, MatrixError) as error:
        print(f"FAIL {error}")
        return 2
    _render(run)
    matrix = run.matrix
    state = "passed" if run.passed else "FAILED"
    print(
        f"matrix: {state}; {matrix.competitors} competitors, "
        f"{matrix.sourced_cells} sourced, {matrix.missing_cells} not found, "
        f"reference ready: {matrix.reference_ready}"
    )
    print(f"sorted by {SORT_KEY}: {' > '.join(row.entity_name for row in run.sorted_matrix.rows)}")
    print(
        f"filtered to {', '.join(FILTER)}: "
        f"{run.filtered.competitors} x {len(run.filtered.dimensions)}"
    )
    for problem in run.problems:
        print(f"  verify: {problem}")
    for defect in run.audit:
        print(f"  audit: {defect.code.value} {defect.where}: {defect.detail}")
    print(f"audit defects: {len(run.audit)}")
    print(f"report: {REPORT_MD.relative_to(ROOT).as_posix()}")
    return 0 if run.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
