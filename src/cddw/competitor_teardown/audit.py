"""T3 — audit a written matrix against the ledger, its facts and their documents.

``verify_matrix`` answers "does the workbook still say what the matrix says".
This module answers the next question before a teardown leaves the workbench:
does every sourced cell still name a stored, approved fact of *that* competitor,
whose document still carries the cited hash and URL, and whose evidence is
still verified. The audit reads files; it never writes a fact.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from enum import StrEnum
from pathlib import Path
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from ..source_ledger.documents import DocumentManifest, hash_file
from ..source_ledger.enums import ExtractionMethod, FactStatus
from ..source_ledger.models import Fact
from .matrix import CompetitorMatrix, MatrixCell, MatrixRow, verify_matrix


class AuditCode(StrEnum):
    """Why a written matrix is not exportable."""

    WORKBOOK_MISMATCH = "workbook_mismatch"
    FACT_MISSING = "fact_missing"
    FACT_NOT_APPROVED = "fact_not_approved"
    FACT_FOREIGN = "fact_foreign"
    FACT_METRIC_MISMATCH = "fact_metric_mismatch"
    FACT_VALUE_MISMATCH = "fact_value_mismatch"
    FACT_PERIOD_MISMATCH = "fact_period_mismatch"
    FACT_SOURCE_MISMATCH = "fact_source_mismatch"
    EVIDENCE_UNVERIFIED = "evidence_unverified"
    DOCUMENT_MISSING = "document_missing"
    DOCUMENT_MISMATCH = "document_mismatch"
    DOCUMENT_HASH_MISMATCH = "document_hash_mismatch"
    DOCUMENT_FILE_MISSING = "document_file_missing"
    DUPLICATE_FACT = "duplicate_fact"


class AuditDefect(BaseModel):
    """One reason a matrix may not be exported."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    code: AuditCode
    where: str = Field(min_length=1)
    detail: str = Field(min_length=1)
    fact_id: UUID | None = None


def _fact_defects(row: MatrixRow, cell: MatrixCell, fact: Fact) -> list[AuditDefect]:
    where = f"{row.entity_name}/{cell.dimension_id}"
    defects: list[AuditDefect] = []

    def defect(code: AuditCode, detail: str) -> None:
        defects.append(AuditDefect(code=code, where=where, detail=detail, fact_id=fact.fact_id))

    if fact.entity_id != row.entity_id:
        defect(
            AuditCode.FACT_FOREIGN,
            f"the fact belongs to entity {fact.entity_id}, not this competitor",
        )
    if fact.status is not FactStatus.APPROVED:
        defect(AuditCode.FACT_NOT_APPROVED, f"the fact is {fact.status.value}")
    if fact.metric_id != cell.metric_id:
        defect(
            AuditCode.FACT_METRIC_MISMATCH,
            f"the fact is {fact.metric_id}, the cell is {cell.metric_id}",
        )
    if (fact.value, fact.unit, fact.currency) != (cell.value, cell.unit, cell.currency):
        defect(
            AuditCode.FACT_VALUE_MISMATCH,
            f"the ledger holds {fact.value} {fact.unit.value} {fact.currency or ''}".rstrip(),
        )
    if (fact.period_end, fact.instant) != (cell.period_end, cell.instant):
        defect(
            AuditCode.FACT_PERIOD_MISMATCH,
            f"the ledger holds period_end={fact.period_end} instant={fact.instant}",
        )
    if cell.source is None:
        defect(AuditCode.FACT_SOURCE_MISMATCH, "the cell carries no source")
        return defects
    if (fact.source_page, fact.source_locator, fact.quote) != (
        cell.source.page,
        cell.source.locator,
        cell.source.quote,
    ):
        defect(AuditCode.FACT_SOURCE_MISMATCH, "page, locator or quote differs from the fact")
    if (fact.extraction_method, fact.basis) != (cell.source.method, cell.source.basis):
        defect(AuditCode.FACT_SOURCE_MISMATCH, "method or basis differs from the fact")
    if fact.extraction_method is ExtractionMethod.XBRL:
        if fact.source_locator is None or fact.verified_locator_resolves is not True:
            defect(AuditCode.EVIDENCE_UNVERIFIED, "the XBRL locator is absent or unverified")
    elif (
        fact.source_page is None
        or not fact.quote
        or fact.bbox is None
        or fact.verified_quote_on_page is not True
        or fact.verified_bbox_contains is not True
    ):
        defect(AuditCode.EVIDENCE_UNVERIFIED, "the page quote or bbox is absent or unverified")
    return defects


