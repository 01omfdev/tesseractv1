"""P4-09 — the presentation inspector, offline on a hand-built package.

The deck is written here with ``zipfile``; no buyer file is read and no run of
slide text may appear in the model or the report.
"""

from __future__ import annotations

import hashlib
import os
from dataclasses import asdict
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import pytest

from cddw.report_composer.presentation import (
    MAX_PRESENTATION_BYTES,
    DeckInspection,
    FontScheme,
    LayoutInfo,
    MasterInfo,
    PresentationError,
    SlideInfo,
    inspect_presentation,
    render_markdown,
)

MARKER = "LEAK-MARKER-c4a1"

P = "http://schemas.openxmlformats.org/presentationml/2006/main"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"

CONTENT_TYPES = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" '
    'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="xml" ContentType="application/xml"/>'
    '<Override PartName="/ppt/presentation.xml" '
    'ContentType="application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"'
    "/></Types>"
)
PACKAGE_RELS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" '
    'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
    'Target="ppt/presentation.xml"/></Relationships>'
)
PRESENTATION = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    f'<p:presentation xmlns:p="{P}">'
    '<p:sldSz cx="12192000" cy="6858000"/>'
    "</p:presentation>"
)
THEME = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    f'<a:theme xmlns:a="{A}" name="Office Theme"><a:themeElements>'
    '<a:fontScheme name="Office">'
    '<a:majorFont><a:latin typeface="MajorFont"/></a:majorFont>'
    '<a:minorFont><a:latin typeface="MinorFont"/></a:minorFont>'
    "</a:fontScheme></a:themeElements></a:theme>"
)
MASTER = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    f'<p:sldMaster xmlns:p="{P}" xmlns:a="{A}"><p:cSld name="Office Theme">'
    '<p:spTree><p:sp><p:nvSpPr><p:nvPr><p:ph type="title"/></p:nvPr></p:nvSpPr></p:sp>'
    "</p:spTree></p:cSld></p:sldMaster>"
)
LAYOUT_ONE = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    f'<p:sldLayout xmlns:p="{P}" xmlns:a="{A}"><p:cSld name="Title Slide"><p:spTree>'
    '<p:sp><p:nvSpPr><p:nvPr><p:ph type="ctrTitle"/></p:nvPr></p:nvSpPr></p:sp>'
    '<p:sp><p:nvSpPr><p:nvPr><p:ph type="subTitle"/></p:nvPr></p:nvSpPr></p:sp>'
    "</p:spTree></p:cSld></p:sldLayout>"
)
LAYOUT_TWO = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    f'<p:sldLayout xmlns:p="{P}" xmlns:a="{A}"><p:cSld><p:spTree>'
    '<p:sp><p:nvSpPr><p:nvPr><p:ph type="title"/></p:nvPr></p:nvSpPr></p:sp>'
    "<p:sp><p:nvSpPr><p:nvPr><p:ph/></p:nvPr></p:nvSpPr></p:sp>"
    "</p:spTree></p:cSld></p:sldLayout>"
)
SLIDE_ONE = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    f'<p:sld xmlns:p="{P}" xmlns:a="{A}"><p:cSld><p:spTree>'
    '<p:sp><p:nvSpPr><p:nvPr><p:ph type="title"/></p:nvPr></p:nvSpPr></p:sp>'
    '<p:sp><p:nvSpPr><p:nvPr><p:ph type="body"/></p:nvPr></p:nvSpPr></p:sp>'
    "</p:spTree></p:cSld></p:sld>"
)
SLIDE_TWO = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    f'<p:sld xmlns:p="{P}" xmlns:a="{A}"><p:cSld><p:spTree>'
    "<p:sp><p:nvSpPr><p:nvPr/></p:nvSpPr>"
    f"<a:txBody><a:bodyPr/><a:p><a:r><a:t>{MARKER}</a:t></a:r></a:p></a:txBody></p:sp>"
    "</p:spTree></p:cSld></p:sld>"
)


