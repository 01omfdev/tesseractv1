"""T5 — a cached value is only accepted when Python and the engine agree."""

from __future__ import annotations

import re
import zipfile
from decimal import Decimal
from pathlib import Path

from openpyxl import Workbook

from cddw.analysis.calc import Quantity
from cddw.report_composer.roundtrip import (
    FLOAT_NOISE_CEILING,
    tolerance_for,
    verify_roundtrip,
)
from cddw.source_ledger.enums import Unit

TOLERANCE = Decimal("1e-9")
EXPECTATIONS = {"Market!B1": Quantity(value=Decimal(5), unit=Unit.COUNT)}
FORMULAS = {"Market!B1": "=A1+A2"}


def _cache(path: Path, values: dict[str, float]) -> None:
    """Write cached results into formula cells, as a spreadsheet engine would."""
    temporary = path.with_suffix(".tmp")
    with (
        zipfile.ZipFile(path) as source,
        zipfile.ZipFile(temporary, "w", zipfile.ZIP_DEFLATED) as target,
    ):
        for item in source.infolist():
            data = source.read(item.filename)
            if item.filename == "xl/worksheets/sheet1.xml":
                xml = data.decode("utf-8")
                for coordinate, value in values.items():
                    pattern = re.compile(
                        rf'(<c r="{coordinate}"[^>]*>)(<f>[^<]*</f>)(?:<v\s*/>)?(</c>)'
                    )
                    xml, count = pattern.subn(rf"\1\2<v>{value}</v>\3", xml)
                    assert count == 1, f"{coordinate} is not a formula cell"
                data = xml.encode("utf-8")
            target.writestr(item, data)
    temporary.replace(path)


def _book(
    path: Path,
    *,
    formula: str | int = "=A1+A2",
    cached: float | None = 5.0,
    extra: str | None = None,
) -> Path:
    book = Workbook()
    sheet = book.active
    sheet.title = "Market"
    sheet["A1"] = 2
    sheet["A2"] = 3
    sheet["B1"] = formula
    if extra is not None:
        sheet["C1"] = extra
    book.save(path)
    if cached is not None:
        _cache(path, {"B1": cached})
    return path


def _verify(path: Path):
    return verify_roundtrip(
        path,
        path,
        expectations=EXPECTATIONS,
        expected_formulas=FORMULAS,
        tolerance=TOLERANCE,
    )


def test_an_agreeing_workbook_passes(tmp_path: Path) -> None:
    result = _verify(_book(tmp_path / "ok.xlsx"))

    assert result.passed
    assert result.formula_cells == 1
    assert result.largest_delta == 0
    assert not result.literals
    assert not result.problems


def test_an_error_literal_is_caught(tmp_path: Path) -> None:
    result = _verify(_book(tmp_path / "broken.xlsx", extra="#REF!"))

    assert not result.passed
    assert [(item.sheet, item.coordinate, item.literal) for item in result.literals] == [
        ("Market", "C1", "#REF!")
    ]


def test_a_disagreeing_cached_value_is_caught(tmp_path: Path) -> None:
    result = _verify(_book(tmp_path / "wrong.xlsx", cached=7.0))

    assert not result.passed
    assert result.deltas[0].delta == Decimal(2)
    assert not result.deltas[0].passed


def test_a_missing_cached_value_is_not_recalculated(tmp_path: Path) -> None:
    result = _verify(_book(tmp_path / "uncached.xlsx", cached=None))

    assert not result.passed
    assert result.deltas[0].cached is None
    assert "did not recalculate" in result.problems[0].reason


def test_a_formula_replaced_by_a_number_is_caught(tmp_path: Path) -> None:
    result = _verify(_book(tmp_path / "pasted.xlsx", formula=5, cached=None))

    assert not result.passed
    assert "a number replaced it" in result.problems[0].reason


def test_an_unexpected_formula_cannot_be_verified(tmp_path: Path) -> None:
    result = _verify(_book(tmp_path / "extra.xlsx", extra="=A1"))

    assert not result.passed
    assert any("cannot be verified" in item.reason for item in result.problems)


def test_a_changed_formula_is_caught(tmp_path: Path) -> None:
    result = _verify(_book(tmp_path / "changed.xlsx", formula="=A1-A2"))

    assert not result.passed
    assert result.problems[0].reason == "formula changed"


def test_the_tolerance_sits_just_above_the_measured_noise() -> None:
    assert tolerance_for(Decimal("4.85e-16")) == Decimal("1e-15")
    assert tolerance_for(Decimal(0)) == Decimal("1e-15")


def test_a_large_delta_cannot_raise_the_tolerance() -> None:
    assert tolerance_for(Decimal("0.01")) == FLOAT_NOISE_CEILING