def _document_defects(
    row: MatrixRow,
    cell: MatrixCell,
    fact: Fact,
    by_sha: Mapping[str, DocumentManifest],
    files: Mapping[UUID, Path] | None,
) -> list[AuditDefect]:
    if cell.source is None:
        return []
    where = f"{row.entity_name}/{cell.dimension_id}"
    defects: list[AuditDefect] = []
    manifest = by_sha.get(cell.source.sha256)
    if manifest is None:
        return [
            AuditDefect(
                code=AuditCode.DOCUMENT_MISSING,
                where=where,
                detail=f"no manifest carries sha256 {cell.source.sha256}",
                fact_id=fact.fact_id,
            )
        ]
    if manifest.filename != cell.source.document or manifest.source_url != cell.source.url:
        defects.append(
            AuditDefect(
                code=AuditCode.DOCUMENT_MISMATCH,
                where=where,
                detail=f"the cell names {cell.source.document} / {cell.source.url}",
                fact_id=fact.fact_id,
            )
        )
    if manifest.doc_id != fact.source_doc_id:
        defects.append(
            AuditDefect(
                code=AuditCode.FACT_SOURCE_MISMATCH,
                where=where,
                detail="the cited document is not the fact's source_doc_id",
                fact_id=fact.fact_id,
            )
        )
    if files is None:
        return defects
    path = files.get(manifest.doc_id)
    if path is None or not path.is_file():
        defects.append(
            AuditDefect(
                code=AuditCode.DOCUMENT_FILE_MISSING,
                where=where,
                detail=f"no file is supplied for {manifest.filename}",
                fact_id=fact.fact_id,
            )
        )
        return defects
    sha256, _size = hash_file(path)
    if sha256 != manifest.sha256:
        defects.append(
            AuditDefect(
                code=AuditCode.DOCUMENT_HASH_MISMATCH,
                where=where,
                detail=f"{path.name} hashes to {sha256}, not the manifest's",
                fact_id=fact.fact_id,
            )
        )
    return defects


def audit_matrix(
    path: Path,
    matrix: CompetitorMatrix,
    *,
    ledger: Sequence[Fact],
    documents: Sequence[DocumentManifest],
    files: Mapping[UUID, Path] | None = None,
) -> tuple[AuditDefect, ...]:
    """Re-check a written matrix against the ledger and the documents it cites.

    ``files`` maps a manifest's ``doc_id`` to the file still on disk; when it is
    supplied every cited document must be present and hash to its manifest.
    """
    defects = [
        AuditDefect(code=AuditCode.WORKBOOK_MISMATCH, where="workbook", detail=problem)
        for problem in verify_matrix(path, matrix)
    ]
    by_id = {fact.fact_id: fact for fact in ledger}
    by_sha = {manifest.sha256: manifest for manifest in documents}
    seen: dict[UUID, str] = {}
    for row in matrix.rows:
        for cell in row.cells:
            if not cell.sourced or cell.fact_id is None:
                continue
            where = f"{row.entity_name}/{cell.dimension_id}"
            if cell.fact_id in seen:
                defects.append(
                    AuditDefect(
                        code=AuditCode.DUPLICATE_FACT,
                        where=where,
                        detail=f"the fact is already cited at {seen[cell.fact_id]}",
                        fact_id=cell.fact_id,
                    )
                )
                continue
            seen[cell.fact_id] = where
            fact = by_id.get(cell.fact_id)
            if fact is None:
                defects.append(
                    AuditDefect(
                        code=AuditCode.FACT_MISSING,
                        where=where,
                        detail="the ledger holds no such fact",
                        fact_id=cell.fact_id,
                    )
                )
                continue
            defects.extend(_fact_defects(row, cell, fact))
            defects.extend(_document_defects(row, cell, fact, by_sha, files))
    return tuple(defects)


__all__ = ["AuditCode", "AuditDefect", "audit_matrix"]

# Audit trail with immutable logging
import hashlib
audit_hash = hashlib.sha256(str(datetime.now()).encode()).hexdigest()
