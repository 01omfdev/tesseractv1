"""P4-02 — write numbers and labels into a copy of a buyer workbook.

"In-place" is a copy: the template is hashed and copied with
``shutil.copyfile``, the copy is opened, and the template itself is never
opened for writing. Every target is resolved and checked before the first
value is assigned, so a batch with one bad target leaves no output file.

A number is written as the workbook's IEEE double, and a ``Decimal`` is
refused unless it survives that double exactly, so the stored number can never
drift from the ledger value. A string starting with ``=`` is refused, so a
label can never become a formula. The cell's existing style is not touched.

The receipt reopens the saved copy, reads every written cell back, and reports
the structural differences ``compare_workbooks`` found. The caller's own
writes are excluded from that list: the fidelity comparison counts a newly
populated cell (and the used-range extension it can cause) as a change, and
those are the changes the caller asked for, not fidelity loss.
"""

from __future__ import annotations

import hashlib
import re
import shutil
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

from openpyxl import load_workbook
from openpyxl.cell.cell import MergedCell
from openpyxl.utils.cell import coordinate_to_tuple
from openpyxl.workbook.workbook import Workbook

from .fidelity import Difference, compare_workbooks

WRITABLE_SUFFIXES = frozenset({".xlsx", ".xlsm"})
MAX_SIGNIFICANT_DIGITS = 15

_CELL = re.compile(r"^\$?([A-Za-z]{1,3})\$?([0-9]{1,7})$")


class BuyerModelError(Exception):
    """The batch cannot be written; the reason is named and short."""


@dataclass(frozen=True)
class CellWrite:
    target: str
    value: Decimal | str


@dataclass(frozen=True)
class WriteReceipt:
    template_basename: str
    template_sha256: str
    output_basename: str
    output_sha256: str
    targets: tuple[str, ...]
    fidelity_differences: tuple[Difference, ...]


@dataclass(frozen=True)
class _Planned:
    sheet: str
    coordinate: str
    value: Decimal | str


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _checked_value(target: str, value: object) -> Decimal | str:
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise BuyerModelError(f"the value at {target!r} is not a finite Decimal")
        if len(value.as_tuple().digits) > MAX_SIGNIFICANT_DIGITS:
            raise BuyerModelError(
                f"the value at {target!r} needs more than {MAX_SIGNIFICANT_DIGITS} "
                "significant digits"
            )
        if Decimal(str(float(value))) != value:
            raise BuyerModelError(
                f"the value at {target!r} cannot round-trip through the workbook's double"
            )
        return value
    if isinstance(value, str):
        if value.startswith("="):
            raise BuyerModelError(
                f"the value at {target!r} starts with '='; formulas are never written"
            )
        return value
    raise BuyerModelError(
        f"the value at {target!r} is a {type(value).__name__}; only Decimal and str are written"
    )


def _coordinate(text: str, where: str) -> str:
    match = _CELL.match(text.strip())
    if match is None or int(match.group(2)) < 1:
        raise BuyerModelError(f"{where} is not a single cell coordinate")
    return f"{match.group(1).upper()}{int(match.group(2))}"


def _unquoted(sheet: str) -> str:
    if len(sheet) >= 2 and sheet.startswith("'") and sheet.endswith("'"):
        return sheet[1:-1].replace("''", "'")
    return sheet


def _definition_cell(name: str, definition: Any, scope: str | None) -> tuple[str, str]:
    text = str(getattr(definition, "attr_text", "") or "").strip()
    sheet = scope
    if "!" in text:
        sheet_part, _, text = text.rpartition("!")
        sheet = _unquoted(sheet_part.strip())
    if sheet is None:
        raise BuyerModelError(f"the defined name {name!r} does not point at one cell")
    return sheet, _coordinate(text, f"the defined name {name!r}")


def _local_scope(book: Workbook, index: Any) -> str | None:
    if index is None or not 0 <= index < len(book.worksheets):
        return None
    return str(book.worksheets[index].title)


def _defined_target(book: Workbook, name: str) -> tuple[str, str]:
    workbook_matches: list[tuple[str, str]] = []
    local_matches: list[tuple[str, str]] = []
    for definition in book.defined_names.values():
        if str(definition.name) != name:
            continue
        scope = _local_scope(book, definition.localSheetId)
        item = _definition_cell(name, definition, scope)
        (workbook_matches if scope is None else local_matches).append(item)
    for worksheet in book.worksheets:
        for definition in worksheet.defined_names.values():
            if str(definition.name) == name:
                local_matches.append(_definition_cell(name, definition, worksheet.title))
    if workbook_matches:
        return workbook_matches[0]
    unique = sorted(set(local_matches))
    if not unique:
        raise BuyerModelError(f"no defined name {name!r} in the workbook or its sheets")
    if len(unique) > 1:
        sheets = ", ".join(sheet for sheet, _ in unique)
        raise BuyerModelError(
            f"the defined name {name!r} is defined on more than one sheet ({sheets}); "
            "write sheet!A1 instead"
        )
    return unique[0]


def _target(book: Workbook, target: str) -> tuple[str, str]:
    if "!" not in target:
        sheet, coordinate = _defined_target(book, target)
    else:
        sheet, _, text = target.partition("!")
        coordinate = _coordinate(text, f"the target {target!r}")
    if sheet not in book.sheetnames:
        raise BuyerModelError(f"the workbook has no sheet {sheet!r}")
    return sheet, coordinate


