"""T5 — fidelity names each lost or changed property and passes an identical pair."""

from __future__ import annotations

import shutil
from pathlib import Path

from openpyxl import Workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.chart.data_source import AxDataSource, MultiLevelStrRef, NumRef
from openpyxl.workbook.defined_name import DefinedName

from cddw.report_composer.fidelity import compare_workbooks


def _book(
    path: Path,
    *,
    number_format: str = "0.0%",
    chart: bool = False,
    name: str = "Rate",
    category_kind: str | None = None,
) -> Path:
    book = Workbook()
    sheet = book.active
    sheet.title = "Market"
    sheet["A1"] = 100
    sheet["A2"] = 121
    sheet["B1"] = "=A2/A1"
    sheet["B1"].number_format = number_format
    book.defined_names[name] = DefinedName(name, attr_text="Market!$B$1")
    if chart:
        bar = BarChart()
        bar.add_data(Reference(sheet, min_col=2, min_row=2), titles_from_data=False)
        if category_kind == "numRef":
            bar.series[0].cat = AxDataSource(numRef=NumRef(f="'Market'!$A$1:$A$2"))
        elif category_kind == "multiLvlStrRef":
            bar.series[0].cat = AxDataSource(
                multiLvlStrRef=MultiLevelStrRef(f="'Market'!$A$1:$A$2")
            )
        sheet.add_chart(bar, "D2")
    book.save(path)
    return path


def test_an_identical_pair_passes(tmp_path: Path) -> None:
    original = _book(tmp_path / "original.xlsx", chart=True)
    copy = tmp_path / "copy.xlsx"
    shutil.copyfile(original, copy)

    result = compare_workbooks(original, copy)

    assert result.passed
    assert not result.differences
    assert result.charts == 1


def test_a_changed_number_format_is_named(tmp_path: Path) -> None:
    original = _book(tmp_path / "original.xlsx")
    changed = _book(tmp_path / "changed.xlsx", number_format="0.00%")

    result = compare_workbooks(original, changed)

    assert not result.passed
    assert any(
        item.property_name == "number format" and item.where == "Market!B1"
        for item in result.differences
    )


def test_a_dropped_chart_is_named(tmp_path: Path) -> None:
    original = _book(tmp_path / "original.xlsx", chart=True)
    changed = _book(tmp_path / "changed.xlsx")

    result = compare_workbooks(original, changed)

    assert not result.passed
    assert any(item.property_name == "chart count" for item in result.differences)


def test_a_renamed_defined_name_is_named(tmp_path: Path) -> None:
    original = _book(tmp_path / "original.xlsx", name="Rate")
    changed = _book(tmp_path / "changed.xlsx", name="Cost")

    result = compare_workbooks(original, changed)

    assert not result.passed
    assert any(item.property_name == "defined name" for item in result.differences)


def test_a_visibility_change_is_named(tmp_path: Path) -> None:
    original = _book(tmp_path / "original.xlsx")
    hidden = Workbook()
    sheet = hidden.active
    sheet.title = "Market"
    sheet["A1"] = 100
    sheet["A2"] = 121
    sheet["B1"] = "=A2/A1"
    sheet["B1"].number_format = "0.0%"
    hidden.defined_names["Rate"] = DefinedName("Rate", attr_text="Market!$B$1")
    hidden.create_sheet("Notes")
    hidden.active = hidden["Notes"]
    sheet.sheet_state = "hidden"
    changed = tmp_path / "hidden.xlsx"
    hidden.save(changed)

    result = compare_workbooks(original, changed)

    assert not result.passed
    assert any(item.property_name == "sheet visibility" for item in result.differences)


def test_a_category_reference_kind_change_is_named(tmp_path: Path) -> None:
    original = _book(tmp_path / "original.xlsx", chart=True, category_kind="numRef")
    changed = _book(
        tmp_path / "changed.xlsx",
        chart=True,
        category_kind="multiLvlStrRef",
    )

    result = compare_workbooks(original, changed)

    assert [item.property_name for item in result.differences] == [
        "chart category reference kind (same range)"
    ]
    assert result.differences[0].original == "numRef"
    assert result.differences[0].recalculated == "multiLvlStrRef"
