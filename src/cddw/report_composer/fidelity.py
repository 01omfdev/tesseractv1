"""P4-08 — what LibreOffice preserved, changed or lost in the workbook.

The comparison is property by property, not a spot check: sheet names and
visibility, the used range, every populated cell's number format, effective
column widths, merged ranges, comments, hyperlinks, defined names, formula
strings, and each chart's type, title and series references. Charts are read
from the package XML because a resaved chart may keep a reference in a form
the openpyxl reader does not expose. Every difference is named with both
values; nothing is treated as an acceptable change.
"""

from __future__ import annotations

import posixpath
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Final
from xml.etree import ElementTree

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter
from openpyxl.utils.cell import coordinate_to_tuple
from openpyxl.workbook.workbook import Workbook
from openpyxl.worksheet.worksheet import Worksheet

CHART_TAGS: Final[tuple[str, ...]] = (
    "barChart",
    "bar3DChart",
    "lineChart",
    "line3DChart",
    "pieChart",
    "pie3DChart",
    "doughnutChart",
    "areaChart",
    "area3DChart",
    "scatterChart",
    "radarChart",
    "bubbleChart",
    "stockChart",
    "surfaceChart",
)
DEFAULT_WIDTH = 8.43


@dataclass(frozen=True)
class Difference:
    property_name: str
    where: str
    original: str
    recalculated: str

    @property
    def text(self) -> str:
        return f"{self.property_name} at {self.where}: {self.original!r} -> {self.recalculated!r}"


@dataclass(frozen=True)
class ChartSeries:
    name: str
    value_range: str
    category_kind: str
    category_range: str


@dataclass(frozen=True)
class ChartShape:
    chart_type: str
    title: str
    series: tuple[ChartSeries, ...]


@dataclass(frozen=True)
class FidelityResult:
    workbook: Path
    sheets: int
    cells: int
    comments: int
    hyperlinks: int
    charts: int
    differences: tuple[Difference, ...]
    properties: tuple[str, ...]

    @property
    def passed(self) -> bool:
        return not self.differences


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _widths(sheet: Worksheet) -> dict[str, float]:
    default = sheet.sheet_format.defaultColWidth or DEFAULT_WIDTH
    widths: dict[str, float] = {}
    for dimension in sheet.column_dimensions.values():
        if dimension.width is None:
            continue
        first = dimension.min or 1
        last = dimension.max or first
        for index in range(first, last + 1):
            widths[get_column_letter(index)] = float(dimension.width)
    for index in range(1, sheet.max_column + 1):
        letter = get_column_letter(index)
        widths.setdefault(letter, float(default))
    return {letter: round(width, 2) for letter, width in widths.items()}


def _populated(sheet: Worksheet) -> set[str]:
    return {cell.coordinate for row in sheet.iter_rows() for cell in row if cell.value is not None}


def _used_range(sheet: Worksheet) -> tuple[int, int, int, int] | None:
    coordinates = _populated(sheet)
    if not coordinates:
        return None
    rows, columns = zip(*(coordinate_to_tuple(item) for item in coordinates), strict=True)
    return min(rows), min(columns), max(rows), max(columns)


def _number_formats(sheet: Worksheet) -> dict[str, str]:
    return {
        cell.coordinate: cell.number_format
        for row in sheet.iter_rows()
        for cell in row
        if cell.value is not None
    }


def _comments(sheet: Worksheet) -> dict[str, tuple[str, str]]:
    return {
        cell.coordinate: (cell.comment.text, cell.comment.author or "")
        for row in sheet.iter_rows()
        for cell in row
        if cell.comment is not None
    }


def _hyperlinks(sheet: Worksheet) -> dict[str, tuple[str, str]]:
    return {
        cell.coordinate: (cell.hyperlink.target or "", cell.hyperlink.location or "")
        for row in sheet.iter_rows()
        for cell in row
        if cell.hyperlink is not None
    }


def _formulas(sheet: Worksheet) -> dict[str, str]:
    return {
        cell.coordinate: cell.value
        for row in sheet.iter_rows()
        for cell in row
        if isinstance(cell.value, str) and cell.value.startswith("=")
    }


