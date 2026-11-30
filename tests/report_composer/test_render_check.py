"""P4-13 — overflow, blank-slide and font-substitution checks on a render."""

from __future__ import annotations

import hashlib
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import pytest

from cddw.report_composer.render_check import (
    Box,
    CheckCode,
    Glyph,
    OverflowKind,
    PageText,
    RenderCheckError,
    SlideGeometry,
    TextShape,
    UnmappedReason,
    check_page,
    check_render,
    read_geometry,
    read_pages,
    slide_parts,
)

P = "http://schemas.openxmlformats.org/presentationml/2006/main"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
CT = "http://schemas.openxmlformats.org/package/2006/content-types"
REL = "http://schemas.openxmlformats.org/package/2006/relationships"
NS = f'xmlns:p="{P}" xmlns:a="{A}" xmlns:r="{R}"'
SLIDE_LAYOUT = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout"
SLIDE_MASTER = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster"

THEME = (
    f'<a:theme xmlns:a="{A}"><a:themeElements>'
    '<a:clrScheme name="Office">'
    '<a:dk1><a:srgbClr val="000000"/></a:dk1><a:lt1><a:srgbClr val="FFFFFF"/></a:lt1>'
    "</a:clrScheme>"
    '<a:fontScheme name="Office"><a:majorFont><a:latin typeface="Calibri"/></a:majorFont>'
    '<a:minorFont><a:latin typeface="Calibri"/></a:minorFont></a:fontScheme>'
    '<a:fmtScheme name="Office">'
    '<a:fillStyleLst><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:fillStyleLst>'
    '<a:lineStyleLst><a:ln><a:solidFill><a:schemeClr val="phClr"/></a:solidFill>'
    "</a:ln></a:lineStyleLst>"
    "<a:effectStyleLst><a:effectStyle><a:effectLst/></a:effectStyle></a:effectStyleLst>"
    '<a:bgFillStyleLst><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:bgFillStyleLst>'
    "</a:fmtScheme>"
    "</a:themeElements></a:theme>"
)

MASTER = (
    f'<p:sldMaster {NS}><p:cSld name="Office Theme"><p:spTree>'
    '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
    "<p:grpSpPr/></p:spTree></p:cSld></p:sldMaster>"
)
LAYOUT = (
    f'<p:sldLayout {NS}><p:cSld name="Blank"><p:spTree>'
    '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
    "<p:grpSpPr/></p:spTree></p:cSld></p:sldLayout>"
)
PACKAGE_RELS = (
    f'<Relationships xmlns="{REL}">'
    '<Relationship Id="rId1" '
    'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
    'Target="ppt/presentation.xml"/></Relationships>'
)


def _sp(name: str, box: tuple[int, int, int, int], *paragraphs: str, face: str = "") -> str:
    x, y, cx, cy = (value * 12700 for value in box)
    runs = "".join(
        "<a:p><a:r>"
        + (f'<a:rPr lang="en-US"><a:latin typeface="{face}"/></a:rPr>' if face else "<a:rPr/>")
        + f"<a:t>{text}</a:t></a:r></a:p>"
        for text in paragraphs
    )
    return (
        f'<p:sp><p:nvSpPr><p:cNvPr id="2" name="{name}"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr>'
        f'<p:spPr><a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm></p:spPr>'
        f"<p:txBody><a:bodyPr/><a:lstStyle/>{runs}</p:txBody></p:sp>"
    )


def _sp_no_geometry(name: str, text: str) -> str:
    return (
        f'<p:sp><p:nvSpPr><p:cNvPr id="2" name="{name}"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr>'
        f"<p:spPr/><p:txBody><a:bodyPr/><a:lstStyle/><a:p><a:r><a:rPr/><a:t>{text}</a:t>"
        "</a:r></a:p></p:txBody></p:sp>"
    )


def _table(name: str, box: tuple[int, int, int, int], *cells: str) -> str:
    x, y, cx, cy = (value * 12700 for value in box)
    rows = "".join(
        "<a:tr><a:tc><a:txBody><a:bodyPr/><a:lstStyle/><a:p><a:r><a:rPr/>"
        f"<a:t>{cell}</a:t></a:r></a:p></a:txBody></a:tc></a:tr>"
        for cell in cells
    )
    return (
        '<p:graphicFrame><p:nvGraphicFramePr><p:cNvPr id="3" name="'
        f'{name}"/><p:cNvGraphicFramePr/><p:nvPr/></p:nvGraphicFramePr>'
        f'<p:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{cx}" cy="{cy}"/></p:xfrm>'
        '<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/table">'
        f"<a:tbl><a:tblGrid/>{rows}</a:tbl></a:graphicData></a:graphic>"
        "</p:graphicFrame>"
    )


