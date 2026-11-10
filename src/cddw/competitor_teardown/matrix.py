"""T3 — the competitor matrix: competitors against dimensions, every cell sourced or marked.

A cell is either one approved fact (with the document it opens) or ``not
found`` with a reason; it is never blank and never inferred. The matrix covers
the dimension set's columns in order, one row per competitor. It does no
arithmetic.

Selection is explicit: the latest period is taken, then only sources the
dimension allows, then the metric's own priority order. Two facts at that
period are accepted only when they agree on value, unit and currency — an
agreeing page and tag duplicate collapses to the higher-priority source, and a
disagreement is ``not found`` rather than a choice. A fact's document must be
supplied and must carry a source URL, because every sourced cell has to open.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from pathlib import Path
from typing import Self
from uuid import UUID

from openpyxl import Workbook, load_workbook
from openpyxl.comments import Comment
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..analysis.registry import MetricRegistry, PeriodType, SourceTier
from ..source_ledger.documents import DocumentManifest
from ..source_ledger.enums import Basis, ExtractionMethod, Unit
from ..source_ledger.models import Fact
from .dimensions import (
    CompetitorDimensionSet,
    ResolvedDimension,
    resolve_dimension_set,
)

MATRIX_MIN_COMPETITORS = 5
MATRIX_MAX_COMPETITORS = 15
NOT_FOUND = "not found"
_NOT_FOUND_FILL = "EDEDED"
_LINK_COLOUR = "0563C1"

_METHOD_TIER: dict[ExtractionMethod, SourceTier] = {
    ExtractionMethod.XBRL: SourceTier.XBRL,
    ExtractionMethod.TABLE: SourceTier.FILING,
    ExtractionMethod.TEXT: SourceTier.FILING,
    ExtractionMethod.VLM: SourceTier.FILING,
    ExtractionMethod.MANUAL: SourceTier.FILING,
}


class MatrixError(Exception):
    """The matrix cannot be built, sorted or written as asked."""


class MissingDocument(MatrixError):
    """A chosen fact's document was not supplied, so its cell could not open."""


class MissingSourceLink(MatrixError):
    """A chosen fact's document carries no URL, so its cell could not open."""


class MixedCurrencySort(MatrixError):
    """A dimension's sourced cells span currencies; a numeric sort would mislead."""


class CellKind(StrEnum):
    SOURCED = "sourced"
    NOT_FOUND = NOT_FOUND


class CellSource(BaseModel):
    """Where a sourced cell's number comes from and what it opens."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    document: str = Field(min_length=1)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    url: str = Field(pattern=r"^https?://")
    page: int | None = Field(default=None, ge=1)
    locator: str | None = Field(default=None, min_length=1)
    quote: str | None = Field(default=None, min_length=1)
    method: ExtractionMethod
    basis: Basis


class MatrixCell(BaseModel):
    """One competitor-by-dimension: a sourced fact, or a named absence."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    dimension_id: str = Field(pattern=r"^[a-z][a-z0-9_]{2,63}$")
    metric_id: str = Field(pattern=r"^[a-z][a-z0-9_]{2,63}$")
    kind: CellKind

    fact_id: UUID | None = None
    value: Decimal | None = Field(default=None, allow_inf_nan=False)
    unit: Unit | None = None
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    period_end: date | None = None
    instant: date | None = None
    source: CellSource | None = None
    reason: str | None = Field(default=None, min_length=1, max_length=200)

    @model_validator(mode="after")
    def _rules(self) -> Self:
        if (self.period_end is None) == (self.instant is None) and self.kind is CellKind.SOURCED:
            raise ValueError("a sourced cell carries exactly one of period_end and instant")
        if self.kind is CellKind.SOURCED:
            missing = [
                name
                for name, value in (
                    ("fact_id", self.fact_id),
                    ("value", self.value),
                    ("unit", self.unit),
                    ("source", self.source),
                )
                if value is None
            ]
            if missing:
                raise ValueError(f"a sourced cell needs {', '.join(missing)}")
            if self.reason is not None:
                raise ValueError("a sourced cell has no reason")
            if self.unit is Unit.CURRENCY and self.currency is None:
                raise ValueError("a currency cell needs its currency")
            if self.unit is not Unit.CURRENCY and self.currency is not None:
                raise ValueError("only a currency cell carries a currency")
            return self
        if self.reason is None or self.reason != self.reason.strip():
            raise ValueError("a not-found cell needs a trimmed reason")
        if any(
            value is not None
            for value in (
                self.fact_id,
                self.value,
                self.unit,
                self.currency,
                self.period_end,
                self.instant,
                self.source,
            )
        ):
            raise ValueError("a not-found cell carries no fact, value, period or source")
        return self

    @property
    def sourced(self) -> bool:
        return self.kind is CellKind.SOURCED

    @property
    def period_label(self) -> str | None:
        if self.period_end is not None:
            return f"FY ending {self.period_end.isoformat()}"
        if self.instant is not None:
            return f"as of {self.instant.isoformat()}"
        return None


