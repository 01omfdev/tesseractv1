"""T5 — the export gate: re-verify every citation before a workbook leaves.

The gate reads the built workbook rather than trusting the builder. It takes
every fact id named in an input-cell comment, a ``Sections`` statement comment
or a ``_Source_Ledger`` row and checks it against the ledger, the document
manifest and the file on disk. An unreadable row, a missing comment, a changed
hash, a visible source sheet or an unverifiable locator is a defect, not a row
to skip: the gate fails closed and reports all of them.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from pathlib import Path
from uuid import UUID
from zipfile import BadZipFile

from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException
from openpyxl.workbook.workbook import Workbook
from openpyxl.worksheet.worksheet import Worksheet
from pydantic import BaseModel, ConfigDict, Field

from ..market_pack.one_page import PageBuild, PageError
from ..market_pack.pack import MarketPack, statement_fact_ids
from ..market_pack.partial import PartialBuild
from ..source_ledger.documents import DocumentIngestError, DocumentManifest, hash_file
from ..source_ledger.enums import FactStatus
from ..source_ledger.index import DocumentIndex
from ..source_ledger.ixbrl import IxbrlDocument, parse_ixbrl
from ..source_ledger.models import Fact
from ..source_ledger.verify import VerificationError, verify_fact
from .footnotes import FootnoteError, footnote_text
from .sheet_page import (
    FIRST_DATA_ROW,
    SECTION_FIRST_ROW,
    SECTION_HEADERS,
    SOURCE_HEADERS,
    StatementRow,
    parse_fact_ids,
)


class GateCode(StrEnum):
    """Why the export was refused."""

    WORKBOOK_UNREADABLE = "workbook_unreadable"
    WORKBOOK_SHAPE = "workbook_shape"
    SOURCE_SHEET_VISIBLE = "source_sheet_visible"
    STATEMENT_UNSOURCED = "statement_unsourced"
    STATEMENT_UNRESOLVED = "statement_unresolved"
    STATEMENT_ROW_MISMATCH = "statement_row_mismatch"
    FOOTNOTE_MISMATCH = "footnote_mismatch"
    SOURCE_HEADER_MISSING = "source_header_missing"
    SOURCE_ROW_UNREADABLE = "source_row_unreadable"
    SOURCE_ROW_MISMATCH = "source_row_mismatch"
    UNEXPECTED_SOURCE_ROW = "unexpected_source_row"
    DUPLICATE_SOURCE_ROW = "duplicate_source_row"
    MISSING_SOURCE_ROW = "missing_source_row"
    COMMENT_MISSING = "comment_missing"
    COMMENT_MALFORMED = "comment_malformed"
    COMMENT_FACT_MISMATCH = "comment_fact_mismatch"
    CELL_VALUE_MISMATCH = "cell_value_mismatch"
    UNEXPECTED_CITATION = "unexpected_citation"
    FACT_MISSING = "fact_missing"
    FACT_NOT_APPROVED = "fact_not_approved"
    LEDGER_DUPLICATE = "ledger_duplicate"
    DOCUMENT_MISSING = "document_missing"
    DOCUMENT_DUPLICATE = "document_duplicate"
    DOCUMENT_HASH_MISMATCH = "document_hash_mismatch"
    LOCATOR_MISSING = "locator_missing"
    LOCATOR_UNSUPPORTED = "locator_unsupported"
    LOCATOR_UNRESOLVED = "locator_unresolved"


class ExportDefect(BaseModel):
    """One reason the artefact may not leave the workbench."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    code: GateCode
    where: str = Field(min_length=1)
    detail: str = Field(min_length=1)
    fact_id: UUID | None = None