def _deck(path: Path, slides: list[str], order: list[int] | None = None) -> Path:
    order = order if order is not None else list(range(len(slides)))
    entries = "".join(f'<p:sldId id="{256 + index}" r:id="rId{index + 2}"/>' for index in order)
    presentation = (
        f"<p:presentation {NS}>"
        '<p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId1"/></p:sldMasterIdLst>'
        f"<p:sldIdLst>{entries}</p:sldIdLst>"
        '<p:sldSz cx="12192000" cy="6858000" type="screen16x9"/>'
        '<p:notesSz cx="6858000" cy="9144000"/></p:presentation>'
    )
    slide_rels = "".join(
        f'<Relationship Id="rId{index + 2}" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" '
        f'Target="slides/slide{index + 1}.xml"/>'
        for index in range(len(slides))
    )
    presentation_rels = (
        f'<Relationships xmlns="{REL}">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster" '
        'Target="slideMasters/slideMaster1.xml"/>'
        f"{slide_rels}"
        f'<Relationship Id="rId{len(slides) + 2}" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme" '
        'Target="theme/theme1.xml"/></Relationships>'
    )
    slide_overrides = "".join(
        f'<Override PartName="/ppt/slides/slide{index + 1}.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>'
        for index in range(len(slides))
    )
    content_types = (
        f'<Types xmlns="{CT}">'
        '<Default Extension="rels" '
        'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/ppt/presentation.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"/>'
        '<Override PartName="/ppt/slideMasters/slideMaster1.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideMaster+xml"/>'
        '<Override PartName="/ppt/slideLayouts/slideLayout1.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideLayout+xml"/>'
        '<Override PartName="/ppt/theme/theme1.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.theme+xml"/>'
        f"{slide_overrides}</Types>"
    )
    with ZipFile(path, "w", ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", content_types)
        archive.writestr("_rels/.rels", PACKAGE_RELS)
        archive.writestr("ppt/presentation.xml", presentation)
        archive.writestr("ppt/_rels/presentation.xml.rels", presentation_rels)
        archive.writestr("ppt/slideMasters/slideMaster1.xml", MASTER)
        archive.writestr(
            "ppt/slideMasters/_rels/slideMaster1.xml.rels",
            f'<Relationships xmlns="{REL}"><Relationship Id="rId1" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme" '
            'Target="../theme/theme1.xml"/></Relationships>',
        )
        archive.writestr("ppt/slideLayouts/slideLayout1.xml", LAYOUT)
        archive.writestr(
            "ppt/slideLayouts/_rels/slideLayout1.xml.rels",
            f'<Relationships xmlns="{REL}"><Relationship Id="rId1" '
            f'Type="{SLIDE_MASTER}" '
            'Target="../slideMasters/slideMaster1.xml"/></Relationships>',
        )
        for index, body in enumerate(slides, 1):
            archive.writestr(
                f"ppt/slides/slide{index}.xml",
                f"<p:sld {NS}><p:cSld><p:spTree>"
                '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
                f"<p:grpSpPr/>{body}</p:spTree></p:cSld></p:sld>",
            )
            archive.writestr(
                f"ppt/slides/_rels/slide{index}.xml.rels",
                f'<Relationships xmlns="{REL}"><Relationship Id="rId1" '
                f'Type="{SLIDE_LAYOUT}" '
                'Target="../slideLayouts/slideLayout1.xml"/></Relationships>',
            )
        archive.writestr("ppt/theme/theme1.xml", THEME)
    return path


def _pdf(pages: int) -> bytes:
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", None]
    kids = " ".join(f"{index + 3} 0 R" for index in range(pages))
    objects[1] = f"<< /Type /Pages /Count {pages} /Kids [{kids}] >>".encode()
    objects += [b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 960 540] >>" for _ in range(pages)]
    body = b"".join(
        f"{index + 1} 0 obj\n".encode() + item + b"\nendobj\n" for index, item in enumerate(objects)
    )
    return b"%PDF-1.4\n" + body + b"trailer\n<< /Root 1 0 R >>\n%%EOF\n"


def _text_pdf(*lines: tuple[str, float, float], font: str = "Helvetica") -> bytes:
    """A one-page 960x540 PDF with each text line at (x, baseline)."""
    stream = "".join(
        f"BT /F1 12 Tf {x:g} {baseline:g} Td ({text}) Tj ET\n" for text, x, baseline in lines
    ).encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Count 1 /Kids [3 0 R] >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 960 540] "
        b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        f"<< /Type /Font /Subtype /Type1 /BaseFont /{font} >>".encode(),
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
    ]
    body = b"".join(
        f"{index + 1} 0 obj\n".encode() + item + b"\nendobj\n" for index, item in enumerate(objects)
    )
    return b"%PDF-1.4\n" + body + b"trailer\n<< /Root 1 0 R >>\n%%EOF\n"