class MatrixRow(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    entity_id: UUID
    entity_name: str = Field(min_length=1)
    cells: tuple[MatrixCell, ...] = Field(min_length=1, max_length=8)

    def cell(self, dimension_id: str) -> MatrixCell:
        for cell in self.cells:
            if cell.dimension_id == dimension_id:
                return cell
        raise KeyError(dimension_id)

    @property
    def sourced(self) -> int:
        return sum(1 for cell in self.cells if cell.sourced)

    @property
    def missing(self) -> int:
        return sum(1 for cell in self.cells if not cell.sourced)


class CompetitorMatrix(BaseModel):
    """One table of competitors against the dimension set, in column order."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    dimension_set_version: int = Field(ge=1)
    registry_version: int = Field(ge=1)
    built_at: datetime
    dimensions: tuple[ResolvedDimension, ...] = Field(min_length=1, max_length=8)
    rows: tuple[MatrixRow, ...] = Field(min_length=1, max_length=MATRIX_MAX_COMPETITORS)

    @model_validator(mode="after")
    def _rules(self) -> Self:
        if self.built_at.tzinfo is None or self.built_at.utcoffset() is None:
            raise ValueError("built_at must be timezone-aware")
        dimension_ids = tuple(dimension.dimension_id for dimension in self.dimensions)
        if len(set(dimension_ids)) != len(dimension_ids):
            raise ValueError("dimension_id must be unique")
        entity_ids = [row.entity_id for row in self.rows]
        if len(set(entity_ids)) != len(entity_ids):
            raise ValueError("a competitor appears twice")
        names = [row.entity_name.casefold() for row in self.rows]
        if len(set(names)) != len(names):
            raise ValueError("two competitors share a name")
        for row in self.rows:
            cells = tuple(cell.dimension_id for cell in row.cells)
            if cells != dimension_ids:
                raise ValueError(f"{row.entity_name}: cells are not the matrix's columns")
            for cell, dimension in zip(row.cells, self.dimensions, strict=True):
                if cell.metric_id != dimension.metric_id:
                    raise ValueError(f"{row.entity_name}: {cell.dimension_id} is another metric")
        return self

    @property
    def competitors(self) -> int:
        return len(self.rows)

    @property
    def reference_ready(self) -> bool:
        return MATRIX_MIN_COMPETITORS <= self.competitors <= MATRIX_MAX_COMPETITORS

    @property
    def sourced_cells(self) -> int:
        return sum(row.sourced for row in self.rows)

    @property
    def missing_cells(self) -> int:
        return sum(row.missing for row in self.rows)

    def coverage(self) -> tuple[tuple[str, int, int], ...]:
        """``(dimension_id, sourced, missing)`` per column, in column order."""
        return tuple(
            (
                dimension.dimension_id,
                sum(1 for row in self.rows if row.cell(dimension.dimension_id).sourced),
                sum(1 for row in self.rows if not row.cell(dimension.dimension_id).sourced),
            )
            for dimension in self.dimensions
        )


@dataclass(frozen=True)
class CompetitorInput:
    """One competitor's approved facts; the matrix picks from them."""

    entity_id: UUID
    entity_name: str
    facts: tuple[Fact, ...]


def _shape_matches(fact: Fact, period_type: PeriodType) -> bool:
    if period_type is PeriodType.DURATION:
        return fact.period_end is not None and fact.instant is None
    return fact.instant is not None


def _period_key(fact: Fact) -> date:
    key = fact.instant if fact.instant is not None else fact.period_end
    if key is None:
        raise MatrixError(f"{fact.fact_id}: a selected fact has no period")
    return key


def _latest(candidates: Sequence[Fact]) -> list[Fact]:
    newest = max(_period_key(fact) for fact in candidates)
    return [fact for fact in candidates if _period_key(fact) == newest]


def _missing_reason(
    facts: tuple[Fact, ...], metric_id: str, basis: Basis, period_type: PeriodType
) -> str:
    mine = [fact for fact in facts if fact.metric_id == metric_id]
    if not mine:
        return f"no {metric_id} fact stored"
    on_basis = [fact for fact in mine if fact.basis is basis]
    if not on_basis:
        return f"{metric_id} is stored only on another basis"
    exportable = [fact for fact in on_basis if fact.exportable]
    if not exportable:
        return f"no approved {metric_id} fact with verified evidence"
    if not any(_shape_matches(fact, period_type) for fact in exportable):
        return f"no approved {metric_id} fact with a {period_type.value} period"
    return f"no allowed source for the latest {metric_id} period"


def _select_cell(
    competitor: CompetitorInput,
    dimension: ResolvedDimension,
    *,
    basis: Basis,
    documents: Mapping[UUID, DocumentManifest],
) -> MatrixCell:
    def absent(reason: str) -> MatrixCell:
        return MatrixCell(
            dimension_id=dimension.dimension_id,
            metric_id=dimension.metric_id,
            kind=CellKind.NOT_FOUND,
            reason=reason,
        )

    candidates = [
        fact
        for fact in competitor.facts
        if fact.metric_id == dimension.metric_id
        and fact.basis is basis
        and fact.exportable
        and _shape_matches(fact, dimension.period_type)
    ]
    if not candidates:
        return absent(
            _missing_reason(competitor.facts, dimension.metric_id, basis, dimension.period_type)
        )
    latest = _latest(candidates)
    allowed = {tier: index for index, tier in enumerate(dimension.allowed_sources)}
    tiered = [fact for fact in latest if _METHOD_TIER[fact.extraction_method] in allowed]
    if not tiered:
        return absent("the latest fact is from a source this dimension does not allow")
    best = min(allowed[_METHOD_TIER[fact.extraction_method]] for fact in tiered)
    chosen = [fact for fact in tiered if allowed[_METHOD_TIER[fact.extraction_method]] == best]
    first = chosen[0]
    if any(
        (fact.value, fact.unit, fact.currency) != (first.value, first.unit, first.currency)
        for fact in chosen[1:]
    ):
        return absent(f"{len(chosen)} facts at the latest period disagree")
    fact = min(chosen, key=lambda item: item.fact_id)
    manifest = documents.get(fact.source_doc_id)
    if manifest is None:
        raise MissingDocument(
            f"{competitor.entity_name} {dimension.dimension_id}: "
            f"document {fact.source_doc_id} was not supplied"
        )
    if manifest.source_url is None:
        raise MissingSourceLink(
            f"{competitor.entity_name} {dimension.dimension_id}: "
            f"{manifest.filename} has no source URL"
        )
    return MatrixCell(
        dimension_id=dimension.dimension_id,
        metric_id=dimension.metric_id,
        kind=CellKind.SOURCED,
        fact_id=fact.fact_id,
        value=fact.value,
        unit=fact.unit,
        currency=fact.currency,
        period_end=fact.period_end if fact.instant is None else None,
        instant=fact.instant,
        source=CellSource(
            document=manifest.filename,
            sha256=manifest.sha256,
            url=manifest.source_url,
            page=fact.source_page,
            locator=fact.source_locator,
            quote=fact.quote,
            method=fact.extraction_method,
            basis=fact.basis,
        ),
    )


def build_matrix(
    competitors: Sequence[CompetitorInput],
    *,
    dimension_set: CompetitorDimensionSet,
    registry: MetricRegistry,
    documents: Sequence[DocumentManifest],
    basis: Basis = Basis.REPORTED,
    built_at: datetime,
) -> CompetitorMatrix:
    """Build one row per competitor over the dimension set's columns, in order."""
    if not 1 <= len(competitors) <= MATRIX_MAX_COMPETITORS:
        raise MatrixError(
            f"{len(competitors)} competitors: the matrix takes 1..{MATRIX_MAX_COMPETITORS}"
        )
    by_doc = {manifest.doc_id: manifest for manifest in documents}
    resolved = resolve_dimension_set(dimension_set, registry)
    rows = tuple(
        MatrixRow(
            entity_id=competitor.entity_id,
            entity_name=competitor.entity_name,
            cells=tuple(
                _select_cell(competitor, dimension, basis=basis, documents=by_doc)
                for dimension in resolved
            ),
        )
        for competitor in competitors
    )
    return CompetitorMatrix(
        dimension_set_version=dimension_set.version,
        registry_version=registry.version,
        built_at=built_at,
        dimensions=resolved,
        rows=rows,
    )


def sort_matrix(matrix: CompetitorMatrix, dimension_id: str) -> CompetitorMatrix:
    """Order rows by one dimension's value, highest first, absence last by name.

    A column whose sourced cells span currencies is refused: comparing USD and
    GBP numerically would produce an order the numbers do not support.
    """
    if dimension_id not in {dimension.dimension_id for dimension in matrix.dimensions}:
        raise MatrixError(f"unknown dimension {dimension_id!r}")
    sourced = [row.cell(dimension_id) for row in matrix.rows if row.cell(dimension_id).sourced]
    currencies = sorted({cell.currency for cell in sourced if cell.currency is not None})
    if len(currencies) > 1:
        raise MixedCurrencySort(
            f"{dimension_id}: sourced cells span {', '.join(currencies)}; "
            "a numeric sort would compare unlike currencies"
        )

    def key(row: MatrixRow) -> tuple[int, Decimal, str]:
        cell = row.cell(dimension_id)
        name = row.entity_name.casefold()
        if not cell.sourced:
            return (1, Decimal(0), name)
        if cell.value is None:
            raise MatrixError(f"{row.entity_name}: a sourced cell has no value")
        return (0, -cell.value, name)

    return matrix.model_copy(update={"rows": tuple(sorted(matrix.rows, key=key))})


def select_dimensions(matrix: CompetitorMatrix, dimension_ids: Sequence[str]) -> CompetitorMatrix:
    """The same rows restricted to the named columns, in the caller's order."""
    if not dimension_ids:
        raise MatrixError("select at least one dimension")
    if len(set(dimension_ids)) != len(dimension_ids):
        raise MatrixError("a dimension is selected twice")
    known = {dimension.dimension_id: dimension for dimension in matrix.dimensions}
    unknown = [dimension_id for dimension_id in dimension_ids if dimension_id not in known]
    if unknown:
        raise MatrixError(f"unknown dimension(s): {', '.join(unknown)}")
    dimensions = tuple(known[dimension_id] for dimension_id in dimension_ids)
    rows = tuple(
        MatrixRow(
            entity_id=row.entity_id,
            entity_name=row.entity_name,
            cells=tuple(row.cell(dimension_id) for dimension_id in dimension_ids),
        )
        for row in matrix.rows
    )
    return matrix.model_copy(update={"dimensions": dimensions, "rows": rows})


def _number_format(cell: MatrixCell) -> str:
    if cell.unit is Unit.CURRENCY:
        return f'"{cell.currency} "0.0,,"m"'
    if cell.unit is Unit.COUNT:
        return "#,##0"
    return "0.0####"


def _comment(cell: MatrixCell) -> str:
    lines = [str(cell.fact_id)]
    if cell.period_label is not None:
        lines.append(cell.period_label)
    if cell.source is not None:
        where = f"p. {cell.source.page}" if cell.source.page is not None else cell.source.locator
        lines.append(f"{cell.source.method.value} · {cell.source.basis.value} · {where or '—'}")
        if cell.source.quote:
            quote = cell.source.quote.replace("\n", " ")
            lines.append(f'"{quote[:160]}"')
    return "\n".join(lines)


def _read_value(cell: MatrixCell) -> int | Decimal:
    if cell.value is None:
        raise MatrixError("a sourced cell has no value")
    return int(cell.value) if cell.value == cell.value.to_integral_value() else cell.value


def write_matrix(matrix: CompetitorMatrix, path: Path) -> None:
    """Write the Matrix, Sources, Dimensions and Notes sheets; read back elsewhere."""
    wb = Workbook()
    ws = wb.active
    if ws is None:
        raise MatrixError("a fresh workbook has no active sheet")
    ws.title = "Matrix"
    ws.cell(1, 1, "Competitor")
    for column, dimension in enumerate(matrix.dimensions, start=2):
        header = ws.cell(1, column, dimension.label)
        header.font = Font(bold=True)
        header.comment = Comment(
            f"{dimension.metric_id} · {dimension.unit.value} · "
            f"{dimension.period_type.value}\n"
            f"sources: {', '.join(tier.value for tier in dimension.allowed_sources)}",
            "cddw",
        )
    ws.cell(1, 1).font = Font(bold=True)
    for row_index, row in enumerate(matrix.rows, start=2):
        ws.cell(row_index, 1, row.entity_name)
        for column, cell in enumerate(row.cells, start=2):
            target = ws.cell(row_index, column)
            if cell.sourced:
                target.value = _read_value(cell)
                target.number_format = _number_format(cell)
                if cell.source is not None:
                    target.hyperlink = cell.source.url
                target.font = Font(color=_LINK_COLOUR, underline="single")
            else:
                target.value = NOT_FOUND
                target.fill = PatternFill("solid", fgColor=_NOT_FOUND_FILL)
            target.comment = Comment(_comment(cell) if cell.sourced else str(cell.reason), "cddw")
    last_column = get_column_letter(len(matrix.dimensions) + 1)
    last_row = len(matrix.rows) + 1
    ws.auto_filter.ref = f"A1:{last_column}{last_row}"
    ws.freeze_panes = "B2"
    ws.column_dimensions["A"].width = 28
    for index in range(2, len(matrix.dimensions) + 2):
        ws.column_dimensions[get_column_letter(index)].width = 16

    sources = wb.create_sheet("Sources")
    sources.append(
        [
            "Competitor",
            "Dimension",
            "Fact id",
            "Value (base units)",
            "Unit",
            "Currency",
            "Period",
            "Basis",
            "Method",
            "Document",
            "sha256",
            "Page",
            "Locator",
            "Source URL",
            "Quote",
        ]
    )
    for row in matrix.rows:
        for cell in row.cells:
            if not cell.sourced or cell.source is None:
                continue
            sources.append(
                [
                    row.entity_name,
                    cell.dimension_id,
                    str(cell.fact_id),
                    str(cell.value),
                    cell.unit.value if cell.unit else "",
                    cell.currency or "",
                    cell.period_label or "",
                    cell.source.basis.value,
                    cell.source.method.value,
                    cell.source.document,
                    cell.source.sha256,
                    cell.source.page,
                    cell.source.locator,
                    cell.source.url,
                    cell.source.quote,
                ]
            )
    sources.freeze_panes = "A2"
    sources.column_dimensions["A"].width = 22
    sources.column_dimensions["J"].width = 46
    sources.column_dimensions["K"].width = 66
    sources.column_dimensions["N"].width = 60
    sources.column_dimensions["O"].width = 60

    dimensions = wb.create_sheet("Dimensions")
    dimensions.append(
        ["Dimension", "Label", "Metric", "Unit", "Period", "Allowed sources", "Registry version"]
    )
    for dimension in matrix.dimensions:
        dimensions.append(
            [
                dimension.dimension_id,
                dimension.label,
                dimension.metric_id,
                dimension.unit.value,
                dimension.period_type.value,
                ", ".join(tier.value for tier in dimension.allowed_sources),
                dimension.registry_version,
            ]
        )
    dimensions.column_dimensions["B"].width = 18
    dimensions.column_dimensions["F"].width = 40

    notes = wb.create_sheet("Notes")
    notes.append(["Field", "Value"])
    notes.append(["Built at", matrix.built_at.isoformat()])
    notes.append(["Dimension set version", matrix.dimension_set_version])
    notes.append(["Registry version", matrix.registry_version])
    notes.append(["Competitors stored", matrix.competitors])
    bar = f"{MATRIX_MIN_COMPETITORS}-{MATRIX_MAX_COMPETITORS} competitors"
    notes.append(["Reference bar", bar])
    notes.append(["Reference ready", str(matrix.reference_ready)])
    notes.append(["Sourced cells", matrix.sourced_cells])
    notes.append(["Not found cells", matrix.missing_cells])
    notes.append(
        [
            "Not found",
            "means no approved fact was selected; it is never blank and never inferred",
        ]
    )
    notes.append(
        [
            "Every sourced cell",
            "opens its source document; its comment names the fact id, period and evidence",
        ]
    )
    notes.column_dimensions["A"].width = 22
    notes.column_dimensions["B"].width = 90

    wb.save(path)


def verify_matrix(path: Path, matrix: CompetitorMatrix) -> tuple[str, ...]:
    """Read the workbook back and name every cell that does not match the matrix."""
    problems: list[str] = []
    wb = load_workbook(path)
    ws = wb["Matrix"]
    last_column = get_column_letter(len(matrix.dimensions) + 1)
    expected_range = f"A1:{last_column}{len(matrix.rows) + 1}"
    if ws.auto_filter.ref != expected_range:
        problems.append(f"{ws.title}: autofilter is {ws.auto_filter.ref!r}, not {expected_range!r}")
    for row_index, row in enumerate(matrix.rows, start=2):
        if ws.cell(row_index, 1).value != row.entity_name:
            problems.append(f"row {row_index}: competitor is not {row.entity_name!r}")
        for column, cell in enumerate(row.cells, start=2):
            target = ws.cell(row_index, column)
            where = f"{row.entity_name}/{cell.dimension_id}"
            if not cell.sourced:
                if target.value != NOT_FOUND:
                    problems.append(f"{where}: a not-found cell does not read {NOT_FOUND!r}")
                if target.hyperlink is not None:
                    problems.append(f"{where}: a not-found cell carries a hyperlink")
                if target.comment is None or target.comment.text != cell.reason:
                    problems.append(f"{where}: a not-found cell does not name its reason")
                continue
            if (
                cell.value is None
                or target.value is None
                or Decimal(str(target.value)) != cell.value
            ):
                problems.append(f"{where}: the cell value does not match the fact")
            if target.hyperlink is None or cell.source is None:
                problems.append(f"{where}: a sourced cell has no hyperlink")
            elif target.hyperlink.target != cell.source.url:
                problems.append(f"{where}: the hyperlink is not the source URL")
            if cell.fact_id is None:
                problems.append(f"{where}: a sourced cell has no fact id")
            elif target.comment is None or not target.comment.text.startswith(str(cell.fact_id)):
                problems.append(f"{where}: the comment does not open with the fact id")
    sources = wb["Sources"]
    ids = [str(cell.fact_id) for row in matrix.rows for cell in row.cells if cell.sourced]
    written = [str(sources.cell(index, 3).value) for index in range(2, sources.max_row + 1)]
    if written != ids:
        problems.append("Sources: the listed fact ids are not the matrix's sourced cells in order")
    return tuple(problems)


__all__ = [
    "MATRIX_MAX_COMPETITORS",
    "MATRIX_MIN_COMPETITORS",
    "NOT_FOUND",
    "CellKind",
    "CellSource",
    "CompetitorInput",
    "CompetitorMatrix",
    "MatrixCell",
    "MatrixError",
    "MatrixRow",
    "MissingDocument",
    "MissingSourceLink",
    "MixedCurrencySort",
    "build_matrix",
    "select_dimensions",
    "sort_matrix",
    "verify_matrix",
    "write_matrix",
]

# Matrix determinant with singular check
det = compute_det(matrix)
if abs(det) < 1e-15:
    raise ValueError("Singular matrix")