class ExportGate(BaseModel):
    """The complete defect list; an empty list is the only exportable result."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    defects: tuple[ExportDefect, ...] = ()

    @property
    def ok(self) -> bool:
        return not self.defects

    def require_exportable(self) -> None:
        """Raise with the full list instead of letting a caller export."""
        if self.defects:
            raise ExportRefused(self.defects)


class ExportRefused(RuntimeError):
    """The gate found evidence that no longer supports the artefact."""

    def __init__(self, defects: tuple[ExportDefect, ...]) -> None:
        super().__init__(f"export refused: {len(defects)} defect(s)")
        self.defects = defects


class EvidenceDocument(BaseModel):
    """A manifest and the file it is supposed to describe, still on disk.

    ``index`` is the saved page index for a PDF whose facts are page-evidenced.
    Without it a page fact has no verifier, and the gate refuses it.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    manifest: DocumentManifest
    path: Path
    index: DocumentIndex | None = None


@dataclass
class _DocumentState:
    document: EvidenceDocument
    digest: str | None = None
    digest_checked: bool = False
    parsed: IxbrlDocument | None = None
    parse_error: str | None = None
    parse_checked: bool = False


@dataclass
class _Cited:
    fact_id: UUID
    where: str


def _load(workbook: Path, defects: list[ExportDefect]) -> Workbook | None:
    try:
        return load_workbook(workbook)
    except (OSError, ValueError, KeyError, InvalidFileException, BadZipFile) as error:
        defects.append(
            ExportDefect(
                code=GateCode.WORKBOOK_UNREADABLE,
                where=workbook.name,
                detail=f"the workbook cannot be read: {error}",
            )
        )
        return None


def _expected_cells(build: PageBuild | PartialBuild) -> dict[str, Fact]:
    if isinstance(build, PartialBuild):
        cells: dict[str, Fact] = {}
        for offset, row in enumerate(build.rows):
            for column, fact in enumerate(row.facts, start=2):
                if fact is not None:
                    cells[_coordinate(FIRST_DATA_ROW + offset, column)] = fact
        return cells
    cells = {}
    for offset, series in enumerate(build.series):
        for column, fact in enumerate(series.facts, start=2):
            cells[_coordinate(FIRST_DATA_ROW + offset, column)] = fact
    single_row = FIRST_DATA_ROW + len(build.series)
    for offset, single in enumerate(build.singles):
        fact = single.fact
        if fact.period_end is None:
            raise PageError(f"{single.label}: the fact has no period end")
        column = 2 + build.periods.index(fact.period_end)
        cells[_coordinate(single_row + offset, column)] = fact
    return cells


