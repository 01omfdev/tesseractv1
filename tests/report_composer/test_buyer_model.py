from __future__ import annotations

import hashlib
import shutil
from decimal import Decimal
from pathlib import Path

import pytest
from openpyxl import Workbook, load_workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.workbook.defined_name import DefinedName

from cddw.report_composer.buyer_model import BuyerModelError, CellWrite, write_cells


def _model(path: Path) -> Path:
    book = Workbook()
    inputs = book.active
    inputs.title = "Inputs"
    inputs["A1"] = "Month"
    inputs["B1"] = "Revenue"
    inputs["B2"] = 0.05
    inputs["B2"].number_format = "0.0%"
    inputs["A3"] = "Mar"
    inputs["B3"] = 30
    book.defined_names["Rate"] = DefinedName("Rate", attr_text="'Inputs'!$B$2")
    inputs.defined_names["LocalLabel"] = DefinedName("LocalLabel", attr_text="'Inputs'!$A$2")
    chart = BarChart()
    chart.add_data(Reference(inputs, min_col=2, min_row=1, max_row=3), titles_from_data=True)
    chart.set_categories(Reference(inputs, min_col=1, min_row=2, max_row=3))
    inputs.add_chart(chart, "D2")

    merged = book.create_sheet("Merged")
    merged["A1"] = "header"
    merged.merge_cells("A1:B1")

    locked = book.create_sheet("Locked")
    locked["A1"] = "x"
    locked.protection.sheet = True

    calc = book.create_sheet("Calc")
    calc["A1"] = "=1+1"

    book.save(path)
    book.close()
    return path


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_a_label_and_a_number_are_written_and_read_back(tmp_path: Path) -> None:
    template = _model(tmp_path / "model.xlsx")
    before = _digest(template)
    output = tmp_path / "out.xlsx"

    receipt = write_cells(
        template,
        output,
        [CellWrite("Rate", Decimal("0.07")), CellWrite("LocalLabel", "forecast")],
    )

    assert receipt.template_basename == "model.xlsx"
    assert receipt.template_sha256 == before
    assert receipt.output_basename == "out.xlsx"
    assert receipt.output_sha256 == _digest(output)
    assert receipt.targets == ("Inputs!B2", "Inputs!A2")
    assert receipt.fidelity_differences == ()
    assert _digest(template) == before

    book = load_workbook(output)
    try:
        rate = book["Inputs"]["B2"]
        assert Decimal(str(rate.value)) == Decimal("0.07")
        assert rate.number_format == "0.0%"
        assert book["Inputs"]["A2"].value == "forecast"
        assert "Rate" in book.defined_names
        assert "LocalLabel" in book["Inputs"].defined_names
        assert len(book["Inputs"]._charts) == 1
    finally:
        book.close()


def test_a_merged_non_top_left_cell_is_refused(tmp_path: Path) -> None:
    template = _model(tmp_path / "model.xlsx")
    output = tmp_path / "out.xlsx"
    with pytest.raises(BuyerModelError, match="merged range"):
        write_cells(template, output, [CellWrite("Merged!B1", "x")])
    assert not output.exists()


def test_a_formula_cell_is_never_overwritten(tmp_path: Path) -> None:
    template = _model(tmp_path / "model.xlsx")
    with pytest.raises(BuyerModelError, match="holds a formula"):
        write_cells(template, tmp_path / "out.xlsx", [CellWrite("Calc!A1", Decimal("2"))])


def test_a_protected_sheet_is_refused(tmp_path: Path) -> None:
    template = _model(tmp_path / "model.xlsx")
    with pytest.raises(BuyerModelError, match="protected"):
        write_cells(template, tmp_path / "out.xlsx", [CellWrite("Locked!A2", "x")])


@pytest.mark.parametrize("value", [1.5, 1, True])
def test_a_value_that_is_not_decimal_or_str_is_refused(tmp_path: Path, value: object) -> None:
    template = _model(tmp_path / "model.xlsx")
    with pytest.raises(BuyerModelError, match="only Decimal and str are written"):
        write_cells(template, tmp_path / "out.xlsx", [CellWrite("Inputs!A2", value)])  # type: ignore[arg-type]


def test_a_string_that_looks_like_a_formula_is_refused(tmp_path: Path) -> None:
    template = _model(tmp_path / "model.xlsx")
    with pytest.raises(BuyerModelError, match="formulas are never written"):
        write_cells(template, tmp_path / "out.xlsx", [CellWrite("Inputs!A2", "=SUM(A1:A2)")])