def _glyphs(
    text: str,
    x: float,
    top: float,
    *,
    font: str = "Calibri",
    width: float = 6.0,
    height: float = 10.0,
) -> tuple[Glyph, ...]:
    glyphs = []
    for character in text:
        glyphs.append(Glyph(character, Box(x, top, x + width, top + height), font))
        x += width
    return tuple(glyphs)


def _page(
    *lines: tuple[str, float, float], graphics: bool = False, font: str = "Calibri"
) -> PageText:
    glyphs = tuple(glyph for text, x, top in lines for glyph in _glyphs(text, x, top, font=font))
    return PageText(1, 960.0, 540.0, glyphs, graphics)


def _geometry(*paragraphs: str, box: Box | None = None, face: str = "") -> SlideGeometry:
    return SlideGeometry(
        slide=1,
        part="ppt/slides/slide1.xml",
        declared_fonts=(face,) if face else (),
        shapes=(TextShape("shape", "Body", box or Box(0, 0, 600, 100), paragraphs),),
        unresolved=(),
    )


def test_slide_parts_follow_the_presentation_order(tmp_path: Path) -> None:
    deck = _deck(
        tmp_path / "ordered.pptx",
        [_sp("A", (0, 0, 100, 50), "first"), _sp("B", (0, 0, 100, 50), "second")],
        order=[1, 0],
    )

    assert slide_parts(deck) == ("ppt/slides/slide2.xml", "ppt/slides/slide1.xml")
    geometry = read_geometry(deck)
    assert geometry[0].shapes[0].paragraphs == ("second",)
    assert geometry[1].shapes[0].paragraphs == ("first",)


def test_geometry_reads_shapes_tables_faces_and_unresolved(tmp_path: Path) -> None:
    deck = _deck(
        tmp_path / "geometry.pptx",
        [
            _sp("Title", (10, 20, 300, 40), "Heading", face="Aptos")
            + _table("Table 1", (10, 100, 300, 200), "Alpha", "Beta")
            + _sp_no_geometry("Floating", "no box")
        ],
    )

    (slide,) = read_geometry(deck)

    assert slide.declared_fonts == ("Aptos",)
    assert [shape.kind for shape in slide.shapes] == ["shape", "table"]
    assert slide.shapes[0].box == Box(10, 20, 310, 60)
    assert slide.shapes[1].paragraphs == ("Alpha", "Beta")
    assert slide.unresolved == ("Floating",)


def test_a_missing_slide_target_is_named(tmp_path: Path) -> None:
    good = _deck(tmp_path / "good.pptx", [_sp("A", (0, 0, 100, 50), "x")])
    with ZipFile(good) as archive:
        entries = {name: archive.read(name) for name in archive.namelist()}
    rels = "ppt/_rels/presentation.xml.rels"
    entries[rels] = entries[rels].replace(b"slides/slide1.xml", b"slides/slide9.xml")
    deck = tmp_path / "missing.pptx"
    with ZipFile(deck, "w", ZIP_DEFLATED) as archive:
        for name, data in entries.items():
            archive.writestr(name, data)

    with pytest.raises(RenderCheckError) as caught:
        slide_parts(deck)

    assert caught.value.code is CheckCode.UNREADABLE_DECK
    assert "slide9.xml" in caught.value.detail


def test_text_inside_its_shape_is_not_overflow() -> None:
    check = check_page(_geometry("Revenue 100"), _page(("Revenue 100", 10, 10)))

    assert check.mapped == 1
    assert check.overflow == ()
    assert check.unmapped == ()


def test_text_past_the_shape_edge_is_overflow() -> None:
    check = check_page(
        _geometry("Revenue and margin", box=Box(0, 0, 60, 30)),
        _page(("Revenue and margin", 10, 10)),
    )

    assert len(check.overflow) == 1
    assert check.overflow[0].kind is OverflowKind.SHAPE
    assert check.overflow[0].edges == ("right",)


def test_overflow_within_the_tolerance_is_not_a_defect() -> None:
    # The shape ends at 60; a paragraph 1.5 pt past it stays inside the 2 pt band.
    check = check_page(
        _geometry("abcde", box=Box(0, 0, 38.5, 30)),
        _page(("abcde", 10, 10)),
    )

    assert check.overflow == ()