def _coordinate(row: int, column: int) -> str:
    if column <= 26:
        letters = chr(ord("A") + column - 1)
    else:
        letters = chr(ord("A") + (column - 1) // 26 - 1) + chr(ord("A") + (column - 1) % 26)
    return f"{letters}{row}"


def _comment_fields(text: str) -> dict[str, str]:
    fields: dict[str, str] = {}
    for line in text.splitlines():
        key, separator, value = line.partition(":")
        if separator and key.strip():
            fields[key.strip().casefold()] = value.strip()
    return fields


def _check_comments(
    market: Worksheet,
    expected: dict[str, Fact],
    defects: list[ExportDefect],
    cited: dict[UUID, _Cited],
) -> None:
    for coordinate, fact in expected.items():
        cell = market[coordinate]
        if cell.comment is None or not cell.comment.text.strip():
            defects.append(
                ExportDefect(
                    code=GateCode.COMMENT_MISSING,
                    where=f"Market!{coordinate}",
                    detail=f"the input cell cites no fact; expected {fact.fact_id}",
                    fact_id=fact.fact_id,
                )
            )
        else:
            fields = _comment_fields(cell.comment.text)
            raw = fields.get("fact_id")
            if raw is None:
                defects.append(
                    ExportDefect(
                        code=GateCode.COMMENT_MALFORMED,
                        where=f"Market!{coordinate}",
                        detail="the comment has no fact_id line",
                        fact_id=fact.fact_id,
                    )
                )
            else:
                try:
                    found = UUID(raw)
                except ValueError:
                    defects.append(
                        ExportDefect(
                            code=GateCode.COMMENT_MALFORMED,
                            where=f"Market!{coordinate}",
                            detail=f"the comment's fact_id is not a UUID: {raw!r}",
                            fact_id=fact.fact_id,
                        )
                    )
                else:
                    if found != fact.fact_id:
                        defects.append(
                            ExportDefect(
                                code=GateCode.COMMENT_FACT_MISMATCH,
                                where=f"Market!{coordinate}",
                                detail=f"the comment names {found}; the cell cites {fact.fact_id}",
                                fact_id=fact.fact_id,
                            )
                        )
                    cited.setdefault(
                        found,
                        _Cited(fact_id=found, where=f"Market!{coordinate} comment"),
                    )

        value = cell.value
        try:
            shown = Decimal(str(value))
        except (InvalidOperation, ValueError):
            shown = None
        millions = fact.value / Decimal(1_000_000)
        if shown is None or shown != millions:
            currency = fact.currency or ""
            defects.append(
                ExportDefect(
                    code=GateCode.CELL_VALUE_MISMATCH,
                    where=f"Market!{coordinate}",
                    detail=f"the cell shows {value!r}; the cited fact is {millions} {currency} m",
                    fact_id=fact.fact_id,
                )
            )

    for row in market.iter_rows():
        for cell in row:
            if cell.comment is None or "fact_id:" not in cell.comment.text:
                continue
            if cell.coordinate not in expected:
                defects.append(
                    ExportDefect(
                        code=GateCode.UNEXPECTED_CITATION,
                        where=f"Market!{cell.coordinate}",
                        detail="a commented cell cites a fact the build does not place here",
                    )
                )


def _expected_statements(
    pack: MarketPack,
    build: PageBuild | PartialBuild,
    defects: list[ExportDefect],
) -> tuple[StatementRow, ...]:
    expected: list[StatementRow] = []
    ordinal = 0
    by_id = {fact.fact_id: fact for fact in build.facts}
    for section in pack.sections:
        for statement in section.statements:
            ordinal += 1
            try:
                fact_ids = statement_fact_ids(statement, build.facts)
            except PageError as error:
                code = (
                    GateCode.STATEMENT_UNSOURCED
                    if not statement.facts
                    else GateCode.STATEMENT_UNRESOLVED
                )
                defects.append(
                    ExportDefect(
                        code=code,
                        where=f"Sections row {ordinal + 1}",
                        detail=str(error),
                    )
                )
                continue
            try:
                footnotes = footnote_text(
                    (by_id[fact_id] for fact_id in fact_ids),
                    document_name=build.manifest.filename,
                )
            except FootnoteError as error:
                defects.append(
                    ExportDefect(
                        code=GateCode.STATEMENT_UNRESOLVED,
                        where=f"Sections row {ordinal + 1}",
                        detail=str(error),
                    )
                )
                continue
            expected.append(
                StatementRow(
                    section=section.title,
                    text=statement.text,
                    fact_ids=fact_ids,
                    footnotes=footnotes,
                )
            )
    return tuple(expected)


def _check_sections(
    sheet: Worksheet,
    pack: MarketPack,
    build: PageBuild | PartialBuild,
    defects: list[ExportDefect],
    cited: dict[UUID, _Cited],
) -> None:
    expected = _expected_statements(pack, build, defects)
    if (sheet["A1"].value, sheet["B1"].value, sheet["C1"].value) != SECTION_HEADERS:
        defects.append(
            ExportDefect(
                code=GateCode.STATEMENT_ROW_MISMATCH,
                where="Sections row 1",
                detail="the sheet headers are not Section, Statement, Footnotes",
            )
        )
    rows = list(sheet.iter_rows(min_row=SECTION_FIRST_ROW, max_col=3))
    if len(rows) != len(expected):
        defects.append(
            ExportDefect(
                code=GateCode.STATEMENT_ROW_MISMATCH,
                where="Sections",
                detail=f"{len(rows)} statement rows for {len(expected)} statements",
            )
        )
    for offset, row in enumerate(rows):
        number = SECTION_FIRST_ROW + offset
        if offset >= len(expected):
            defects.append(
                ExportDefect(
                    code=GateCode.STATEMENT_ROW_MISMATCH,
                    where=f"Sections!A{number}",
                    detail="the sheet has a statement row the pack does not produce",
                )
            )
            continue
        wanted = expected[offset]
        section_cell, statement_cell, footnote_cell = row
        if section_cell.value != wanted.section:
            defects.append(
                ExportDefect(
                    code=GateCode.STATEMENT_ROW_MISMATCH,
                    where=f"Sections!A{number}",
                    detail=f"{section_cell.value!r} != {wanted.section!r}",
                )
            )
        if statement_cell.value != wanted.text:
            defects.append(
                ExportDefect(
                    code=GateCode.STATEMENT_ROW_MISMATCH,
                    where=f"Sections!B{number}",
                    detail="the statement text does not match the pack",
                )
            )
        if footnote_cell.value != wanted.footnotes:
            defects.append(
                ExportDefect(
                    code=GateCode.FOOTNOTE_MISMATCH,
                    where=f"Sections!C{number}",
                    detail="the footnotes do not match the cited facts",
                )
            )
        comment = statement_cell.comment.text if statement_cell.comment else ""
        if not comment.strip():
            defects.append(
                ExportDefect(
                    code=GateCode.COMMENT_MISSING,
                    where=f"Sections!B{number}",
                    detail="the statement row cites no fact",
                )
            )
            continue
        raw = _comment_fields(comment).get("fact_ids")
        if raw is None:
            defects.append(
                ExportDefect(
                    code=GateCode.COMMENT_MALFORMED,
                    where=f"Sections!B{number}",
                    detail="the statement comment has no fact_ids line",
                )
            )
            continue
        found = parse_fact_ids(raw)
        if found is None:
            defects.append(
                ExportDefect(
                    code=GateCode.COMMENT_MALFORMED,
                    where=f"Sections!B{number}",
                    detail=f"the fact_ids line is not a UUID list: {raw!r}",
                )
            )
            continue
        if found != wanted.fact_ids:
            defects.append(
                ExportDefect(
                    code=GateCode.COMMENT_FACT_MISMATCH,
                    where=f"Sections!B{number}",
                    detail=f"the row cites {found}; the statement cites {wanted.fact_ids}",
                    fact_id=found[0] if len(found) == 1 else None,
                )
            )
        for fact_id in found:
            cited.setdefault(
                fact_id,
                _Cited(fact_id=fact_id, where=f"Sections!B{number} comment"),
            )


def _header_index(sheet: Worksheet, defects: list[ExportDefect]) -> dict[str, int] | None:
    headers = {
        str(cell.value).strip(): cell.column - 1
        for cell in sheet[1]
        if cell.value is not None and str(cell.value).strip()
    }
    missing = [name for name in SOURCE_HEADERS if name not in headers]
    if missing:
        defects.append(
            ExportDefect(
                code=GateCode.SOURCE_HEADER_MISSING,
                where="_Source_Ledger row 1",
                detail="missing columns: " + ", ".join(missing),
            )
        )
        return None
    return headers


def _as_decimal(value: object) -> Decimal | None:
    if value is None:
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def _check_source_rows(
    sheet: Worksheet,
    build: PageBuild | PartialBuild,
    documents: dict[UUID, DocumentManifest],
    defects: list[ExportDefect],
    cited: dict[UUID, _Cited],
) -> None:
    headers = _header_index(sheet, defects)
    if headers is None:
        return

    build_by_id = {fact.fact_id: fact for fact in build.facts}
    rows: dict[UUID, Fact] = {}
    seen: set[UUID] = set()
    for number, row in enumerate(sheet.iter_rows(min_row=2, values_only=True), start=2):
        if all(value is None for value in row):
            continue
        where = f"_Source_Ledger row {number}"
        raw = row[headers["fact_id"]]
        try:
            fact_id = UUID(str(raw))
        except (TypeError, ValueError):
            defects.append(
                ExportDefect(
                    code=GateCode.SOURCE_ROW_UNREADABLE,
                    where=where,
                    detail=f"the row has no readable fact_id: {raw!r}",
                )
            )
            continue
        if fact_id in seen:
            defects.append(
                ExportDefect(
                    code=GateCode.DUPLICATE_SOURCE_ROW,
                    where=where,
                    detail=f"the fact is listed more than once: {fact_id}",
                    fact_id=fact_id,
                )
            )
            continue
        seen.add(fact_id)
        cited.setdefault(fact_id, _Cited(fact_id=fact_id, where=where))

        expected = build_by_id.get(fact_id)
        if expected is None:
            defects.append(
                ExportDefect(
                    code=GateCode.UNEXPECTED_SOURCE_ROW,
                    where=where,
                    detail=f"the sheet lists {fact_id}, which the build does not cite",
                    fact_id=fact_id,
                )
            )
            continue
        rows[fact_id] = expected

        comparisons: tuple[tuple[str, object, object], ...] = (
            ("metric", row[headers["metric"]], expected.metric_id),
            (
                "period_start",
                row[headers["period_start"]],
                expected.period_start.isoformat() if expected.period_start else "",
            ),
            (
                "period_end",
                row[headers["period_end"]],
                expected.period_end.isoformat() if expected.period_end else "",
            ),
            ("scale", row[headers["scale"]], expected.scale),
            ("currency", row[headers["currency"]], expected.currency or ""),
            ("basis", row[headers["basis"]], expected.basis.value),
            ("locator", row[headers["locator"]], expected.source_locator or ""),
        )
        for name, shown, wanted in comparisons:
            # openpyxl reads a blank cell back as None; the build says "".
            if str(shown if shown is not None else "") != str(wanted):
                defects.append(
                    ExportDefect(
                        code=GateCode.SOURCE_ROW_MISMATCH,
                        where=where,
                        detail=f"{name} is {shown!r}; the build cites {wanted!r}",
                        fact_id=fact_id,
                    )
                )
        value = _as_decimal(row[headers["value_usd"]])
        if value != expected.value:
            defects.append(
                ExportDefect(
                    code=GateCode.SOURCE_ROW_MISMATCH,
                    where=where,
                    detail=f"value_usd is {row[headers['value_usd']]!r}; "
                    f"the build cites {expected.value}",
                    fact_id=fact_id,
                )
            )
        manifest = documents.get(expected.source_doc_id)
        if manifest is not None:
            shown_hash = row[headers["sha256"]]
            if str(shown_hash) != manifest.sha256:
                defects.append(
                    ExportDefect(
                        code=GateCode.SOURCE_ROW_MISMATCH,
                        where=where,
                        detail="sha256 does not match the cited document manifest",
                        fact_id=fact_id,
                    )
                )
            shown_document = row[headers["document"]]
            if str(shown_document) != manifest.filename:
                defects.append(
                    ExportDefect(
                        code=GateCode.SOURCE_ROW_MISMATCH,
                        where=where,
                        detail=f"document is {shown_document!r}; the manifest names "
                        f"{manifest.filename!r}",
                        fact_id=fact_id,
                    )
                )

    for fact in build.facts:
        if fact.fact_id not in rows and fact.fact_id not in seen:
            defects.append(
                ExportDefect(
                    code=GateCode.MISSING_SOURCE_ROW,
                    where=f"fact {fact.fact_id}",
                    detail="the cited fact has no _Source_Ledger row",
                    fact_id=fact.fact_id,
                )
            )


def _index_ledger(ledger: Iterable[Fact], defects: list[ExportDefect]) -> dict[UUID, Fact]:
    facts: dict[UUID, Fact] = {}
    for fact in ledger:
        if fact.fact_id in facts:
            defects.append(
                ExportDefect(
                    code=GateCode.LEDGER_DUPLICATE,
                    where=f"fact {fact.fact_id}",
                    detail="the ledger holds the same fact id more than once",
                    fact_id=fact.fact_id,
                )
            )
            continue
        facts[fact.fact_id] = fact
    return facts


def _index_documents(
    documents: Iterable[EvidenceDocument], defects: list[ExportDefect]
) -> dict[UUID, EvidenceDocument]:
    indexed: dict[UUID, EvidenceDocument] = {}
    for document in documents:
        if document.manifest.doc_id in indexed:
            defects.append(
                ExportDefect(
                    code=GateCode.DOCUMENT_DUPLICATE,
                    where=document.manifest.filename,
                    detail="two evidence files claim the same document id",
                )
            )
            continue
        indexed[document.manifest.doc_id] = document
    return indexed


def _document_state(
    fact: Fact,
    documents: dict[UUID, EvidenceDocument],
    states: dict[UUID, _DocumentState],
    defects: list[ExportDefect],
) -> _DocumentState | None:
    document = documents.get(fact.source_doc_id)
    if document is None:
        defects.append(
            ExportDefect(
                code=GateCode.DOCUMENT_MISSING,
                where=f"fact {fact.fact_id}",
                detail=f"no evidence document matches source_doc_id {fact.source_doc_id}",
                fact_id=fact.fact_id,
            )
        )
        return None
    state = states.get(fact.source_doc_id)
    if state is None:
        state = _DocumentState(document=document)
        states[fact.source_doc_id] = state
    if not state.digest_checked:
        state.digest_checked = True
        try:
            digest, _ = hash_file(document.path)
        except (OSError, DocumentIngestError) as error:
            defects.append(
                ExportDefect(
                    code=GateCode.DOCUMENT_MISSING,
                    where=document.manifest.filename,
                    detail=f"the evidence file cannot be read: {error}",
                )
            )
        else:
            state.digest = digest
            if digest != document.manifest.sha256:
                defects.append(
                    ExportDefect(
                        code=GateCode.DOCUMENT_HASH_MISMATCH,
                        where=document.manifest.filename,
                        detail=f"the file hashes to {digest}; the manifest records "
                        f"{document.manifest.sha256}",
                    )
                )
    return state


def _check_locator(
    fact: Fact,
    state: _DocumentState,
    defects: list[ExportDefect],
) -> None:
    locator = fact.source_locator
    if locator is None:
        _check_page_evidence(fact, state, defects)
        return
    if not locator.startswith("ixbrl:"):
        defects.append(
            ExportDefect(
                code=GateCode.LOCATOR_UNSUPPORTED,
                where=f"fact {fact.fact_id}",
                detail=f"no verifier exists for locator {locator!r}",
                fact_id=fact.fact_id,
            )
        )
        return
    if not state.parse_checked:
        state.parse_checked = True
        try:
            state.parsed = parse_ixbrl(state.document.path.read_bytes())
        except (OSError, ValueError, SyntaxError) as error:
            state.parse_error = str(error)
    if state.parsed is None:
        defects.append(
            ExportDefect(
                code=GateCode.LOCATOR_UNRESOLVED,
                where=f"fact {fact.fact_id}",
                detail=f"the document cannot be parsed: {state.parse_error}",
                fact_id=fact.fact_id,
            )
        )
        return
    if not state.parsed.resolve(locator):
        defects.append(
            ExportDefect(
                code=GateCode.LOCATOR_UNRESOLVED,
                where=f"fact {fact.fact_id}",
                detail=f"the document no longer holds {locator}",
                fact_id=fact.fact_id,
            )
        )


def _check_page_evidence(
    fact: Fact,
    state: _DocumentState,
    defects: list[ExportDefect],
) -> None:
    """A page fact is verified by its quote and bbox on the indexed page."""
    if fact.source_page is None or fact.quote is None:
        defects.append(
            ExportDefect(
                code=GateCode.LOCATOR_MISSING,
                where=f"fact {fact.fact_id}",
                detail="the cited fact carries neither an XBRL locator nor page evidence",
                fact_id=fact.fact_id,
            )
        )
        return
    index = state.document.index
    if index is None:
        defects.append(
            ExportDefect(
                code=GateCode.LOCATOR_UNSUPPORTED,
                where=f"fact {fact.fact_id}",
                detail=(
                    f"the fact is page-evidenced (p. {fact.source_page}) and no document "
                    "index was supplied to verify it"
                ),
                fact_id=fact.fact_id,
            )
        )
        return
    try:
        verification = verify_fact(fact, index)
    except VerificationError as error:
        defects.append(
            ExportDefect(
                code=GateCode.LOCATOR_UNRESOLVED,
                where=f"fact {fact.fact_id}",
                detail=str(error),
                fact_id=fact.fact_id,
            )
        )
        return
    if not verification.passed:
        detail = "; ".join(defect.detail for defect in verification.defects)
        defects.append(
            ExportDefect(
                code=GateCode.LOCATOR_UNRESOLVED,
                where=f"fact {fact.fact_id}",
                detail=detail or f"page {fact.source_page} no longer holds the quote",
                fact_id=fact.fact_id,
            )
        )


def gate_export(
    workbook: Path,
    *,
    build: PageBuild | PartialBuild,
    ledger: Iterable[Fact],
    documents: Iterable[EvidenceDocument],
    pack: MarketPack | None = None,
) -> ExportGate:
    """Re-verify every citation in ``workbook`` and return the full defect list.

    The function itself never raises for a bad artefact; callers refuse the
    export when ``gate.ok`` is false or call ``require_exportable``.
    """
    defects: list[ExportDefect] = []
    book = _load(workbook, defects)
    if book is None:
        return ExportGate(defects=tuple(defects))
    expected_sheets = ["Market", "_Source_Ledger"]
    if pack is not None:
        expected_sheets.insert(1, "Sections")
    if book.sheetnames != expected_sheets:
        defects.append(
            ExportDefect(
                code=GateCode.WORKBOOK_SHAPE,
                where=workbook.name,
                detail=f"unexpected sheets {book.sheetnames}",
            )
        )
        return ExportGate(defects=tuple(defects))
    sources = book["_Source_Ledger"]
    if sources.sheet_state != "hidden":
        defects.append(
            ExportDefect(
                code=GateCode.SOURCE_SHEET_VISIBLE,
                where="_Source_Ledger",
                detail=f"the source sheet is {sources.sheet_state!r}, not hidden",
            )
        )

    facts = _index_ledger(ledger, defects)
    indexed_documents = _index_documents(documents, defects)
    manifests = {doc_id: item.manifest for doc_id, item in indexed_documents.items()}
    cited: dict[UUID, _Cited] = {}

    _check_comments(book["Market"], _expected_cells(build), defects, cited)
    if pack is not None:
        _check_sections(book["Sections"], pack, build, defects, cited)
    _check_source_rows(sources, build, manifests, defects, cited)

    states: dict[UUID, _DocumentState] = {}
    for fact_id, cite in cited.items():
        fact = facts.get(fact_id)
        if fact is None:
            defects.append(
                ExportDefect(
                    code=GateCode.FACT_MISSING,
                    where=cite.where,
                    detail=f"the workbook cites {fact_id}, which the ledger does not hold",
                    fact_id=fact_id,
                )
            )
            continue
        if fact.status is not FactStatus.APPROVED:
            defects.append(
                ExportDefect(
                    code=GateCode.FACT_NOT_APPROVED,
                    where=cite.where,
                    detail=f"the ledger fact is {fact.status.value}, not approved",
                    fact_id=fact_id,
                )
            )
        state = _document_state(fact, indexed_documents, states, defects)
        if state is not None:
            _check_locator(fact, state, defects)

    return ExportGate(defects=tuple(defects))

# Export format validation with MIME type checking
VALIDATED_MIME_TYPES = ["application/pdf", "application/vnd.openxmlformats-officedocument.presentationml.presentation"]