def test_a_decimal_with_more_than_fifteen_digits_is_refused(tmp_path: Path) -> None:
    template = _model(tmp_path / "model.xlsx")
    with pytest.raises(BuyerModelError, match="more than 15 significant digits"):
        write_cells(
            template,
            tmp_path / "out.xlsx",
            [CellWrite("Inputs!A2", Decimal("1234567890123456"))],
        )


def test_a_decimal_that_cannot_round_trip_through_the_double_is_refused(tmp_path: Path) -> None:
    template = _model(tmp_path / "model.xlsx")
    with pytest.raises(BuyerModelError, match="cannot round-trip"):
        write_cells(template, tmp_path / "out.xlsx", [CellWrite("Inputs!A2", Decimal("1E+400"))])


@pytest.mark.parametrize("value", [Decimal("NaN"), Decimal("Infinity")])
def test_a_non_finite_decimal_is_refused(tmp_path: Path, value: Decimal) -> None:
    template = _model(tmp_path / "model.xlsx")
    with pytest.raises(BuyerModelError, match="finite Decimal"):
        write_cells(template, tmp_path / "out.xlsx", [CellWrite("Inputs!A2", value)])


def test_an_existing_output_is_not_overwritten(tmp_path: Path) -> None:
    template = _model(tmp_path / "model.xlsx")
    output = tmp_path / "out.xlsx"
    output.write_bytes(b"keep")
    with pytest.raises(BuyerModelError, match="already exists"):
        write_cells(template, output, [CellWrite("Inputs!A2", "x")])
    assert output.read_bytes() == b"keep"


def test_the_template_itself_cannot_be_the_output(tmp_path: Path) -> None:
    template = _model(tmp_path / "model.xlsx")
    with pytest.raises(BuyerModelError, match="same path"):
        write_cells(template, template, [CellWrite("Inputs!A2", "x")])


def test_an_unknown_defined_name_is_refused(tmp_path: Path) -> None:
    template = _model(tmp_path / "model.xlsx")
    with pytest.raises(BuyerModelError, match="no defined name 'Nope'"):
        write_cells(template, tmp_path / "out.xlsx", [CellWrite("Nope", "x")])


def test_an_unknown_sheet_is_refused(tmp_path: Path) -> None:
    template = _model(tmp_path / "model.xlsx")
    with pytest.raises(BuyerModelError, match="no sheet 'Nope'"):
        write_cells(template, tmp_path / "out.xlsx", [CellWrite("Nope!A1", "x")])


@pytest.mark.parametrize("target", ["Inputs!A", "Inputs!A1:B2", "Inputs!A0"])
def test_a_bad_coordinate_is_refused(tmp_path: Path, target: str) -> None:
    template = _model(tmp_path / "model.xlsx")
    with pytest.raises(BuyerModelError, match="single cell coordinate"):
        write_cells(template, tmp_path / "out.xlsx", [CellWrite(target, "x")])


def test_only_xlsx_and_xlsm_are_written(tmp_path: Path) -> None:
    template = _model(tmp_path / "model.xlsx")
    with pytest.raises(BuyerModelError, match="unsupported output extension"):
        write_cells(template, tmp_path / "out.xls", [CellWrite("Inputs!A2", "x")])
    renamed = tmp_path / "model.xls"
    shutil.copyfile(template, renamed)
    with pytest.raises(BuyerModelError, match="unsupported template extension"):
        write_cells(renamed, tmp_path / "out.xlsx", [CellWrite("Inputs!A2", "x")])


def test_a_missing_template_is_refused(tmp_path: Path) -> None:
    with pytest.raises(BuyerModelError, match="does not exist"):
        write_cells(tmp_path / "missing.xlsx", tmp_path / "out.xlsx", [CellWrite("A1", "x")])


def test_two_writes_to_one_cell_are_refused(tmp_path: Path) -> None:
    template = _model(tmp_path / "model.xlsx")
    with pytest.raises(BuyerModelError, match="two writes target Inputs!A2"):
        write_cells(
            template,
            tmp_path / "out.xlsx",
            [CellWrite("Inputs!A2", "one"), CellWrite("LocalLabel", "two")],
        )


def test_a_batch_with_one_bad_target_leaves_no_output(tmp_path: Path) -> None:
    template = _model(tmp_path / "model.xlsx")
    output = tmp_path / "out.xlsx"
    with pytest.raises(BuyerModelError):
        write_cells(
            template,
            output,
            [CellWrite("Inputs!A2", "fine"), CellWrite("Nope!A1", "bad")],
        )
    assert not output.exists()


def test_an_empty_batch_is_refused(tmp_path: Path) -> None:
    template = _model(tmp_path / "model.xlsx")
    with pytest.raises(BuyerModelError, match="no cells to write"):
        write_cells(template, tmp_path / "out.xlsx", [])