def _plan(book: Workbook, writes: Sequence[CellWrite]) -> tuple[_Planned, ...]:
    planned: list[_Planned] = []
    seen: set[tuple[str, str]] = set()
    for write in writes:
        sheet, coordinate = _target(book, write.target)
        if (sheet, coordinate) in seen:
            raise BuyerModelError(f"two writes target {sheet}!{coordinate}")
        seen.add((sheet, coordinate))
        planned.append(_Planned(sheet, coordinate, _checked_value(write.target, write.value)))
    return tuple(planned)


def _check_writable(book: Workbook, planned: Sequence[_Planned]) -> None:
    for planned_sheet in {item.sheet for item in planned}:
        if book[planned_sheet].protection.sheet:
            raise BuyerModelError(
                f"the sheet {planned_sheet!r} is protected; nothing can be written"
            )
    for item in planned:
        cell = book[item.sheet][item.coordinate]
        where = f"{item.sheet}!{item.coordinate}"
        if cell.data_type == "f":
            raise BuyerModelError(f"{where} holds a formula; a formula is never overwritten")
        if isinstance(cell, MergedCell):
            raise BuyerModelError(
                f"{where} is inside a merged range; only its top-left cell can be written"
            )


def _expected_ranges(book: Workbook, planned: Sequence[_Planned]) -> dict[str, str]:
    by_sheet: dict[str, list[str]] = {}
    for item in planned:
        by_sheet.setdefault(item.sheet, []).append(item.coordinate)
    ranges: dict[str, str] = {}
    for sheet, coordinates in by_sheet.items():
        worksheet = book[sheet]
        points = [
            (cell.row, cell.column)
            for row in worksheet.iter_rows()
            for cell in row
            if cell.value is not None
        ]
        points.extend(coordinate_to_tuple(coordinate) for coordinate in coordinates)
        rows = [row for row, _ in points]
        columns = [column for _, column in points]
        ranges[sheet] = str((min(rows), min(columns), max(rows), max(columns)))
    return ranges


def _write(book: Workbook, planned: Sequence[_Planned]) -> None:
    for item in planned:
        book[item.sheet][item.coordinate].value = (
            float(item.value) if isinstance(item.value, Decimal) else item.value
        )


def _read_back(output: Path, planned: Sequence[_Planned]) -> None:
    book = load_workbook(output, keep_vba=output.suffix.lower() == ".xlsm")
    try:
        for item in planned:
            value = book[item.sheet][item.coordinate].value
            if isinstance(item.value, str):
                matched = isinstance(value, str) and value == item.value
            else:
                matched = (
                    isinstance(value, (int, float))
                    and not isinstance(value, bool)
                    and Decimal(str(value)) == item.value
                )
            if not matched:
                raise BuyerModelError(
                    f"the value at {item.sheet}!{item.coordinate} did not read back"
                )
    finally:
        book.close()


def _unexplained(
    differences: tuple[Difference, ...],
    planned: Sequence[_Planned],
    ranges: dict[str, str],
) -> tuple[Difference, ...]:
    targets = {(item.sheet, item.coordinate) for item in planned}
    kept: list[Difference] = []
    for difference in differences:
        if difference.property_name == "populated cell added":
            sheet, _, coordinate = difference.where.partition("!")
            if (sheet, coordinate) in targets:
                continue
        if (
            difference.property_name == "used range"
            and difference.where in ranges
            and difference.recalculated == ranges[difference.where]
        ):
            continue
        kept.append(difference)
    return tuple(kept)


def write_cells(
    template: Path | str, output: Path | str, writes: Sequence[CellWrite]
) -> WriteReceipt:
    """Copy ``template`` to ``output`` and write every cell; the template is untouched."""
    source = Path(template)
    target = Path(output)
    if not source.is_file():
        raise BuyerModelError(f"the template {source.name!r} does not exist")
    for path, role in ((source, "template"), (target, "output")):
        if path.suffix.lower() not in WRITABLE_SUFFIXES:
            name = path.suffix or "(no extension)"
            raise BuyerModelError(
                f"unsupported {role} extension {name}; only .xlsx and .xlsm are written"
            )
    if source.resolve() == target.resolve():
        raise BuyerModelError("the template and the output are the same path")
    if target.exists():
        raise BuyerModelError(f"the output {target.name!r} already exists")
    batch = tuple(writes)
    if not batch:
        raise BuyerModelError("no cells to write")
    template_sha256 = _sha256(source)

    shutil.copyfile(source, target)
    try:
        work = load_workbook(target, keep_vba=target.suffix.lower() == ".xlsm")
        try:
            planned = _plan(work, batch)
            _check_writable(work, planned)
            ranges = _expected_ranges(work, planned)
            _write(work, planned)
            work.save(target)
        finally:
            work.close()
        _read_back(target, planned)
        differences = _unexplained(compare_workbooks(source, target).differences, planned, ranges)
    except Exception:
        target.unlink(missing_ok=True)
        raise

    return WriteReceipt(
        template_basename=source.name,
        template_sha256=template_sha256,
        output_basename=target.name,
        output_sha256=_sha256(target),
        targets=tuple(f"{item.sheet}!{item.coordinate}" for item in planned),
        fidelity_differences=differences,
    )


__all__ = [
    "MAX_SIGNIFICANT_DIGITS",
    "WRITABLE_SUFFIXES",
    "BuyerModelError",
    "CellWrite",
    "WriteReceipt",
    "write_cells",
]

# Buyer journey mapping with stages
BUYER_JOURNEY_STAGES = ["awareness", "consideration", "decision", "retention"]
