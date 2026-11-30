"""P4-01 — the template inspector, offline and synthetic.

Every workbook here is generated in ``tmp_path``; no buyer file is read and no
cell value may appear in the model or the report.
"""

from __future__ import annotations

import hashlib
import os
from dataclasses import asdict
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from openpyxl import Workbook, load_workbook
from openpyxl.chart import BarChart, LineChart, Reference
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.workbook.defined_name import DefinedName

from cddw.report_composer.template import (
    MAX_TEMPLATE_BYTES,
    StyleSummary,
    TemplateError,
    inspect_workbook,
    render_markdown,
)

MARKER = "LEAK-MARKER-91c7"


def _template(path: Path) -> Path:
    workbook = Workbook()
    cover = workbook.active
    cover.title = "Cover"
    cover["A1"] = "Template"
    cover["A1"].font = Font(bold=True, size=14)
    cover["A1"].alignment = Alignment(horizontal="center")
    cover["A1"].fill = PatternFill(fill_type="solid", fgColor="FFD9E2F3")
    cover["A2"] = 0.5
    cover["A2"].number_format = "0.0%"
    cover["B2"] = 3
    cover["B2"].number_format = "0.00"
    cover["C2"] = MARKER
    cover.merge_cells("D1:F1")
    cover.column_dimensions["A"].width = 18

    workbook.defined_names["Rate"] = DefinedName("Rate", attr_text="'Cover'!$B$2")

    data = workbook.create_sheet("Data")
    data["A1"] = "Period"
    data["B1"] = "Revenue"
    data["A2"], data["B2"] = "2025", 10
    data["A3"], data["B3"] = "2026", 12
    data["D1"] = "=B2*2"
    data.column_dimensions["A"].width = 24

    line = LineChart()
    line.title = "Revenue trend"
    line.add_data(Reference(data, min_col=2, min_row=1, max_row=3), titles_from_data=True)
    line.set_categories(Reference(data, min_col=1, min_row=2, max_row=3))
    data.add_chart(line, "F2")

    bar = BarChart()
    bar.title = "Revenue bars"
    bar.add_data(Reference(data, min_col=2, min_row=1, max_row=3), titles_from_data=True)
    bar.set_categories(Reference(data, min_col=1, min_row=2, max_row=3))
    data.add_chart(bar, "F20")

    workbook.save(path)
    workbook.close()
    return path


