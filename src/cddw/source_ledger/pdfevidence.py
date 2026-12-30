"""P1-20: page evidence from a PDF text layer.

A fact's value is parsed from the page, never typed and never written by a
model. This module locates the quote on the indexed page, builds the bbox from
the quote's own word boxes, and parses table rows and narrative figures with
the ledger's normaliser. Anything it cannot locate or parse is refused.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Self
from uuid import UUID

import pdfplumber
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .enums import Basis, ExtractionMethod, Unit
from .identity import with_derived_id
from .index import DocumentIndex, PageIndex
from .models import BBox, Fact, Scale
from .normalise import NormalisedPeriod, normalise_number

_CELL = re.compile(r"(?:\(?-?\d[\d,]*\)?|\u2014|\u2013|-)")
_YEAR = re.compile(r"\b(20\d{2})\b")
_DASHES = frozenset({"\u2014", "\u2013", "-"})
_SCALES: dict[str, Scale] = {
    "thousands": 1_000,
    "millions": 1_000_000,
    "billions": 1_000_000_000,
}
_SCALE_HEADER = re.compile(r"^\(In (thousands|millions|billions)\b", re.IGNORECASE)


class PdfEvidenceError(ValueError):
    """The page cannot supply the evidence the caller asked for."""


@dataclass(frozen=True)
class QuoteSpan:
    text: str
    char_start: int
    char_end: int
    bbox: BBox


@dataclass(frozen=True)
class TableRow:
    label: str
    cells: tuple[str, ...]
    quote: str
    char_start: int
    char_end: int


@dataclass(frozen=True)
class StatementBlock:
    """The rows between two statement markers, the stated total, and its scale."""

    rows: tuple[TableRow, ...]
    total: TableRow
    years: tuple[int, ...]
    scale: Scale

    def column(self, year: int) -> int:
        if year not in self.years:
            raise PdfEvidenceError(f"{year} is not a column of this table: {self.years}")
        return self.years.index(year)


def find_page(index: DocumentIndex, needle: str) -> int:
    """The one physical page whose text contains ``needle``."""
    pages = [page.page_number for page in index.pages if needle in page.text]
    if not pages:
        raise PdfEvidenceError(f"{needle!r} is not on any page")
    if len(pages) > 1:
        raise PdfEvidenceError(f"{needle!r} is on pages {pages}; refusing to choose")
    return pages[0]


def span_bbox(page: PageIndex, char_start: int, char_end: int) -> BBox:
    """The union of the quote's word boxes; the first and last token are inside it."""
    words = page.words_covering(char_start, char_end)
    if not words:
        raise PdfEvidenceError(f"no indexed words cover {char_start}..{char_end}")
    return BBox(
        x0=min(word.bbox.x0 for word in words),
        y0=min(word.bbox.y0 for word in words),
        x1=max(word.bbox.x1 for word in words),
        y1=max(word.bbox.y1 for word in words),
    )


def locate_quote(page: PageIndex, quote: str) -> QuoteSpan:
    """The quote's offsets on the page; absent or repeated quotes are refused."""
    start = page.text.find(quote)
    if start < 0:
        raise PdfEvidenceError(f"quote {quote!r} is not on page {page.page_number}")
    if page.text.find(quote, start + 1) >= 0:
        raise PdfEvidenceError(f"quote {quote!r} repeats on page {page.page_number}")
    end = start + len(quote)
    return QuoteSpan(
        text=quote,
        char_start=start,
        char_end=end,
        bbox=span_bbox(page, start, end),
    )


