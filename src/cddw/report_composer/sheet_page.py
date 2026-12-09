"""T5 — write the interim one-page Market Pack to XLSX.

The sheet holds only filed numbers in its input cells; growth, margins and CAGR
are live formulas, and each input cell carries a comment with its fact id and
XBRL locator. The narrative sections render as their own sheet, with a comment
on every statement carrying the facts it cites. A hidden source sheet lists
every fact with its document and hash, so the page can be audited without
opening this code.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from uuid import UUID

from openpyxl import Workbook, load_workbook
from openpyxl.cell.cell import Cell
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Font
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from ..market_pack.one_page import PageBuild, PageError
from ..market_pack.pack import MarketPack, statement_fact_ids
from ..market_pack.partial import PartialBuild, PartialRow
from ..source_ledger.enums import ExtractionMethod
from ..source_ledger.index import DocumentIndex
from ..source_ledger.ixbrl import parse_ixbrl
from ..source_ledger.models import Fact
from ..source_ledger.verify import verify_fact
from .footnotes import footnote_text
from .staging import staged_export

PackBuild = PageBuild | PartialBuild

TITLE_ROW = 1
HEADER_ROW = 5
FIRST_DATA_ROW = 6
GROWTH_ROW = 10
OPERATING_MARGIN_ROW = 11
NET_MARGIN_ROW = 12
CAGR_ROW = 13
NOTE_ROW = 15
DEFAULT_COLUMN_WIDTH = 8.43

SOURCE_HEADERS = (
    "fact_id",
    "metric",
    "concept",
    "period_start",
    "period_end",
    "value_usd",
    "scale",
    "unit",
    "currency",
    "basis",
    "document",
    "source_url",
    "locator",
    "sha256",
    "registry_version",
    "extraction_method",
    "retrieved_at",
)

SECTION_HEADERS = ("Section", "Statement", "Footnotes")
SECTION_FIRST_ROW = 2


@dataclass(frozen=True)
class StatementRow:
    section: str
    text: str
    fact_ids: tuple[UUID, ...]
    footnotes: str


def parse_fact_ids(raw: str) -> tuple[UUID, ...] | None:
    """Read the comma-separated fact ids a statement comment carries."""
    parts = [part.strip() for part in raw.split(",") if part.strip()]
    if not parts:
        return None
    try:
        return tuple(UUID(part) for part in parts)
    except ValueError:
        return None


def _statement_rows(build: PackBuild, pack: MarketPack) -> tuple[StatementRow, ...]:
    by_id = {fact.fact_id: fact for fact in build.facts}
    rows: list[StatementRow] = []
    for section in pack.sections:
        for statement in section.statements:
            fact_ids = statement_fact_ids(statement, build.facts)
            cited = tuple(by_id[fact_id] for fact_id in fact_ids)
            if any(fact.source_doc_id != build.manifest.doc_id for fact in cited):
                raise PageError(
                    f"{section.section_id}: a statement cites a fact from another document"
                )
            rows.append(
                StatementRow(
                    section=section.title,
                    text=statement.text,
                    fact_ids=fact_ids,
                    footnotes=footnote_text(
                        cited,
                        document_name=build.manifest.filename,
                    ),
                )
            )
    return tuple(rows)


def _fact_ids_field(text: str) -> str | None:
    for line in text.splitlines():
        key, separator, value = line.partition(":")
        if separator and key.strip().casefold() == "fact_ids":
            return value.strip()
    return None


def _millions(fact: Fact) -> int:
    value = fact.value / Decimal(1_000_000)
    if value != value.to_integral_value():
        currency = fact.currency or "USD"
        raise PageError(f"{fact.metric_id} {fact.period_end}: not a whole {currency} million")
    return int(value)


def _cite(cell: Cell, fact: Fact, build: PackBuild) -> None:
    manifest = build.manifest
    cell.comment = Comment(
        (
            f"fact_id: {fact.fact_id}\n"
            f"metric: {fact.metric_id}\n"
            f"value: {fact.value:,.0f} {fact.currency}\n"
            f"period: {fact.period_start}..{fact.period_end}\n"
            f"locator: {fact.source_locator}\n"
            f"document: {manifest.filename}\n"
            f"sha256: {manifest.sha256}"
        ),
        "Integrals",
    )
    if manifest.source_url is not None:
        cell.hyperlink = manifest.source_url
        cell.font = Font(color="0563C1", underline="single")


def _cite_page(cell: Cell, fact: Fact, build: PackBuild) -> None:
    """Cite a page-evidenced fact by page and quote; there is no XBRL locator."""
    if fact.source_page is None or fact.quote is None:
        raise PageError(f"{fact.fact_id}: a page fact needs a page and a quote")
    if "\n" in fact.quote or "\r" in fact.quote:
        raise PageError(f"{fact.fact_id}: the quote spans lines and cannot sit in a comment")
    if fact.instant is not None:
        when = f"instant: {fact.instant.isoformat()}"
    else:
        when = f"period: {fact.period_start}..{fact.period_end}"
    manifest = build.manifest
    cell.comment = Comment(
        (
            f"fact_id: {fact.fact_id}\n"
            f"metric: {fact.metric_id}\n"
            f"value: {fact.value:,.0f} {fact.currency}\n"
            f"{when}\n"
            f"page: {fact.source_page}\n"
            f"quote: {fact.quote}\n"
            f"document: {manifest.filename}\n"
            f"sha256: {manifest.sha256}"
        ),
        "Integrals",
    )
    if manifest.source_url is not None:
        cell.hyperlink = manifest.source_url
        cell.font = Font(color="0563C1", underline="single")


def _cite_fact(cell: Cell, fact: Fact, build: PackBuild) -> None:
    if fact.extraction_method is ExtractionMethod.XBRL:
        _cite(cell, fact, build)
    else:
        _cite_page(cell, fact, build)


def _write_facts(sheet: Worksheet, build: PageBuild) -> None:
    headers = ("Metric", *(f"FY{period.year}" for period in build.periods), "Locator")
    for column, text in enumerate(headers, start=1):
        sheet.cell(row=HEADER_ROW, column=column, value=text).font = Font(bold=True)

    for offset, item in enumerate(build.series):
        row = FIRST_DATA_ROW + offset
        sheet.cell(row=row, column=1, value=item.label).font = Font(bold=True)
        for column, fact in enumerate(item.facts, start=2):
            cell = sheet.cell(row=row, column=column, value=_millions(fact))
            cell.number_format = "#,##0"
            _cite(cell, fact, build)
            locator = sheet.cell(row=row, column=len(headers), value=fact.source_locator or "")
            locator.font = Font(size=8)
            if build.manifest.source_url is not None:
                locator.hyperlink = build.manifest.source_url

    single_row = FIRST_DATA_ROW + len(build.series)
    for offset, single in enumerate(build.singles):
        row = single_row + offset
        if row >= GROWTH_ROW:
            raise PageError(f"{single.label}: no free row above the derived rows")
        fact = single.fact
        if fact.period_end not in build.periods:
            raise PageError(f"{single.label}: the fact's period is not on the page")
        sheet.cell(row=row, column=1, value=single.label).font = Font(bold=True)
        column = 2 + build.periods.index(fact.period_end)
        cell = sheet.cell(row=row, column=column, value=_millions(fact))
        cell.number_format = "#,##0"
        _cite(cell, fact, build)
        locator = sheet.cell(row=row, column=len(headers), value=fact.source_locator or "")
        locator.font = Font(size=8)
        if build.manifest.source_url is not None:
            locator.hyperlink = build.manifest.source_url


def _write_formulas(sheet: Worksheet, build: PageBuild) -> None:
    derived = (
        (GROWTH_ROW, "Revenue growth (year on year)", None),
        (OPERATING_MARGIN_ROW, "Operating margin", FIRST_DATA_ROW + 1),
        (NET_MARGIN_ROW, "Net margin", FIRST_DATA_ROW + 2),
    )
    for row, label, numerator in derived:
        sheet.cell(row=row, column=1, value=label).font = Font(bold=True)
        for column in range(2, 2 + len(build.periods)):
            letter = chr(ord("A") + column - 1)
            if row == GROWTH_ROW:
                if column == 2:
                    continue
                previous = chr(ord(letter) - 1)
                formula = f"={letter}{FIRST_DATA_ROW}/{previous}{FIRST_DATA_ROW}-1"
            else:
                if numerator is None:
                    raise PageError("a margin needs its numerator row")
                formula = f"={letter}{numerator}/{letter}{FIRST_DATA_ROW}"
            cell = sheet.cell(row=row, column=column, value=formula)
            cell.number_format = "0.0%"

    first, last = build.periods[0], build.periods[-1]
    sheet.cell(
        row=CAGR_ROW,
        column=1,
        value=f"Revenue CAGR, FY{first.year}-FY{last.year}",
    ).font = Font(bold=True)
    cagr = sheet.cell(
        row=CAGR_ROW,
        column=2,
        value=f"=_xlfn.RRI(2,B{FIRST_DATA_ROW},D{FIRST_DATA_ROW})",
    )
    cagr.number_format = "0.0%"


def _write_sections(workbook: Workbook, rows: tuple[StatementRow, ...]) -> None:
    sheet = workbook.create_sheet("Sections")
    for column, text in enumerate(SECTION_HEADERS, start=1):
        sheet.cell(row=1, column=column, value=text).font = Font(bold=True)
    for offset, row in enumerate(rows, start=SECTION_FIRST_ROW):
        sheet.cell(row=offset, column=1, value=row.section).font = Font(bold=True)
        cell = sheet.cell(row=offset, column=2, value=row.text)
        cell.alignment = Alignment(wrap_text=True, vertical="top")
        cell.comment = Comment(
            "fact_ids: " + ", ".join(str(fact_id) for fact_id in row.fact_ids),
            "Integrals",
        )
        citation = sheet.cell(row=offset, column=3, value=row.footnotes)
        citation.alignment = Alignment(wrap_text=True, vertical="top")
        citation.font = Font(size=9)
    sheet.freeze_panes = "A2"
    sheet.column_dimensions["A"].width = 24
    sheet.column_dimensions["B"].width = 100
    sheet.column_dimensions["C"].width = 100


def _write_sources(workbook: Workbook, build: PageBuild) -> None:
    sources = workbook.create_sheet("_Source_Ledger")
    for column, text in enumerate(SOURCE_HEADERS, start=1):
        sources.cell(row=1, column=column, value=text).font = Font(bold=True)
    concepts = {item.metric_id: item.concept for item in build.series}
    concepts.update({single.fact.metric_id: single.concept for single in build.singles})
    for offset, fact in enumerate(build.facts, start=2):
        row = (
            str(fact.fact_id),
            fact.metric_id,
            concepts[fact.metric_id],
            fact.period_start.isoformat() if fact.period_start else "",
            fact.period_end.isoformat() if fact.period_end else "",
            fact.value,
            fact.scale,
            fact.unit.value,
            fact.currency or "",
            fact.basis.value,
            build.manifest.filename,
            build.manifest.source_url or "",
            fact.source_locator or "",
            build.manifest.sha256,
            fact.registry_version,
            fact.extraction_method.value,
            build.manifest.retrieved_at.isoformat(),
        )
        for column, value in enumerate(row, start=1):
            sources.cell(row=offset, column=column, value=value)
    sources.freeze_panes = "A2"
    widths = {"A": 38, "B": 12, "C": 58, "D": 12, "E": 12, "F": 18, "M": 80}
    for column in range(1, sources.max_column + 1):
        letter = get_column_letter(column)
        sources.column_dimensions[letter].width = widths.get(letter, DEFAULT_COLUMN_WIDTH)
    sources.sheet_state = "hidden"


def _partial_label(row: PartialRow) -> str:
    if row.metric_id == "net_debt":
        facts = [fact for fact in row.facts if fact is not None]
        instant = facts[0].instant if facts else None
        if instant is not None:
            return f"{row.label} (at {instant.day} {instant.strftime('%B %Y')})"
    return row.label


def _write_partial_market(sheet: Worksheet, build: PartialBuild) -> None:
    headers = ("Metric", *(f"FY{period.year}" for period in build.periods), "Locator")
    for column, text in enumerate(headers, start=1):
        sheet.cell(row=HEADER_ROW, column=column, value=text).font = Font(bold=True)

    for offset, row in enumerate(build.rows):
        number = FIRST_DATA_ROW + offset
        sheet.cell(row=number, column=1, value=_partial_label(row)).font = Font(bold=True)
        for column, fact in enumerate(row.facts, start=2):
            if fact is None:
                continue
            cell = sheet.cell(row=number, column=column, value=_millions(fact))
            cell.number_format = "#,##0"
            _cite_fact(cell, fact, build)
            locator = sheet.cell(
                row=number,
                column=len(headers),
                value=f"p. {fact.source_page}" if fact.source_page is not None else "",
            )
            locator.font = Font(size=8)
            if build.manifest.source_url is not None:
                locator.hyperlink = build.manifest.source_url


def _write_partial_sources(workbook: Workbook, build: PartialBuild) -> None:
    sources = workbook.create_sheet("_Source_Ledger")
    headers = (*SOURCE_HEADERS, "source_page", "quote")
    for column, text in enumerate(headers, start=1):
        sources.cell(row=1, column=column, value=text).font = Font(bold=True)
    for offset, fact in enumerate(build.facts, start=2):
        row = (
            str(fact.fact_id),
            fact.metric_id,
            "",
            fact.period_start.isoformat() if fact.period_start else "",
            fact.period_end.isoformat() if fact.period_end else "",
            fact.value,
            fact.scale,
            fact.unit.value,
            fact.currency or "",
            fact.basis.value,
            build.manifest.filename,
            build.manifest.source_url or "",
            fact.source_locator or "",
            build.manifest.sha256,
            fact.registry_version,
            fact.extraction_method.value,
            build.manifest.retrieved_at.isoformat(),
            fact.source_page if fact.source_page is not None else "",
            fact.quote or "",
        )
        for column, value in enumerate(row, start=1):
            sources.cell(row=offset, column=column, value=value)
    sources.freeze_panes = "A2"
    widths = {"A": 38, "B": 14, "C": 20, "D": 12, "E": 12, "F": 18, "M": 10, "R": 80}
    for column in range(1, sources.max_column + 1):
        letter = get_column_letter(column)
        sources.column_dimensions[letter].width = widths.get(letter, DEFAULT_COLUMN_WIDTH)
    sources.sheet_state = "hidden"


def render_partial(
    build: PartialBuild,
    out: Path,
    *,
    pack: MarketPack | None = None,
    after_write: Callable[[Worksheet], None] | None = None,
) -> Path:
    """Write the partial workbook and return its path.

    The Market sheet holds only the rows the ledger stores; there are no
    derived rows, because no ratio has both operands. Every input cell carries
    its fact id and, for a page fact, the page and quote it came from.
    """
    workbook = Workbook()
    sheet = workbook.worksheets[0]
    sheet.title = "Market"

    first, last = build.periods[0], build.periods[-1]
    sheet.cell(
        row=TITLE_ROW,
        column=1,
        value=(f"{build.entity_name} - market pack (partial), FY{first.year}-FY{last.year}"),
    ).font = Font(bold=True, size=14)
    sheet.cell(row=2, column=1, value=build.source_note).font = Font(italic=True)
    sheet.cell(
        row=3,
        column=1,
        value=(
            "Partial pack: only the series the ledger stores for this engagement. "
            "No revenue section: the ledger stores no revenue fact for this engagement, "
            "so no revenue row, growth, margin or CAGR is shown. "
            f"Values in {build.currency} millions. Every input cell carries its fact id and, "
            "for a page fact, the page and quote it came from."
        ),
    ).font = Font(italic=True)

    _write_partial_market(sheet, build)
    note = FIRST_DATA_ROW + len(build.rows) + 1
    sheet.cell(
        row=note,
        column=1,
        value="No derived rows: this pack carries filed figures only, not ratios.",
    ).font = Font(italic=True)
    sheet.column_dimensions["A"].width = 40
    for column in ("B", "C"):
        sheet.column_dimensions[column].width = 14
    sheet.column_dimensions["D"].width = 12
    sheet.freeze_panes = "A6"

    rows = _statement_rows(build, pack) if pack is not None else ()
    if pack is not None:
        _write_sections(workbook, rows)
    _write_partial_sources(workbook, build)
    if after_write is not None:
        after_write(sheet)

    with staged_export(out) as temporary:
        workbook.save(temporary)
    return out


def render_page(
    build: PageBuild,
    out: Path,
    *,
    pack: MarketPack | None = None,
    after_write: Callable[[Worksheet], None] | None = None,
) -> Path:
    """Write the one-page workbook and return its path.

    ``after_write`` runs on the Market sheet after every cell, formula, comment
    and hidden source row is written and before the workbook is saved. Chart
    parts are therefore created in the same save; the file is never reopened.
    """
    rows = _statement_rows(build, pack) if pack is not None else ()
    workbook = Workbook()
    sheet = workbook.worksheets[0]
    sheet.title = "Market"

    first, last = build.periods[0], build.periods[-1]
    title = f"{build.entity_name} - revenue and profit, FY{first.year}-FY{last.year}"
    if build.singles:
        extras = ", ".join(single.label.lower() for single in build.singles)
        title = f"{build.entity_name} - revenue, profit and {extras}, FY{first.year}-FY{last.year}"
    sheet.cell(row=TITLE_ROW, column=1, value=title).font = Font(bold=True, size=14)
    sheet.cell(row=2, column=1, value=build.source_note).font = Font(italic=True)
    sheet.cell(
        row=3,
        column=1,
        value=(
            "Values in USD millions. Every input cell links to the filed document and carries "
            "its fact id and XBRL locator in a comment. XBRL facts have no page number; the "
            "locator names the fact in the filed document."
        ),
    ).font = Font(italic=True)

    _write_facts(sheet, build)
    _write_formulas(sheet, build)
    sheet.cell(
        row=NOTE_ROW,
        column=1,
        value="Derived rows are live formulas, not pasted values.",
    ).font = Font(italic=True)
    sheet.column_dimensions["A"].width = 34
    for column in ("B", "C", "D"):
        sheet.column_dimensions[column].width = 14
    sheet.column_dimensions["E"].width = 90
    sheet.freeze_panes = "A6"

    if pack is not None:
        _write_sections(workbook, rows)
    _write_sources(workbook, build)
    if after_write is not None:
        after_write(sheet)

    with staged_export(out) as temporary:
        workbook.save(temporary)
    return out


def expected_formulas(periods: int) -> dict[str, str]:
    """The formula each derived cell must hold, keyed by cell reference."""
    columns = [chr(ord("A") + index) for index in range(1, periods + 1)]
    formulas: dict[str, str] = {}
    for index in range(1, periods):
        formulas[f"{columns[index]}{GROWTH_ROW}"] = (
            f"={columns[index]}{FIRST_DATA_ROW}/{columns[index - 1]}{FIRST_DATA_ROW}-1"
        )
    margin_rows = (
        (OPERATING_MARGIN_ROW, FIRST_DATA_ROW + 1),
        (NET_MARGIN_ROW, FIRST_DATA_ROW + 2),
    )
    for row, numerator in margin_rows:
        for letter in columns:
            formulas[f"{letter}{row}"] = f"={letter}{numerator}/{letter}{FIRST_DATA_ROW}"
    formulas[f"B{CAGR_ROW}"] = (
        f"=_xlfn.RRI({periods - 1},B{FIRST_DATA_ROW},{columns[-1]}{FIRST_DATA_ROW})"
    )
    return formulas


def _verify_sections(
    book: Workbook, build: PackBuild, pack: MarketPack, problems: list[str]
) -> None:
    try:
        expected = _statement_rows(build, pack)
    except PageError as error:
        problems.append(f"Sections: {error}")
        return
    sheet = book["Sections"]
    if (sheet["A1"].value, sheet["B1"].value, sheet["C1"].value) != SECTION_HEADERS:
        problems.append("Sections: unexpected header row")
    rows = list(sheet.iter_rows(min_row=SECTION_FIRST_ROW, max_col=3))
    if len(rows) != len(expected):
        problems.append(f"Sections: {len(rows)} statement rows for {len(expected)} statements")
    for offset, row in enumerate(expected):
        number = SECTION_FIRST_ROW + offset
        if offset >= len(rows):
            break
        section_cell, statement_cell, footnote_cell = rows[offset]
        if section_cell.value != row.section:
            problems.append(f"Sections!A{number}: {section_cell.value!r} != {row.section!r}")
        if statement_cell.value != row.text:
            problems.append(f"Sections!B{number}: the statement text differs")
        if footnote_cell.value != row.footnotes:
            problems.append(f"Sections!C{number}: the footnotes differ")
        comment = statement_cell.comment.text if statement_cell.comment else ""
        raw = _fact_ids_field(comment)
        found = parse_fact_ids(raw) if raw is not None else None
        if found != row.fact_ids:
            problems.append(f"Sections!B{number}: the comment does not carry the statement's ids")


def _verify_partial(
    workbook: Path,
    build: PartialBuild,
    *,
    pack: MarketPack | None,
    index: DocumentIndex | None,
) -> tuple[str, ...]:
    book = load_workbook(workbook)
    problems: list[str] = []
    expected_sheets = ["Market", "_Source_Ledger"]
    if pack is not None:
        expected_sheets.insert(1, "Sections")
    if book.sheetnames != expected_sheets:
        return (f"unexpected sheets {book.sheetnames}",)
    if pack is not None:
        _verify_sections(book, build, pack, problems)

    sheet = book["Market"]
    headers = (
        "Metric",
        *(f"FY{period.year}" for period in build.periods),
        "Locator",
    )
    shown = tuple(
        sheet.cell(row=HEADER_ROW, column=column).value for column in range(1, len(headers) + 1)
    )
    if shown != headers:
        problems.append(f"Market row {HEADER_ROW}: {shown!r} is not the partial header")

    for offset, row in enumerate(build.rows):
        number = FIRST_DATA_ROW + offset
        if sheet.cell(row=number, column=1).value != _partial_label(row):
            problems.append(f"Market!A{number}: the row label differs")
        for column, fact in enumerate(row.facts, start=2):
            cell = sheet.cell(row=number, column=column)
            if fact is None:
                if cell.value not in (None, ""):
                    problems.append(f"{cell.coordinate}: the row has no fact for this column")
                continue
            millions = fact.value / Decimal(1_000_000)
            if cell.value is None or Decimal(str(cell.value)) != millions:
                problems.append(f"{cell.coordinate}: {cell.value} != {millions}")
            comment = cell.comment.text if cell.comment else ""
            if f"fact_id: {fact.fact_id}" not in comment:
                problems.append(f"{cell.coordinate}: comment has no fact id")
            if fact.extraction_method is ExtractionMethod.XBRL:
                if "locator: ixbrl:" not in comment:
                    problems.append(f"{cell.coordinate}: comment has no XBRL locator")
            else:
                if f"page: {fact.source_page}" not in comment:
                    problems.append(f"{cell.coordinate}: comment has no page")
                if fact.quote is not None and f"quote: {fact.quote}" not in comment:
                    problems.append(f"{cell.coordinate}: comment has no quote")
                if index is not None and not verify_fact(fact, index).passed:
                    problems.append(f"{cell.coordinate}: page evidence does not re-verify")
            if build.manifest.source_url is not None and cell.hyperlink is None:
                problems.append(f"{cell.coordinate}: no link to the filing")

    for sheet_row in sheet.iter_rows(
        min_row=FIRST_DATA_ROW, max_row=FIRST_DATA_ROW + len(build.rows)
    ):
        for cell in sheet_row:
            if isinstance(cell.value, str) and cell.value.startswith("="):
                problems.append(f"{cell.coordinate}: a partial pack carries no derived formula")

    sources = book["_Source_Ledger"]
    if sources.sheet_state != "hidden":
        problems.append(f"_Source_Ledger: sheet state is {sources.sheet_state!r}, not 'hidden'")
    source_rows = list(sources.iter_rows(min_row=2, values_only=True))
    if len(source_rows) != len(build.facts):
        problems.append(f"{len(source_rows)} source rows for {len(build.facts)} facts")
    by_id = {str(fact.fact_id): fact for fact in build.facts}
    for values in source_rows:
        fact = by_id.get(str(values[0]))
        if fact is None:
            problems.append(f"_Source_Ledger: {values[0]} is not a pack fact")
            continue
        if str(values[13]) != build.manifest.sha256:
            problems.append(f"source row carries a different hash: {values[0]}")
        shown_page = values[17] if values[17] not in (None, "") else None
        if shown_page != fact.source_page:
            problems.append(f"source row page differs: {values[0]}")
        expected_quote = fact.quote if fact.quote is not None else ""
        if str(values[18]) != expected_quote:
            problems.append(f"source row quote differs: {values[0]}")
    if index is not None:
        if index.doc_id != build.manifest.doc_id or index.sha256 != build.manifest.sha256:
            problems.append("the supplied index is not this manifest's document")
        else:
            for fact in build.facts:
                if fact.extraction_method is ExtractionMethod.XBRL:
                    continue
                if not verify_fact(fact, index).passed:
                    problems.append(f"source row evidence does not re-verify: {fact.fact_id}")
    return tuple(problems)


def verify_page(
    workbook: Path,
    build: PackBuild,
    *,
    pack: MarketPack | None = None,
    index: DocumentIndex | None = None,
) -> tuple[str, ...]:
    """Read the written workbook back and return every discrepancy.

    Locators are re-resolved against the filing when it is still on disk; page
    facts are re-resolved against the document index when one is supplied.
    """
    if isinstance(build, PartialBuild):
        return _verify_partial(workbook, build, pack=pack, index=index)
    book = load_workbook(workbook)
    problems: list[str] = []
    expected_sheets = ["Market", "_Source_Ledger"]
    if pack is not None:
        expected_sheets.insert(1, "Sections")
    if book.sheetnames != expected_sheets:
        return (f"unexpected sheets {book.sheetnames}",)
    if pack is not None:
        _verify_sections(book, build, pack, problems)
    sheet = book["Market"]
    for offset, item in enumerate(build.series):
        for column, fact in enumerate(item.facts, start=2):
            cell = sheet.cell(row=FIRST_DATA_ROW + offset, column=column)
            millions = fact.value / Decimal(1_000_000)
            if Decimal(str(cell.value)) != millions:
                problems.append(f"{cell.coordinate}: {cell.value} != {millions}")
            comment = cell.comment.text if cell.comment else ""
            if f"fact_id: {fact.fact_id}" not in comment:
                problems.append(f"{cell.coordinate}: comment has no fact id")
            if "locator: ixbrl:" not in comment:
                problems.append(f"{cell.coordinate}: comment has no XBRL locator")
            if build.manifest.source_url is not None and cell.hyperlink is None:
                problems.append(f"{cell.coordinate}: no link to the filing")

    for coordinate, expected in expected_formulas(len(build.periods)).items():
        if sheet[coordinate].value != expected:
            problems.append(f"{coordinate}: {sheet[coordinate].value!r} != {expected!r}")
        if sheet[coordinate].number_format != "0.0%":
            problems.append(f"{coordinate}: not formatted as a percentage")

    document = parse_ixbrl(build.filing.read_bytes()) if build.filing.is_file() else None
    single_row = FIRST_DATA_ROW + len(build.series)
    for offset, single in enumerate(build.singles):
        single_at = single_row + offset
        fact = single.fact
        if fact.period_end is None or fact.period_end not in build.periods:
            problems.append(f"{single.label}: the fact's period is not on the page")
            continue
        column = 2 + build.periods.index(fact.period_end)
        cell = sheet.cell(row=single_at, column=column)
        millions = fact.value / Decimal(1_000_000)
        if cell.value is None or Decimal(str(cell.value)) != millions:
            problems.append(f"{cell.coordinate}: {cell.value} != {millions}")
        comment = cell.comment.text if cell.comment else ""
        if f"fact_id: {fact.fact_id}" not in comment:
            problems.append(f"{cell.coordinate}: comment has no fact id")
        if "locator: ixbrl:" not in comment:
            problems.append(f"{cell.coordinate}: comment has no XBRL locator")
        if build.manifest.source_url is not None and cell.hyperlink is None:
            problems.append(f"{cell.coordinate}: no link to the filing")
        for other in range(2, 2 + len(build.periods)):
            if other == column:
                continue
            empty = sheet.cell(row=single_at, column=other)
            if empty.value not in (None, ""):
                problems.append(f"{empty.coordinate}: a single holds one year")
        if document is not None and not document.resolve(fact.source_locator or ""):
            problems.append(f"{single.label}: locator does not resolve: {fact.source_locator}")

    sources = book["_Source_Ledger"]
    if sources.sheet_state != "hidden":
        problems.append(f"_Source_Ledger: sheet state is {sources.sheet_state!r}, not 'hidden'")
    rows = list(sources.iter_rows(min_row=2, values_only=True))
    if len(rows) != len(build.facts):
        problems.append(f"{len(rows)} source rows for {len(build.facts)} facts")
    if {str(row[0]) for row in rows} != {str(fact.fact_id) for fact in build.facts}:
        problems.append("the source sheet does not list every fact")
    for row in rows:
        if str(row[13]) != build.manifest.sha256:
            problems.append(f"source row carries a different hash: {row[0]}")
    if document is not None:
        for row in rows:
            if not document.resolve(str(row[12])):
                problems.append(f"source row locator does not resolve: {row[12]}")
    return tuple(problems)

# Sheet page grid system
GRID_SIZE = 10