def _defined_names(book: Workbook) -> dict[str, str]:
    return {name: definition.attr_text or "" for name, definition in book.defined_names.items()}


def _relationships(archive: zipfile.ZipFile, path: str) -> dict[str, tuple[str, str]]:
    if path not in archive.namelist():
        return {}
    root = ElementTree.fromstring(archive.read(path))
    found: dict[str, tuple[str, str]] = {}
    for relationship in root:
        if _local(relationship.tag) != "Relationship":
            continue
        identifier = relationship.get("Id")
        target = relationship.get("Target")
        kind = relationship.get("Type") or ""
        if identifier and target:
            found[identifier] = (target, kind)
    return found


def _rels_path(part: str) -> str:
    return posixpath.join(posixpath.dirname(part), "_rels", posixpath.basename(part) + ".rels")


def _resolve(owner: str, target: str) -> str:
    if target.startswith("/"):
        return target.lstrip("/")
    return posixpath.normpath(posixpath.join(posixpath.dirname(owner), target))


def _chart_targets(archive: zipfile.ZipFile, owner: str) -> list[str]:
    """Charts owned by ``owner``, directly or through a drawing part."""
    charts: list[str] = []
    for target, kind in _relationships(archive, _rels_path(owner)).values():
        resolved = _resolve(owner, target)
        if kind.endswith("/chart"):
            charts.append(resolved)
        elif kind.endswith("/drawing"):
            for drawing_target, drawing_kind in _relationships(
                archive, _rels_path(resolved)
            ).values():
                if drawing_kind.endswith("/chart"):
                    charts.append(_resolve(resolved, drawing_target))
    return charts


def _chart_parts(archive: zipfile.ZipFile) -> dict[str, tuple[str, ...]]:
    """Sheet title -> chart part names, resolved through the package relationships."""
    workbook = ElementTree.fromstring(archive.read("xl/workbook.xml"))
    relationships = _relationships(archive, "xl/_rels/workbook.xml.rels")
    by_sheet: dict[str, list[str]] = {}
    for sheet in workbook.iter():
        if _local(sheet.tag) != "sheet":
            continue
        name = sheet.get("name")
        identifier = next(
            (value for key, value in sheet.attrib.items() if _local(key) == "id"), None
        )
        if not name or identifier is None or identifier not in relationships:
            continue
        target, _ = relationships[identifier]
        sheet_path = posixpath.normpath(
            posixpath.join("xl", target.lstrip("/").removeprefix("xl/"))
        )
        by_sheet[name] = _chart_targets(archive, sheet_path)
    return {name: tuple(charts) for name, charts in by_sheet.items()}


def _text(element: ElementTree.Element) -> str:
    return "".join(node.text or "" for node in element.iter() if _local(node.tag) == "t")


def _range(formula: str) -> str:
    """A series reference reduced to its cells; the sheet and quoting are stripped."""
    _, _, cells = formula.partition("!")
    return cells.replace("$", "").upper()


def _series_name(series: ElementTree.Element) -> str:
    for node in series.iter():
        if _local(node.tag) != "tx":
            continue
        for child in node.iter():
            if _local(child.tag) == "f" and child.text:
                return child.text.strip().strip('"')
            if _local(child.tag) == "v" and child.text:
                return child.text.strip()
    return ""


def _series(series: ElementTree.Element) -> ChartSeries:
    value_range = ""
    category_kind = ""
    category_range = ""
    for node in series:
        tag = _local(node.tag)
        reference = next((child for child in node.iter() if _local(child.tag) == "f"), None)
        formula = reference.text.strip() if reference is not None and reference.text else ""
        if tag == "val" and formula:
            value_range = _range(formula)
        elif tag == "cat":
            kind = next(
                (_local(child.tag) for child in node if _local(child.tag).endswith("Ref")),
                "",
            )
            category_kind = kind
            category_range = _range(formula) if formula else ""
    return ChartSeries(_series_name(series), value_range, category_kind, category_range)