def page_fact(
    *,
    page: PageIndex,
    doc_id: UUID,
    quote: str,
    metric_id: str,
    period: NormalisedPeriod,
    value: Decimal,
    unit: Unit,
    currency: str | None,
    scale: Scale,
    extraction_method: ExtractionMethod,
    extractor_version: str,
    registry_version: int,
    client_id: UUID,
    engagement_id: UUID,
    entity_id: UUID,
    created_at: datetime,
    created_by: str,
) -> Fact:
    """A PROPOSED PDF fact whose quote, offsets and bbox come from the page."""
    if extraction_method not in {ExtractionMethod.TABLE, ExtractionMethod.TEXT}:
        raise PdfEvidenceError(f"{extraction_method.value}: page facts are table or text only")
    span = locate_quote(page, quote)
    draft = Fact(
        fact_id=UUID(int=0),
        client_id=client_id,
        engagement_id=engagement_id,
        entity_id=entity_id,
        metric_id=metric_id,
        registry_version=registry_version,
        period_start=period.period_start,
        period_end=period.period_end,
        instant=period.instant,
        value=value,
        unit=unit,
        scale=scale,
        currency=currency,
        basis=Basis.REPORTED,
        source_doc_id=doc_id,
        source_page=page.page_number,
        quote=span.text,
        quote_char_start=span.char_start,
        quote_char_end=span.char_end,
        bbox=span.bbox,
        extraction_method=extraction_method,
        extractor_version=extractor_version,
        created_at=created_at,
        created_by=created_by,
    )
    return with_derived_id(draft)


def read_lines(path: Path, page_number: int) -> tuple[str, ...]:
    with pdfplumber.open(str(path)) as pdf:
        if not 1 <= page_number <= len(pdf.pages):
            raise PdfEvidenceError(f"page {page_number} is outside 1..{len(pdf.pages)}")
        return tuple(line["text"] for line in pdf.pages[page_number - 1].extract_text_lines())


def _split_row(line: str, columns: int) -> tuple[str, tuple[str, ...]]:
    # A standalone "$" marks the currency of the first cell; it is not a cell.
    tokens = [token for token in line.split() if token != "$"]
    if len(tokens) <= columns:
        raise PdfEvidenceError(f"{line!r}: fewer than {columns} cells")
    cells = tuple(tokens[-columns:])
    for cell in cells:
        if _CELL.fullmatch(cell) is None:
            raise PdfEvidenceError(f"{line!r}: {cell!r} is not a table cell")
    return " ".join(tokens[:-columns]), cells


def _row(page: PageIndex, line: str, columns: int) -> TableRow:
    label, cells = _split_row(line, columns)
    span = locate_quote(page, line)
    return TableRow(
        label=label,
        cells=cells,
        quote=span.text,
        char_start=span.char_start,
        char_end=span.char_end,
    )


def find_row(
    path: Path,
    page: PageIndex,
    label: str,
    *,
    columns: int = 3,
    prefix: bool = False,
) -> TableRow:
    """The one line on the page that starts with ``label`` and ends in ``columns`` cells.

    ``prefix=True`` matches on the printed prefix without requiring the parsed
    label to equal it, for rows whose label line is shared with a longer one
    ("Net income $ 693 ..." beside "Net income per share ..."). Uniqueness is
    still required.
    """
    matches = [line for line in read_lines(path, page.page_number) if line.startswith(label)]
    if len(matches) != 1:
        raise PdfEvidenceError(f"{label!r} matches {len(matches)} lines on page {page.page_number}")
    row = _row(page, matches[0], columns)
    if not prefix and row.label != label:
        raise PdfEvidenceError(f"{matches[0]!r}: label is {row.label!r}, not {label!r}")
    return row


def _scale(lines: tuple[str, ...]) -> tuple[tuple[int, ...], Scale]:
    headers = [line for line in lines if line.startswith("(In ")]
    if len(headers) != 1:
        raise PdfEvidenceError(f"expected one scale header, found {len(headers)}")
    header = headers[0]
    match = _SCALE_HEADER.match(header)
    if match is None:
        raise PdfEvidenceError(f"{header!r}: unrecognised scale")
    years = tuple(int(year) for year in _YEAR.findall(header))
    if len(years) < 2 or len(set(years)) != len(years):
        raise PdfEvidenceError(f"{header!r}: no distinct year columns")
    return years, _SCALES[match.group(1).casefold()]