def test_a_mid_word_match_is_not_a_match() -> None:
    check = check_page(_geometry("US"), _page(("USAID", 10, 10)))

    assert check.mapped == 0
    assert check.unmapped[0].reason is UnmappedReason.NOT_FOUND


def test_a_wrapped_paragraph_matches_across_a_line_break() -> None:
    page = _page(("Profitab", 10, 10), ("ility", 10, 30))

    check = check_page(_geometry("Profitability", box=Box(0, 0, 300, 60)), page)

    assert check.mapped == 1
    assert check.unmapped == ()
    assert check.overflow == ()


def test_a_repeated_paragraph_is_reported_ambiguous_not_guessed() -> None:
    check = check_page(_geometry("High"), _page(("High High", 10, 10)))

    assert check.mapped == 0
    assert check.unmapped[0].reason is UnmappedReason.AMBIGUOUS


def test_a_ligature_matches_its_expanded_letters() -> None:
    page = PageText(
        1,
        960.0,
        540.0,
        (Glyph("\ufb01", Box(10, 10, 16, 20), "Calibri"),),
        False,
    )

    check = check_page(_geometry("fi", box=Box(0, 0, 100, 50)), page)

    assert check.mapped == 1


def test_a_glyph_off_the_page_is_a_page_overflow() -> None:
    check = check_page(SlideGeometry(1, "p", (), (), ()), _page(("x", 10, 535)))

    assert len(check.overflow) == 1
    assert check.overflow[0].kind is OverflowKind.PAGE
    assert check.overflow[0].edges == ("bottom",)


def test_blank_means_no_text_and_no_graphics() -> None:
    assert check_page(SlideGeometry(1, "p", (), (), ()), _page()).blank is True
    assert (
        check_page(
            SlideGeometry(1, "p", (), (), ()),
            PageText(1, 960.0, 540.0, (), True),
        ).blank
        is False
    )


def test_declared_faces_absent_from_the_page_are_substitution() -> None:
    page = _page(("x", 10, 10), font="AAAAAA+Calibri")

    check = check_page(_geometry("x", face="Aptos"), page, ("Calibri",))

    assert check.used_fonts == ("Calibri",)
    assert check.substituted == ("Aptos",)
    assert check.outside_theme == ()


def test_a_face_outside_the_theme_is_named() -> None:
    page = _page(("x", 10, 10), font="AAAAAA+ArialMT")

    check = check_page(_geometry("x"), page, ("Calibri",))

    assert check.substituted == ()
    assert check.outside_theme == ("ArialMT",)


def test_check_render_maps_a_hand_built_pdf(tmp_path: Path) -> None:
    deck = _deck(tmp_path / "one.pptx", [_sp("Body", (60, 50, 100, 40), "Hello world")])
    pdf = tmp_path / "one.pdf"
    pdf.write_bytes(_text_pdf(("Hello world", 72, 468)))

    check = check_render(deck, pdf)

    assert check.pptx_sha256 == hashlib.sha256(deck.read_bytes()).hexdigest()
    assert check.pdf_pages == check.slide_count == 1
    assert check.theme_fonts == ("Calibri",)
    assert check.pages[0].mapped == 1
    assert check.pages[0].overflow == ()
    assert check.ok


def test_check_render_reports_a_real_overflow(tmp_path: Path) -> None:
    deck = _deck(tmp_path / "narrow.pptx", [_sp("Body", (60, 50, 30, 15), "Hello world")])
    pdf = tmp_path / "narrow.pdf"
    pdf.write_bytes(_text_pdf(("Hello world", 72, 468)))

    check = check_render(deck, pdf)

    assert not check.ok
    assert set(check.overflow[0].edges) == {"right", "bottom"}


def test_check_render_refuses_a_page_count_mismatch(tmp_path: Path) -> None:
    deck = _deck(tmp_path / "one.pptx", [_sp("Body", (60, 50, 100, 40), "Hello world")])
    pdf = tmp_path / "two.pdf"
    pdf.write_bytes(_pdf(2))

    with pytest.raises(RenderCheckError) as caught:
        check_render(deck, pdf)

    assert caught.value.code is CheckCode.PAGE_COUNT_MISMATCH


def test_an_unreadable_pdf_is_named(tmp_path: Path) -> None:
    pdf = tmp_path / "bad.pdf"
    pdf.write_bytes(b"not a pdf")

    with pytest.raises(RenderCheckError) as caught:
        read_pages(pdf)

    assert caught.value.code is CheckCode.UNREADABLE_PDF