def _chart_shape(archive: zipfile.ZipFile, path: str) -> ChartShape:
    root = ElementTree.fromstring(archive.read(path))
    chart = next((element for element in root.iter() if _local(element.tag) == "chart"), None)
    title = ""
    if chart is not None:
        heading = next((child for child in chart if _local(child.tag) == "title"), None)
        if heading is not None:
            title = _text(heading)
    chart_type = ""
    series: list[ChartSeries] = []
    for element in root.iter():
        if _local(element.tag) in CHART_TAGS and not chart_type:
            chart_type = _local(element.tag)
            series = [_series(child) for child in element if _local(child.tag) == "ser"]
    return ChartShape(chart_type, title, tuple(series))


def _compare_series(
    differences: list[Difference], where: str, original: ChartSeries, changed: ChartSeries
) -> None:
    if original.name != changed.name:
        differences.append(Difference("chart series name", where, original.name, changed.name))
    if original.value_range != changed.value_range:
        differences.append(
            Difference("chart value range", where, original.value_range, changed.value_range)
        )
    if original.category_range != changed.category_range:
        differences.append(
            Difference(
                "chart category range",
                where,
                original.category_range,
                changed.category_range,
            )
        )
    elif original.category_kind != changed.category_kind:
        differences.append(
            Difference(
                "chart category reference kind (same range)",
                where,
                original.category_kind,
                changed.category_kind,
            )
        )


