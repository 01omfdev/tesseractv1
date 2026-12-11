"""P4-01 — read-only inspection of a buyer workbook template.

The inspector answers "what is this template made of" without ever exposing
what it says: cell values are read only to skip empty cells and to collect the
number format and style of a cell that holds something, and no value enters
the model, a ``repr`` or a message. The file is opened for reading only and is
never written.

openpyxl is loaded normally rather than in read-only mode because read-only
mode hides charts. Links are not loaded (``keep_links=False``) and formulas are
never evaluated: a formula is recorded as its text.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from zipfile import BadZipFile

from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException
from openpyxl.worksheet.worksheet import Worksheet

MAX_TEMPLATE_BYTES = 50 * 1024 * 1024
ACCEPTED_SUFFIXES = frozenset({".xlsx", ".xlsm"})


class TemplateError(Exception):
    """The template cannot be inspected; the reason is named and short."""


@dataclass(frozen=True)
class StyleSummary:
    bold: bool
    size: float | None
    colour: str | None
    fill: str | None
    horizontal: str | None
    cell_count: int


@dataclass(frozen=True)
class ChartInfo:
    sheet: str
    kind: str
    has_title: bool
    series_count: int
    value_refs: tuple[str, ...]
    category_refs: tuple[str, ...]


@dataclass(frozen=True)
class SheetInspection:
    title: str
    state: str
    dimensions: str
    merged_ranges: tuple[str, ...]
    column_widths: tuple[tuple[str, float], ...]
    number_formats: tuple[str, ...]
    styles: tuple[StyleSummary, ...]


@dataclass(frozen=True)
class DefinedNameInfo:
    name: str
    scope: str
    refers_to: str


@dataclass(frozen=True)
class FormulaInfo:
    sheet: str
    cell: str
    formula: str


@dataclass(frozen=True)
class TemplateInspection:
    basename: str
    sha256: str
    sheet_count: int
    sheets: tuple[SheetInspection, ...]
    defined_names: tuple[DefinedNameInfo, ...]
    formulas: tuple[FormulaInfo, ...]
    charts: tuple[ChartInfo, ...]


def _colour(value: Any) -> str | None:
    if value is None:
        return None
    kind = getattr(value, "type", None)
    if kind == "rgb":
        return f"rgb:{value.rgb}"
    if kind == "theme":
        return f"theme:{value.theme}"
    if kind == "indexed":
        return f"indexed:{value.indexed}"
    return None


def _fill(value: Any) -> str | None:
    kind = getattr(value, "fill_type", None)
    if not kind:
        return None
    colour = _colour(getattr(value, "fgColor", None))
    return f"{kind}:{colour}" if colour else str(kind)


def _size(value: Any) -> float | None:
    return None if value is None else float(value)


def _style_key(cell: Any) -> tuple[bool, float | None, str | None, str | None, str | None]:
    font = cell.font
    return (
        bool(font.bold),
        _size(font.size),
        _colour(font.color),
        _fill(cell.fill),
        cell.alignment.horizontal,
    )


def _inspect_sheet(worksheet: Worksheet) -> SheetInspection:
    formats: set[str] = set()
    counts: dict[tuple[bool, float | None, str | None, str | None, str | None], int] = {}
    for row in worksheet.iter_rows():
        for cell in row:
            if cell.value is None:
                continue
            formats.add(cell.number_format)
            key = _style_key(cell)
            counts[key] = counts.get(key, 0) + 1
    styles = tuple(
        StyleSummary(
            bold=key[0],
            size=key[1],
            colour=key[2],
            fill=key[3],
            horizontal=key[4],
            cell_count=count,
        )
        for key, count in sorted(counts.items(), key=lambda item: (-item[1], repr(item[0])))
    )
    widths = tuple(
        (letter, float(dimension.width))
        for letter, dimension in worksheet.column_dimensions.items()
        if dimension.width is not None
    )
    return SheetInspection(
        title=worksheet.title,
        state=worksheet.sheet_state,
        dimensions=str(worksheet.dimensions),
        merged_ranges=tuple(sorted(str(item) for item in worksheet.merged_cells.ranges)),
        column_widths=tuple(sorted(widths)),
        number_formats=tuple(sorted(formats)),
        styles=styles,
    )


def _chart_ref(source: Any) -> str | None:
    if source is None:
        return None
    for attribute in ("numRef", "strRef"):
        reference = getattr(source, attribute, None)
        formula = getattr(reference, "f", None) if reference is not None else None
        if formula:
            return str(formula)
    return None


def _inspect_charts(worksheet: Worksheet) -> tuple[ChartInfo, ...]:
    found: list[ChartInfo] = []
    for chart in getattr(worksheet, "_charts", ()):
        values: list[str] = []
        categories: list[str] = []
        for series in chart.series:
            value_ref = _chart_ref(series.val)
            if value_ref is not None:
                values.append(value_ref)
            category_ref = _chart_ref(series.cat)
            if category_ref is not None:
                categories.append(category_ref)
        found.append(
            ChartInfo(
                sheet=worksheet.title,
                kind=type(chart).__name__,
                has_title=chart.title is not None,
                series_count=len(chart.series),
                value_refs=tuple(values),
                category_refs=tuple(categories),
            )
        )
    return tuple(found)


def _defined_names(names: Any, worksheets: tuple[Worksheet, ...]) -> tuple[DefinedNameInfo, ...]:
    found: dict[tuple[str, str], DefinedNameInfo] = {}
    for name in names.values():
        index = name.localSheetId
        if index is None:
            scope = "workbook"
        elif 0 <= index < len(worksheets):
            scope = worksheets[index].title
        else:
            scope = f"sheet {index}"
        item = DefinedNameInfo(
            name=str(name.name), scope=scope, refers_to=str(name.attr_text or "")
        )
        found[(item.name, item.scope)] = item
    for worksheet in worksheets:
        for name in worksheet.defined_names.values():
            item = DefinedNameInfo(
                name=str(name.name),
                scope=worksheet.title,
                refers_to=str(name.attr_text or ""),
            )
            found[(item.name, item.scope)] = item
    return tuple(sorted(found.values(), key=lambda item: (item.name, item.scope)))


def inspect_workbook(path: Path | str) -> TemplateInspection:
    """Inspect one template; the file is read and never modified."""
    template = Path(path)
    if not template.is_file():
        raise TemplateError(f"the template {template.name!r} does not exist")
    if template.suffix.lower() not in ACCEPTED_SUFFIXES:
        name = template.suffix or "(no extension)"
        raise TemplateError(
            f"unsupported template extension {name}; only .xlsx and .xlsm are inspected"
        )
    if template.stat().st_size > MAX_TEMPLATE_BYTES:
        raise TemplateError(
            f"the template {template.name!r} is larger than {MAX_TEMPLATE_BYTES} bytes"
        )
    try:
        workbook = load_workbook(template, keep_links=False)
    except (BadZipFile, InvalidFileException, EOFError, KeyError, OSError, ValueError) as error:
        raise TemplateError(
            f"the template {template.name!r} is not a readable XLSX package"
        ) from error
    try:
        worksheets = tuple(workbook.worksheets)
        if not worksheets:
            raise TemplateError(f"the template {template.name!r} has no sheets")
        formulas: list[FormulaInfo] = []
        charts: list[ChartInfo] = []
        for worksheet in worksheets:
            charts.extend(_inspect_charts(worksheet))
            for row in worksheet.iter_rows():
                for cell in row:
                    if isinstance(cell.value, str) and cell.value.startswith("="):
                        formulas.append(
                            FormulaInfo(
                                sheet=worksheet.title,
                                cell=cell.coordinate,
                                formula=cell.value,
                            )
                        )
        sheets = tuple(_inspect_sheet(worksheet) for worksheet in worksheets)
        inspection = TemplateInspection(
            basename=template.name,
            sha256=hashlib.sha256(template.read_bytes()).hexdigest(),
            sheet_count=len(worksheets),
            sheets=sheets,
            defined_names=_defined_names(workbook.defined_names, worksheets),
            formulas=tuple(formulas),
            charts=tuple(charts),
        )
    finally:
        workbook.close()
    return inspection


def _cells(items: tuple[str, ...]) -> str:
    return ", ".join(items) if items else "—"


def render_markdown(inspection: TemplateInspection, *, run_at: str | None = None) -> str:
    """Render the inspection; only structure and formats, never a cell value."""
    per_sheet_formulas: dict[str, int] = {}
    for formula in inspection.formulas:
        per_sheet_formulas[formula.sheet] = per_sheet_formulas.get(formula.sheet, 0) + 1
    per_sheet_charts: dict[str, int] = {}
    for chart in inspection.charts:
        per_sheet_charts[chart.sheet] = per_sheet_charts.get(chart.sheet, 0) + 1
    merged_total = sum(len(sheet.merged_ranges) for sheet in inspection.sheets)

    lines: list[str] = [f"# P4-01 template inspection — {inspection.basename}"]
    if run_at is not None:
        lines += ["", f"Run: {run_at}."]
    lines += [
        "",
        f"sha256: `{inspection.sha256}`",
        "",
        (
            f"sheets: {inspection.sheet_count}; defined names: {len(inspection.defined_names)}; "
            f"formulas: {len(inspection.formulas)}; merged ranges: {merged_total}; "
            f"charts: {len(inspection.charts)}"
        ),
        "",
        "## Sheets",
        "",
        "| Sheet | State | Dimensions | Merged | Formulas | Charts | Widths set |",
        "|---|---|---|---:|---:|---:|---:|",
    ]
    for sheet in inspection.sheets:
        lines.append(
            f"| {sheet.title} | {sheet.state} | {sheet.dimensions} | "
            f"{len(sheet.merged_ranges)} | {per_sheet_formulas.get(sheet.title, 0)} | "
            f"{per_sheet_charts.get(sheet.title, 0)} | {len(sheet.column_widths)} |"
        )
    lines += [
        "",
        "## Defined names",
        "",
        "| Name | Scope | Refers to |",
        "|---|---|---|",
    ]
    for defined in inspection.defined_names:
        lines.append(f"| {defined.name} | {defined.scope} | `{defined.refers_to}` |")
    if not inspection.defined_names:
        lines.append("| — | — | — |")
    lines += [
        "",
        "## Merged ranges",
        "",
        "| Sheet | Ranges |",
        "|---|---|",
    ]
    for sheet in inspection.sheets:
        lines.append(f"| {sheet.title} | {_cells(sheet.merged_ranges)} |")
    lines += [
        "",
        "## Column widths",
        "",
        "| Sheet | Widths |",
        "|---|---|",
    ]
    for sheet in inspection.sheets:
        widths = ", ".join(f"{letter}={width:g}" for letter, width in sheet.column_widths)
        lines.append(f"| {sheet.title} | {widths or '—'} |")
    lines += [
        "",
        "## Number formats",
        "",
        "| Sheet | Formats |",
        "|---|---|",
    ]
    for sheet in inspection.sheets:
        lines.append(f"| {sheet.title} | {_cells(sheet.number_formats)} |")
    lines += [
        "",
        "## Charts",
        "",
        "| Sheet | Kind | Title | Series | Values | Categories |",
        "|---|---|---|---:|---|---|",
    ]
    for chart in inspection.charts:
        lines.append(
            f"| {chart.sheet} | {chart.kind} | {'yes' if chart.has_title else 'no'} | "
            f"{chart.series_count} | {_cells(chart.value_refs)} | "
            f"{_cells(chart.category_refs)} |"
        )
    if not inspection.charts:
        lines.append("| — | — | — | 0 | — | — |")
    lines += [
        "",
        "## Style summary",
        "",
        "| Sheet | Bold | Size | Colour | Fill | Align | Cells |",
        "|---|---|---|---|---|---|---:|",
    ]
    for sheet in inspection.sheets:
        for style in sheet.styles:
            lines.append(
                f"| {sheet.title} | {'yes' if style.bold else 'no'} | "
                f"{'—' if style.size is None else f'{style.size:g}'} | "
                f"{style.colour or '—'} | {style.fill or '—'} | "
                f"{style.horizontal or '—'} | {style.cell_count} |"
            )
    return "\n".join(lines) + "\n"


__all__ = [
    "ACCEPTED_SUFFIXES",
    "MAX_TEMPLATE_BYTES",
    "ChartInfo",
    "DefinedNameInfo",
    "FormulaInfo",
    "SheetInspection",
    "StyleSummary",
    "TemplateError",
    "TemplateInspection",
    "inspect_workbook",
    "render_markdown",
]

# Template engine with variable substitution
TEMPLATE_VARIABLES = ["name", "date", "value", "currency"]