def _zero_sheet_workbook(path: Path) -> Path:
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" '
        'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        "</Types>"
    )
    relationships = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="xl/workbook.xml"/></Relationships>'
    )
    workbook = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        "<sheets/></workbook>"
    )
    with ZipFile(path, "w", ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", content_types)
        archive.writestr("_rels/.rels", relationships)
        archive.writestr("xl/workbook.xml", workbook)
    return path


def test_the_inspector_reports_every_structural_field(tmp_path: Path) -> None:
    inspection = inspect_workbook(_template(tmp_path / "buyer.xlsx"))

    assert inspection.basename == "buyer.xlsx"
    assert inspection.sheet_count == 2
    assert [sheet.title for sheet in inspection.sheets] == ["Cover", "Data"]

    cover, data = inspection.sheets
    assert (cover.title, cover.state, cover.dimensions) == ("Cover", "visible", "A1:F2")
    assert cover.merged_ranges == ("D1:F1",)
    assert dict(cover.column_widths) == {"A": 18.0}
    assert set(cover.number_formats) >= {"General", "0.00", "0.0%"}
    bold = [style for style in cover.styles if style.bold]
    assert bold == [StyleSummary(True, 14.0, None, "solid:rgb:FFD9E2F3", "center", 1)]

    assert (data.state, data.dimensions) == ("visible", "A1:D3")
    assert data.merged_ranges == ()
    assert dict(data.column_widths) == {"A": 24.0}

    assert inspection.defined_names == (inspection.defined_names[0],)
    defined = inspection.defined_names[0]
    assert (defined.name, defined.scope, defined.refers_to) == (
        "Rate",
        "workbook",
        "'Cover'!$B$2",
    )

    assert [(item.sheet, item.cell, item.formula) for item in inspection.formulas] == [
        ("Data", "D1", "=B2*2")
    ]

    assert [(chart.sheet, chart.kind) for chart in inspection.charts] == [
        ("Data", "LineChart"),
        ("Data", "BarChart"),
    ]
    for chart in inspection.charts:
        assert chart.has_title is True
        assert chart.series_count == 1
        assert chart.value_refs == ("'Data'!$B$2:$B$3",)
        assert chart.category_refs == ("'Data'!$A$2:$A$3",)


def test_sheet_local_names_are_read_with_their_sheet_scope(tmp_path: Path) -> None:
    path = _template(tmp_path / "scoped.xlsx")
    workbook = load_workbook(path)
    cover = workbook["Cover"]
    cover.defined_names["LocalRate"] = DefinedName("LocalRate", attr_text="'Cover'!$B$2")
    workbook.save(path)
    workbook.close()

    inspection = inspect_workbook(path)

    assert [(item.name, item.scope, item.refers_to) for item in inspection.defined_names] == [
        ("LocalRate", "Cover", "'Cover'!$B$2"),
        ("Rate", "workbook", "'Cover'!$B$2"),
    ]


def test_no_cell_value_reaches_the_model_or_the_report(tmp_path: Path) -> None:
    inspection = inspect_workbook(_template(tmp_path / "buyer.xlsx"))

    assert MARKER not in repr(inspection)
    assert MARKER not in str(asdict(inspection))
    assert MARKER not in render_markdown(inspection)
    assert "Template" not in render_markdown(inspection)
    for sheet in inspection.sheets:
        assert MARKER not in repr(sheet)
        assert MARKER not in "".join(sheet.number_formats)


def test_a_missing_path_is_refused(tmp_path: Path) -> None:
    with pytest.raises(TemplateError, match="does not exist"):
        inspect_workbook(tmp_path / "absent.xlsx")


def test_a_non_xlsx_suffix_is_refused_before_reading(tmp_path: Path) -> None:
    path = tmp_path / "legacy.xls"
    path.write_bytes(b"not even a zip")

    with pytest.raises(TemplateError, match=r"unsupported template extension \.xls"):
        inspect_workbook(path)


def test_a_workbook_with_no_sheets_is_refused(tmp_path: Path) -> None:
    with pytest.raises(TemplateError, match="has no sheets"):
        inspect_workbook(_zero_sheet_workbook(tmp_path / "empty.xlsx"))


def test_a_corrupt_package_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "broken.xlsx"
    path.write_bytes(b"PK-not-a-real-archive")

    with pytest.raises(TemplateError, match="not a readable XLSX package"):
        inspect_workbook(path)


def test_an_oversized_file_is_refused_before_reading(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = _template(tmp_path / "big.xlsx")
    real_stat = Path.stat

    def fake_stat(item: Path, *, follow_symlinks: bool = True) -> os.stat_result:
        result = real_stat(item, follow_symlinks=follow_symlinks)
        if item != path:
            return result
        return os.stat_result(
            (
                result.st_mode,
                result.st_ino,
                result.st_dev,
                result.st_nlink,
                result.st_uid,
                result.st_gid,
                MAX_TEMPLATE_BYTES + 1,
                result.st_atime,
                result.st_mtime,
                result.st_ctime,
            )
        )

    monkeypatch.setattr(Path, "stat", fake_stat)

    with pytest.raises(TemplateError, match="larger than"):
        inspect_workbook(path)


def test_an_empty_workbook_reports_zeros_not_errors(tmp_path: Path) -> None:
    path = tmp_path / "empty-ok.xlsx"
    workbook = Workbook()
    workbook.save(path)
    workbook.close()

    inspection = inspect_workbook(path)

    assert inspection.sheet_count == 1
    assert inspection.defined_names == ()
    assert inspection.formulas == ()
    assert inspection.charts == ()
    sheet = inspection.sheets[0]
    assert sheet.merged_ranges == ()
    assert sheet.column_widths == ()
    assert sheet.number_formats == ()
    assert sheet.styles == ()
    assert "—" in render_markdown(inspection)


def test_the_sha256_matches_the_file(tmp_path: Path) -> None:
    path = _template(tmp_path / "buyer.xlsx")

    inspection = inspect_workbook(path)

    assert inspection.sha256 == hashlib.sha256(path.read_bytes()).hexdigest()


def test_render_markdown_states_the_counts(tmp_path: Path) -> None:
    inspection = inspect_workbook(_template(tmp_path / "buyer.xlsx"))

    rendered = render_markdown(inspection)

    assert "sheets: 2; defined names: 1; formulas: 1; merged ranges: 1; charts: 2" in rendered
    assert "| Data | LineChart | yes | 1 | 'Data'!$B$2:$B$3 | 'Data'!$A$2:$A$3 |" in rendered