def _pptx(path: Path) -> Path:
    with ZipFile(path, "w", ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", CONTENT_TYPES)
        archive.writestr("_rels/.rels", PACKAGE_RELS)
        archive.writestr("ppt/presentation.xml", PRESENTATION)
        archive.writestr("ppt/theme/theme1.xml", THEME)
        archive.writestr("ppt/slideMasters/slideMaster1.xml", MASTER)
        archive.writestr("ppt/slideLayouts/slideLayout1.xml", LAYOUT_ONE)
        archive.writestr("ppt/slideLayouts/slideLayout2.xml", LAYOUT_TWO)
        archive.writestr("ppt/slides/slide1.xml", SLIDE_ONE)
        archive.writestr("ppt/slides/slide2.xml", SLIDE_TWO)
    return path


def test_the_inspector_reports_every_structural_field(tmp_path: Path) -> None:
    path = _pptx(tmp_path / "master.pptx")

    inspection = inspect_presentation(path)

    assert inspection.basename == "master.pptx"
    assert inspection.sha256 == hashlib.sha256(path.read_bytes()).hexdigest()
    assert inspection.slide_size_emu == (12192000, 6858000)
    assert inspection.slide_size_inches == (13.333, 7.5)
    assert inspection.slides == (
        SlideInfo(index=1, placeholder_types=("body", "title")),
        SlideInfo(index=2, placeholder_types=()),
    )
    assert inspection.layouts == (
        LayoutInfo(name="Title Slide", placeholder_types=("ctrTitle", "subTitle")),
        LayoutInfo(name="slideLayout2.xml", placeholder_types=("obj", "title")),
    )
    assert inspection.masters == (MasterInfo(name="Office Theme", placeholder_types=("title",)),)
    assert inspection.media_count == 0
    assert inspection.notes_count == 0
    assert inspection.fonts == FontScheme(major="MajorFont", minor="MinorFont")


def test_no_run_of_slide_text_reaches_the_model_or_the_report(tmp_path: Path) -> None:
    inspection = inspect_presentation(_pptx(tmp_path / "master.pptx"))

    assert isinstance(inspection, DeckInspection)
    assert MARKER not in repr(inspection)
    assert MARKER not in str(asdict(inspection))
    assert MARKER not in render_markdown(inspection)


def test_a_missing_path_is_refused(tmp_path: Path) -> None:
    with pytest.raises(PresentationError, match="does not exist"):
        inspect_presentation(tmp_path / "absent.pptx")


def test_a_non_pptx_suffix_is_refused_before_reading(tmp_path: Path) -> None:
    path = tmp_path / "legacy.ppt"
    path.write_bytes(b"not even a zip")

    with pytest.raises(PresentationError, match=r"unsupported presentation extension \.ppt"):
        inspect_presentation(path)


def test_a_corrupt_zip_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "broken.pptx"
    path.write_bytes(b"PK-not-a-real-archive")

    with pytest.raises(PresentationError, match="not a readable PPTX package"):
        inspect_presentation(path)


def test_a_package_without_the_presentation_part_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "partial.pptx"
    with ZipFile(path, "w", ZIP_DEFLATED) as archive:
        archive.writestr("ppt/theme/theme1.xml", THEME)

    with pytest.raises(PresentationError, match=r"has no ppt/presentation\.xml"):
        inspect_presentation(path)


def test_malformed_part_xml_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "malformed.pptx"
    with ZipFile(path, "w", ZIP_DEFLATED) as archive:
        archive.writestr("ppt/presentation.xml", f'<p:presentation xmlns:p="{P}">')

    with pytest.raises(PresentationError, match="not well-formed XML"):
        inspect_presentation(path)


def test_an_oversized_deck_is_refused_before_reading(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = _pptx(tmp_path / "big.pptx")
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
                MAX_PRESENTATION_BYTES + 1,
                result.st_atime,
                result.st_mtime,
                result.st_ctime,
            )
        )

    monkeypatch.setattr(Path, "stat", fake_stat)

    with pytest.raises(PresentationError, match="larger than"):
        inspect_presentation(path)


def test_render_markdown_states_the_counts(tmp_path: Path) -> None:
    inspection = inspect_presentation(_pptx(tmp_path / "master.pptx"))

    rendered = render_markdown(inspection)

    assert "| 16 |" not in rendered
    assert "| 2 | 2 | 1 | 0 | 0 |" in rendered
    assert "| 12192000 | 6858000 | 13.333 | 7.5 |" in rendered
    assert "| Title Slide | ctrTitle, subTitle |" in rendered
    assert "| 2 | — |" in rendered