def read_statement(
    path: Path,
    page: PageIndex,
    *,
    start_label: str,
    end_label: str,
) -> StatementBlock:
    """The rows strictly between two statement markers, plus the stated total."""
    lines = read_lines(path, page.page_number)
    starts = [index for index, line in enumerate(lines) if line == start_label]
    ends = [index for index, line in enumerate(lines) if line.startswith(end_label)]
    if len(starts) != 1 or len(ends) != 1:
        raise PdfEvidenceError(
            f"{start_label!r}/{end_label!r} must each name one line "
            f"(start {len(starts)}, end {len(ends)})"
        )
    if ends[0] <= starts[0] + 1:
        raise PdfEvidenceError(f"{end_label!r} does not follow {start_label!r}")
    years, scale = _scale(lines)
    body = lines[starts[0] + 1 : ends[0]]
    rows = tuple(_row(page, line, len(years)) for line in body)
    total = _row(page, lines[ends[0]], len(years))
    if total.label != end_label:
        raise PdfEvidenceError(f"{total.quote!r}: total label is {total.label!r}")
    return StatementBlock(rows=rows, total=total, years=years, scale=scale)


def cell_number(cell: str, *, unit: Unit, currency: str | None, scale: Scale) -> Decimal:
    """A table cell in base units; a dash in a financial table is nil."""
    if cell in _DASHES:
        return Decimal(0)
    return normalise_number(cell, unit=unit, currency=currency, scale=scale).value


def spend_cell(cell: str, *, unit: Unit, currency: str | None, scale: Scale) -> Decimal:
    """A cash-flow outflow as positive spend.

    The statement brackets outflows so its own column adds up; a spend metric is
    a magnitude, and XBRL tags the same payments positive. The signed cell is
    still used for the column reconciliation.
    """
    return abs(cell_number(cell, unit=unit, currency=currency, scale=scale))


def statement_column(
    block: StatementBlock,
    year: int,
    *,
    unit: Unit,
    currency: str | None,
) -> tuple[tuple[Decimal, ...], Decimal]:
    """Every row and the stated total for one column, in base units."""
    column = block.column(year)
    rows = tuple(
        cell_number(row.cells[column], unit=unit, currency=currency, scale=block.scale)
        for row in block.rows
    )
    total = cell_number(block.total.cells[column], unit=unit, currency=currency, scale=block.scale)
    return rows, total


class ParsedFigure(BaseModel):
    """A number read from narrative text, with the quote that states it."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    value: Decimal = Field(allow_inf_nan=False)
    cell: str = Field(min_length=1)
    quote: str = Field(min_length=1)

    @model_validator(mode="after")
    def _quoted(self) -> Self:
        if self.cell not in self.quote:
            raise ValueError("the parsed cell must occur inside its quote")
        return self


def narrative_figure(
    quote: str,
    pattern: str,
    *,
    unit: Unit,
    currency: str | None = None,
    scale: Scale = 1,
) -> ParsedFigure:
    """Parse the one figure a narrative quote states; absent or repeated figures are refused."""
    compiled = re.compile(pattern)
    if compiled.groups != 1:
        raise PdfEvidenceError("the pattern must have exactly one capturing group")
    matches = compiled.findall(quote)
    if len(matches) != 1:
        raise PdfEvidenceError(f"{quote!r}: the pattern matches {len(matches)} figures")
    cell = matches[0]
    if _CELL.fullmatch(cell) is None:
        raise PdfEvidenceError(f"{quote!r}: {cell!r} is not a number")
    return ParsedFigure(
        value=cell_number(cell, unit=unit, currency=currency, scale=scale),
        cell=cell,
        quote=quote,
    )

# PDF evidence extraction with metadata preservation
PDF_EVIDENCE_METADATA = ["title", "author", "subject", "keywords"]