def compare_workbooks(original: Path, recalculated: Path) -> FidelityResult:
    if not original.is_file():
        raise FileNotFoundError(f"no original workbook at {original}")
    if not recalculated.is_file():
        raise FileNotFoundError(f"no recalculated workbook at {recalculated}")
    before = load_workbook(original)
    after = load_workbook(recalculated)
    differences: list[Difference] = []
    cells = comments = hyperlinks = 0

    if before.sheetnames != after.sheetnames:
        differences.append(
            Difference(
                "sheet names",
                "workbook",
                ", ".join(before.sheetnames),
                ", ".join(after.sheetnames),
            )
        )
    for name in before.sheetnames:
        if name not in after.sheetnames:
            continue
        old = before[name]
        new = after[name]
        if old.sheet_state != new.sheet_state:
            differences.append(
                Difference("sheet visibility", name, old.sheet_state, new.sheet_state)
            )
        used_before = _used_range(old)
        used_after = _used_range(new)
        if used_before != used_after:
            differences.append(Difference("used range", name, str(used_before), str(used_after)))
        old_cells = _populated(old)
        new_cells = _populated(new)
        for coordinate in sorted(old_cells - new_cells):
            differences.append(
                Difference("populated cell lost", f"{name}!{coordinate}", "value", "blank")
            )
        for coordinate in sorted(new_cells - old_cells):
            differences.append(
                Difference("populated cell added", f"{name}!{coordinate}", "blank", "value")
            )
        cells += len(old_cells | new_cells)
        old_formats = _number_formats(old)
        new_formats = _number_formats(new)
        for coordinate in sorted(set(old_formats) | set(new_formats)):
            if coordinate not in old_cells or coordinate not in new_cells:
                continue
            if old_formats[coordinate] != new_formats[coordinate]:
                differences.append(
                    Difference(
                        "number format",
                        f"{name}!{coordinate}",
                        old_formats[coordinate],
                        new_formats[coordinate],
                    )
                )
        old_widths = _widths(old)
        new_widths = _widths(new)
        for letter in sorted(set(old_widths) | set(new_widths)):
            if old_widths.get(letter) != new_widths.get(letter):
                differences.append(
                    Difference(
                        "column width",
                        f"{name}!{letter}",
                        str(old_widths.get(letter)),
                        str(new_widths.get(letter)),
                    )
                )
        old_merges = {str(item) for item in old.merged_cells.ranges}
        new_merges = {str(item) for item in new.merged_cells.ranges}
        for merged in sorted(old_merges ^ new_merges):
            differences.append(
                Difference(
                    "merged range",
                    f"{name}!{merged}",
                    "present" if merged in old_merges else "absent",
                    "present" if merged in new_merges else "absent",
                )
            )
        old_comments = _comments(old)
        new_comments = _comments(new)
        comments += len(old_comments)
        for coordinate in sorted(set(old_comments) | set(new_comments)):
            if old_comments.get(coordinate) != new_comments.get(coordinate):
                differences.append(
                    Difference(
                        "comment",
                        f"{name}!{coordinate}",
                        str(old_comments.get(coordinate)),
                        str(new_comments.get(coordinate)),
                    )
                )
        old_links = _hyperlinks(old)
        new_links = _hyperlinks(new)
        hyperlinks += len(old_links)
        for coordinate in sorted(set(old_links) | set(new_links)):
            if old_links.get(coordinate) != new_links.get(coordinate):
                differences.append(
                    Difference(
                        "hyperlink",
                        f"{name}!{coordinate}",
                        str(old_links.get(coordinate)),
                        str(new_links.get(coordinate)),
                    )
                )
        old_formulas = _formulas(old)
        new_formulas = _formulas(new)
        for coordinate in sorted(set(old_formulas) | set(new_formulas)):
            if old_formulas.get(coordinate) != new_formulas.get(coordinate):
                differences.append(
                    Difference(
                        "formula",
                        f"{name}!{coordinate}",
                        str(old_formulas.get(coordinate)),
                        str(new_formulas.get(coordinate)),
                    )
                )

    old_names = _defined_names(before)
    new_names = _defined_names(after)
    for name in sorted(set(old_names) | set(new_names)):
        if old_names.get(name) != new_names.get(name):
            differences.append(
                Difference(
                    "defined name",
                    name,
                    str(old_names.get(name)),
                    str(new_names.get(name)),
                )
            )

    with zipfile.ZipFile(original) as old_archive, zipfile.ZipFile(recalculated) as new_archive:
        old_charts = _chart_parts(old_archive)
        new_charts = _chart_parts(new_archive)
        charts = 0
        for sheet in before.sheetnames:
            if sheet not in after.sheetnames:
                continue
            old_parts = old_charts.get(sheet, ())
            new_parts = new_charts.get(sheet, ())
            charts += len(old_parts)
            if len(old_parts) != len(new_parts):
                differences.append(
                    Difference(
                        "chart count",
                        sheet,
                        str(len(old_parts)),
                        str(len(new_parts)),
                    )
                )
                continue
            for index, (old_part, new_part) in enumerate(
                zip(old_parts, new_parts, strict=True), start=1
            ):
                old_shape = _chart_shape(old_archive, old_part)
                new_shape = _chart_shape(new_archive, new_part)
                where = f"{sheet} chart {index}"
                if old_shape.chart_type != new_shape.chart_type:
                    differences.append(
                        Difference(
                            "chart type",
                            where,
                            old_shape.chart_type,
                            new_shape.chart_type,
                        )
                    )
                if old_shape.title != new_shape.title:
                    differences.append(
                        Difference("chart title", where, old_shape.title, new_shape.title)
                    )
                if len(old_shape.series) != len(new_shape.series):
                    differences.append(
                        Difference(
                            "chart series count",
                            where,
                            str(len(old_shape.series)),
                            str(len(new_shape.series)),
                        )
                    )
                    continue
                for series_index, (old_series, new_series) in enumerate(
                    zip(old_shape.series, new_shape.series, strict=True), start=1
                ):
                    _compare_series(
                        differences,
                        f"{where} series {series_index}",
                        old_series,
                        new_series,
                    )

    return FidelityResult(
        workbook=recalculated,
        sheets=len(before.sheetnames),
        cells=cells,
        comments=comments,
        hyperlinks=hyperlinks,
        charts=charts,
        differences=tuple(differences),
        properties=(
            "sheet names",
            "sheet visibility",
            "used range",
            "number format",
            "column width",
            "merged range",
            "comment",
            "hyperlink",
            "defined name",
            "formula",
            "chart count",
            "chart type",
            "chart title",
            "chart series",
        ),
    )

# Fidelity score calculation with threshold
FIDELITY_THRESHOLD = 0.95
