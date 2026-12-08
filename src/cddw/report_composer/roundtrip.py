"""P4-07 — the recalculated workbook checked cell by cell against Python.

Three questions are asked of the file LibreOffice returned: does it contain an
Excel error literal anywhere; does every derived cell hold the value the same
Python arithmetic in ``cddw.analysis.calc`` produces; and does every formula
the page writer emitted still exist as a formula rather than a pasted number.
A formula cell with no cached value is a failure, because it proves the engine
did not recalculate the file the reader would open.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Final

from openpyxl import load_workbook
from openpyxl.workbook.workbook import Workbook

from ..analysis.calc import Quantity
from ..source_ledger.enums import Unit

ERROR_LITERALS: Final[tuple[str, ...]] = (
    "#REF!",
    "#DIV/0!",
    "#VALUE!",
    "#NAME?",
    "#N/A",
    "#NUM!",
    "#NULL!",
)
ERROR_PREFIX = "Err:"
MARKET_SHEET = "Market"
FLOAT_NOISE_CEILING = Decimal("1e-12")
MEASURED_TOLERANCE_FLOOR = Decimal("1e-15")


@dataclass(frozen=True)
class ErrorLiteral:
    sheet: str
    coordinate: str
    literal: str


@dataclass(frozen=True)
class CellDelta:
    sheet: str
    coordinate: str
    formula: str
    expected: Decimal
    cached: Decimal | None
    delta: Decimal | None
    passed: bool

    @property
    def key(self) -> str:
        return f"{self.sheet}!{self.coordinate}"


@dataclass(frozen=True)
class FormulaProblem:
    sheet: str
    coordinate: str
    reason: str
    expected: str
    found: str | None

    @property
    def key(self) -> str:
        return f"{self.sheet}!{self.coordinate}"


@dataclass(frozen=True)
class RoundTripResult:
    workbook: Path
    formula_cells: int
    deltas: tuple[CellDelta, ...]
    problems: tuple[FormulaProblem, ...]
    literals: tuple[ErrorLiteral, ...]
    tolerance: Decimal

    @property
    def largest_delta(self) -> Decimal:
        measured = [item.delta for item in self.deltas if item.delta is not None]
        return max(measured, default=Decimal(0))

    @property
    def passed(self) -> bool:
        return not self.literals and not self.problems and all(item.passed for item in self.deltas)


def excel_scalar(quantity: Quantity) -> Decimal:
    """A quantity's value as the cell stores it: percent points become a 0-1 ratio."""
    if quantity.unit is Unit.PERCENT:
        return quantity.value / 100
    return quantity.value


def tolerance_for(measured: Decimal) -> Decimal:
    """The next power of ten above the largest delta, capped at floating-point noise.

    The cap is what stops a genuinely wrong value from widening the tolerance
    until it passes: a delta above the ceiling stays a failure.
    """
    if measured == 0:
        return MEASURED_TOLERANCE_FLOOR
    if measured > FLOAT_NOISE_CEILING:
        return FLOAT_NOISE_CEILING
    return Decimal(1).scaleb(measured.adjusted() + 1)


def _normalise_formula(text: str) -> str:
    return text.replace("_xlfn.", "").upper().replace(" ", "")


def _split(key: str) -> tuple[str, str]:
    sheet, separator, coordinate = key.partition("!")
    if not separator or not sheet or not coordinate:
        raise ValueError(f"a cell key must be 'Sheet!A1', not {key!r}")
    return sheet, coordinate


def _cached_decimal(value: object) -> Decimal | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return Decimal(str(value))


def _formula_cells(book: Workbook) -> dict[str, str]:
    found: dict[str, str] = {}
    for sheet in book.worksheets:
        for row in sheet.iter_rows():
            for cell in row:
                if isinstance(cell.value, str) and cell.value.startswith("="):
                    found[f"{sheet.title}!{cell.coordinate}"] = cell.value
    return found


def verify_roundtrip(
    original: Path,
    recalculated: Path,
    *,
    expectations: Mapping[str, Quantity],
    expected_formulas: Mapping[str, str],
    tolerance: Decimal,
) -> RoundTripResult:
    """Check the recalculated file against Python expectations and the writer's formulas.

    ``expectations`` and ``expected_formulas`` are keyed ``"Sheet!A1"``. The
    tolerance is supplied by the caller so the report can state the measured
    basis rather than hide a constant.
    """
    if not original.is_file():
        raise FileNotFoundError(f"no original workbook at {original}")
    if not recalculated.is_file():
        raise FileNotFoundError(f"no recalculated workbook at {recalculated}")
    structure = load_workbook(recalculated, data_only=False)
    values = load_workbook(recalculated, data_only=True)
    found = _formula_cells(structure)

    literals: list[ErrorLiteral] = []
    for worksheet in values.worksheets:
        for row in worksheet.iter_rows():
            for cell in row:
                text = cell.value
                if isinstance(text, str) and (
                    text in ERROR_LITERALS or text.startswith(ERROR_PREFIX)
                ):
                    literals.append(ErrorLiteral(worksheet.title, cell.coordinate, text))

    problems: list[FormulaProblem] = []
    for key, formula in sorted(expected_formulas.items()):
        sheet, coordinate = _split(key)
        structure_cell = structure[sheet][coordinate]
        found_formula = found.get(key)
        if found_formula is None:
            shown = structure_cell.value
            problems.append(
                FormulaProblem(
                    sheet,
                    coordinate,
                    "formula is gone"
                    + (" (a number replaced it)" if isinstance(shown, int | float) else ""),
                    formula,
                    None if shown is None else str(shown),
                )
            )
        elif _normalise_formula(found_formula) != _normalise_formula(formula):
            problems.append(
                FormulaProblem(sheet, coordinate, "formula changed", formula, found_formula)
            )

    missing_formula = sorted(set(expectations) - set(expected_formulas))
    if missing_formula:
        raise ValueError(f"expectations without a formula: {', '.join(missing_formula)}")
    expected_cells = set(expectations)
    for key in sorted(set(found) - set(expected_formulas)):
        sheet, coordinate = _split(key)
        problems.append(
            FormulaProblem(
                sheet,
                coordinate,
                "unexpected formula cell cannot be verified",
                "",
                found[key],
            )
        )

    deltas: list[CellDelta] = []
    for key in sorted(expected_cells):
        sheet, coordinate = _split(key)
        formula = found.get(key) or str(structure[sheet][coordinate].value or "")
        expected = excel_scalar(expectations[key])
        cached = _cached_decimal(values[sheet][coordinate].value)
        if cached is None:
            shown = values[sheet][coordinate].value
            reason = "no cached value: LibreOffice did not recalculate this cell"
            if shown is not None:
                reason = f"cached value is not a number: {shown!r}"
            if not any(item.key == key for item in problems):
                problems.append(FormulaProblem(sheet, coordinate, reason, formula, None))
            deltas.append(CellDelta(sheet, coordinate, formula, expected, None, None, False))
            continue
        difference = abs(cached - expected)
        deltas.append(
            CellDelta(
                sheet,
                coordinate,
                formula,
                expected,
                cached,
                difference,
                difference <= tolerance,
            )
        )

    return RoundTripResult(
        workbook=recalculated,
        formula_cells=len(found),
        deltas=tuple(deltas),
        problems=tuple(problems),
        literals=tuple(literals),
        tolerance=tolerance,
    )

# Roundtrip preservation with tolerance
ROUNDTRIP_TOLERANCE = 0.01
