"""P4-14 — the PDF render names every refusal and reports what the PDF really holds."""

from __future__ import annotations

import hashlib
import os
import subprocess
from collections.abc import Sequence
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import pytest

from cddw.report_composer import recalc
from cddw.report_composer.render_pdf import (
    DeclaredFonts,
    RenderCode,
    RenderError,
    count_pages,
    declared_fonts,
    declared_fonts_by_slide,
    embedded_fonts,
    missing_fonts,
    render_deck,
)

P = "http://schemas.openxmlformats.org/presentationml/2006/main"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
CT = "http://schemas.openxmlformats.org/package/2006/content-types"
REL = "http://schemas.openxmlformats.org/package/2006/relationships"
NS = f'xmlns:p="{P}" xmlns:a="{A}" xmlns:r="{R}"'

CONTENT_TYPES = (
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
    '<Override PartName="/ppt/slides/slide1.xml" '
    'ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>'
    '<Override PartName="/ppt/theme/theme1.xml" '
    'ContentType="application/vnd.openxmlformats-officedocument.theme+xml"/>'
    "</Types>"
)

PRESENTATION = (
    f"<p:presentation {NS}>"
    '<p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId1"/></p:sldMasterIdLst>'
    '<p:sldIdLst><p:sldId id="256" r:id="rId2"/></p:sldIdLst>'
    '<p:sldSz cx="12192000" cy="6858000" type="screen16x9"/>'
    '<p:notesSz cx="6858000" cy="9144000"/>'
    "</p:presentation>"
)

PRESENTATION_RELS = (
    f'<Relationships xmlns="{REL}">'
    '<Relationship Id="rId1" '
    'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster" '
    'Target="slideMasters/slideMaster1.xml"/>'
    '<Relationship Id="rId2" '
    'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" '
    'Target="slides/slide1.xml"/>'
    '<Relationship Id="rId3" '
    'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme" '
    'Target="theme/theme1.xml"/>'
    "</Relationships>"
)

SLIDE = (
    f"<p:sld {NS}><p:cSld><p:spTree>"
    '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
    "<p:grpSpPr/>"
    "</p:spTree></p:cSld></p:sld>"
)

SLIDE_RELS = (
    f'<Relationships xmlns="{REL}">'
    '<Relationship Id="rId1" '
    'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout" '
    'Target="../slideLayouts/slideLayout1.xml"/>'
    "</Relationships>"
)

MASTER = (
    f'<p:sldMaster {NS}><p:cSld name="Office Theme"><p:spTree>'
    '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
    "<p:grpSpPr/>"
    "</p:spTree></p:cSld></p:sldMaster>"
)

MASTER_RELS = (
    f'<Relationships xmlns="{REL}">'
    '<Relationship Id="rId1" '
    'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout" '
    'Target="../slideLayouts/slideLayout1.xml"/>'
    '<Relationship Id="rId2" '
    'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme" '
    'Target="../theme/theme1.xml"/>'
    "</Relationships>"
)

LAYOUT = (
    f'<p:sldLayout {NS}><p:cSld name="Blank"><p:spTree>'
    '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
    "<p:grpSpPr/>"
    "</p:spTree></p:cSld></p:sldLayout>"
)

LAYOUT_RELS = (
    f'<Relationships xmlns="{REL}">'
    '<Relationship Id="rId1" '
    'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster" '
    'Target="../slideMasters/slideMaster1.xml"/>'
    "</Relationships>"
)

PACKAGE_RELS = (
    f'<Relationships xmlns="{REL}">'
    '<Relationship Id="rId1" '
    'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
    'Target="ppt/presentation.xml"/>'
    "</Relationships>"
)

THEME = (
    f'<a:theme xmlns:a="{A}"><a:themeElements>'
    '<a:clrScheme name="Office">'
    '<a:dk1><a:sysClr val="windowText" lastClr="000000"/></a:dk1>'
    '<a:lt1><a:sysClr val="window" lastClr="FFFFFF"/></a:lt1>'
    '<a:dk2><a:srgbClr val="44546A"/></a:dk2><a:lt2><a:srgbClr val="E7E6E6"/></a:lt2>'
    '<a:accent1><a:srgbClr val="4472C4"/></a:accent1>'
    '<a:accent2><a:srgbClr val="ED7D31"/></a:accent2>'
    '<a:accent3><a:srgbClr val="A5A5A5"/></a:accent3>'
    '<a:accent4><a:srgbClr val="FFC000"/></a:accent4>'
    '<a:accent5><a:srgbClr val="5B9BD5"/></a:accent5>'
    '<a:accent6><a:srgbClr val="70AD47"/></a:accent6>'
    '<a:hlink><a:srgbClr val="0563C1"/></a:hlink>'
    '<a:folHlink><a:srgbClr val="954F72"/></a:folHlink>'
    "</a:clrScheme>"
    '<a:fontScheme name="Office">'
    '<a:majorFont><a:latin typeface="Calibri Light"/><a:ea typeface=""/>'
    '<a:cs typeface=""/></a:majorFont>'
    '<a:minorFont><a:latin typeface="Calibri"/><a:ea typeface=""/>'
    '<a:cs typeface=""/></a:minorFont>'
    "</a:fontScheme>"
    '<a:fmtScheme name="Office">'
    '<a:fillStyleLst><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:fillStyleLst>'
    '<a:lineStyleLst><a:ln w="6350"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill>'
    "</a:ln></a:lineStyleLst>"
    "<a:effectStyleLst><a:effectStyle><a:effectLst/></a:effectStyle></a:effectStyleLst>"
    '<a:bgFillStyleLst><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:bgFillStyleLst>'
    "</a:fmtScheme>"
    "</a:themeElements></a:theme>"
)


def _deck(path: Path) -> Path:
    with ZipFile(path, "w", ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", CONTENT_TYPES)
        archive.writestr("_rels/.rels", PACKAGE_RELS)
        archive.writestr("ppt/presentation.xml", PRESENTATION)
        archive.writestr("ppt/_rels/presentation.xml.rels", PRESENTATION_RELS)
        archive.writestr("ppt/slideMasters/slideMaster1.xml", MASTER)
        archive.writestr("ppt/slideMasters/_rels/slideMaster1.xml.rels", MASTER_RELS)
        archive.writestr("ppt/slideLayouts/slideLayout1.xml", LAYOUT)
        archive.writestr("ppt/slideLayouts/_rels/slideLayout1.xml.rels", LAYOUT_RELS)
        archive.writestr("ppt/slides/slide1.xml", SLIDE)
        archive.writestr("ppt/slides/_rels/slide1.xml.rels", SLIDE_RELS)
        archive.writestr("ppt/theme/theme1.xml", THEME)
    return path


def _font_deck(path: Path, *faces: str | None) -> Path:
    """A deck with one blank slide per entry; a face names a run typeface."""
    slides = len(faces)
    slide_ids = "".join(
        f'<p:sldId id="{256 + index}" r:id="rId{index + 2}"/>' for index in range(slides)
    )
    presentation = (
        f"<p:presentation {NS}>"
        '<p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId1"/></p:sldMasterIdLst>'
        f"<p:sldIdLst>{slide_ids}</p:sldIdLst>"
        '<p:sldSz cx="12192000" cy="6858000" type="screen16x9"/>'
        '<p:notesSz cx="6858000" cy="9144000"/>'
        "</p:presentation>"
    )
    slide_rels = "".join(
        f'<Relationship Id="rId{index + 2}" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" '
        f'Target="slides/slide{index + 1}.xml"/>'
        for index in range(slides)
    )
    presentation_rels = (
        f'<Relationships xmlns="{REL}">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster" '
        'Target="slideMasters/slideMaster1.xml"/>'
        f"{slide_rels}"
        f'<Relationship Id="rId{slides + 2}" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme" '
        'Target="theme/theme1.xml"/>'
        "</Relationships>"
    )
    overrides = "".join(
        f'<Override PartName="/ppt/slides/slide{index + 1}.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>'
        for index in range(slides)
    )
    content_types = CONTENT_TYPES.replace(
        '<Override PartName="/ppt/slides/slide1.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>',
        overrides,
    )
    with ZipFile(path, "w", ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", content_types)
        archive.writestr("_rels/.rels", PACKAGE_RELS)
        archive.writestr("ppt/presentation.xml", presentation)
        archive.writestr("ppt/_rels/presentation.xml.rels", presentation_rels)
        archive.writestr("ppt/slideMasters/slideMaster1.xml", MASTER)
        archive.writestr("ppt/slideMasters/_rels/slideMaster1.xml.rels", MASTER_RELS)
        archive.writestr("ppt/slideLayouts/slideLayout1.xml", LAYOUT)
        archive.writestr("ppt/slideLayouts/_rels/slideLayout1.xml.rels", LAYOUT_RELS)
        for index, face in enumerate(faces):
            run = (
                ""
                if face is None
                else '<p:sp><p:nvSpPr><p:cNvPr id="2" name=""/><p:cNvSpPr/><p:nvPr/>'
                "</p:nvSpPr><p:spPr/><p:txBody><a:bodyPr/><a:lstStyle/><a:p><a:r>"
                f'<a:rPr lang="en-US"><a:latin typeface="{face}"/></a:rPr>'
                "<a:t>x</a:t></a:r></a:p></p:txBody></p:sp>"
            )
            slide = (
                f"<p:sld {NS}><p:cSld><p:spTree>"
                '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
                f"<p:grpSpPr/>{run}"
                "</p:spTree></p:cSld></p:sld>"
            )
            archive.writestr(f"ppt/slides/slide{index + 1}.xml", slide)
            archive.writestr(f"ppt/slides/_rels/slide{index + 1}.xml.rels", SLIDE_RELS)
        archive.writestr("ppt/theme/theme1.xml", THEME)
    return path


def _pdf(pages: int, *, extra: bytes = b"", tree_only: bool = False) -> bytes:
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", None]
    if tree_only:
        kids = " ".join(f"{index} 0 R" for index in range(pages))
        objects[1] = f"<< /Type /Pages /Count {pages} /Kids [{kids}] >>".encode()
        objects += [b"<< /Parent 2 0 R >>" for _ in range(pages)]
    else:
        kids = " ".join(f"{index + 3} 0 R" for index in range(pages))
        objects[1] = f"<< /Type /Pages /Count {pages} /Kids [{kids}] >>".encode()
        objects += [
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 720 405] >>" for _ in range(pages)
        ]
    body = b"".join(
        f"{index + 1} 0 obj\n".encode() + item + b"\nendobj\n" for index, item in enumerate(objects)
    )
    return b"%PDF-1.4\n" + body + extra + b"trailer\n<< /Root 1 0 R >>\n%%EOF\n"


def _fonts_pdf(*names: str) -> bytes:
    objects = b"".join(
        f"{index + 30} 0 obj\n<< /Type /Font /BaseFont /{name} >>\nendobj\n".encode()
        for index, name in enumerate(names)
    )
    return _pdf(1, extra=objects)


class Runner:
    """A stand-in engine: writes, fails, times out, or writes nothing."""

    def __init__(
        self,
        *,
        code: int = 0,
        writes: bytes | None = None,
        timeout: bool = False,
    ) -> None:
        self.code = code
        self.writes = writes
        self.timeout = timeout
        self.calls: list[tuple[str, ...]] = []

    def __call__(self, argv: Sequence[str], limit: float):
        self.calls.append(tuple(argv))
        if self.timeout:
            raise subprocess.TimeoutExpired(list(argv), limit)
        if self.writes is not None:
            out_dir = Path(argv[argv.index("--outdir") + 1])
            source = Path(argv[-1])
            (out_dir / f"{source.stem}.pdf").write_bytes(self.writes)
        return subprocess.CompletedProcess(
            list(argv), self.code, "", "" if self.code == 0 else "boom"
        )


@pytest.fixture()
def deck(tmp_path: Path) -> Path:
    return _deck(tmp_path / "deck.pptx")


def test_a_pdf_with_one_page_object_counts_one() -> None:
    assert count_pages(_pdf(1)) == 1


def test_every_page_object_is_counted() -> None:
    assert count_pages(_pdf(3)) == 3


def test_the_page_tree_count_is_used_when_page_objects_are_absent() -> None:
    assert count_pages(_pdf(4, tree_only=True)) == 4


def test_a_non_pdf_is_not_counted() -> None:
    assert count_pages(b"not a pdf at all") is None
    assert count_pages(b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\n%%EOF\n") is None


def test_a_subset_prefix_is_stripped() -> None:
    assert embedded_fonts(_fonts_pdf("ABCDEF+Calibri", "Calibri-Bold")) == (
        "Calibri",
        "Calibri-Bold",
    )


def test_font_names_keep_first_seen_order_and_collapse() -> None:
    pdf = _fonts_pdf("ABCDEF+Calibri", "Calibri-Bold", "GHIJKL+Calibri", "Arial#2CBold")

    assert embedded_fonts(pdf) == ("Calibri", "Calibri-Bold", "Arial,Bold")


def test_declared_fonts_counts_each_face_once_per_slide(tmp_path: Path) -> None:
    deck = _font_deck(tmp_path / "two.pptx", "Aptos", "Aptos")

    declared = declared_fonts(deck)

    assert declared.faces == (("Aptos", 2),)
    assert declared.slides_with_typeface == 2


def test_a_deck_naming_no_run_typeface_declares_nothing(tmp_path: Path) -> None:
    deck = _font_deck(tmp_path / "blank.pptx", None, None)

    declared = declared_fonts(deck)

    assert declared.faces == ()
    assert declared.slides_with_typeface == 0


def test_a_declared_face_that_is_not_embedded_is_missing() -> None:
    declared = DeclaredFonts(faces=(("Aptos", 2),), slides_with_typeface=2)

    assert missing_fonts(declared, ("Calibri",)) == ("Aptos",)


def test_missing_fonts_compares_case_insensitively() -> None:
    declared = DeclaredFonts(faces=(("aptos", 2),), slides_with_typeface=2)

    assert missing_fonts(declared, ("Aptos",)) == ()


def test_missing_fonts_is_empty_when_every_declared_face_is_present() -> None:
    declared = DeclaredFonts(
        faces=(("Calibri", 3), ("Arial", 1)),
        slides_with_typeface=4,
    )

    assert missing_fonts(declared, ("Calibri", "Arial", "Cinzel-Black")) == ()


def test_no_binary_names_every_route(
    monkeypatch: pytest.MonkeyPatch, deck: Path, tmp_path: Path
) -> None:
    monkeypatch.delenv("LIBREOFFICE_PATH", raising=False)
    monkeypatch.setenv("PROGRAMFILES", str(tmp_path / "empty"))
    monkeypatch.setattr(recalc.shutil, "which", lambda _: None)

    with pytest.raises(RenderError) as caught:
        render_deck(deck, tmp_path / "out")

    assert caught.value.code is RenderCode.NO_BINARY
    assert "LIBREOFFICE_PATH" in caught.value.detail


def test_a_non_zero_exit_is_a_named_failure(deck: Path, tmp_path: Path) -> None:
    with pytest.raises(RenderError) as caught:
        render_deck(deck, tmp_path / "out", binary=tmp_path / "soffice", runner=Runner(code=1))

    assert caught.value.code is RenderCode.NON_ZERO_EXIT
    assert "exit 1" in caught.value.detail
    assert "boom" in caught.value.detail


def test_a_timeout_is_a_named_failure(deck: Path, tmp_path: Path) -> None:
    runner = Runner(timeout=True)

    with pytest.raises(RenderError) as caught:
        render_deck(deck, tmp_path / "out", binary=tmp_path / "soffice", runner=runner, timeout=1)

    assert caught.value.code is RenderCode.TIMEOUT
    assert runner.calls[-1][0] == str(tmp_path / "soffice")
    assert "--convert-to" in runner.calls[-1]


def test_a_missing_output_is_a_named_failure(deck: Path, tmp_path: Path) -> None:
    with pytest.raises(RenderError) as caught:
        render_deck(deck, tmp_path / "out", binary=tmp_path / "soffice", runner=Runner())

    assert caught.value.code is RenderCode.NO_OUTPUT


def test_an_old_file_is_not_accepted_as_the_run(deck: Path, tmp_path: Path) -> None:
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    stale = out_dir / "deck.pdf"
    stale.write_bytes(_pdf(1))
    old = 1_600_000_000
    os.utime(stale, (old, old))

    with pytest.raises(RenderError) as caught:
        render_deck(deck, out_dir, binary=tmp_path / "soffice", runner=Runner())

    assert caught.value.code is RenderCode.STALE_OUTPUT


def test_a_page_count_that_disagrees_with_the_deck_is_refused(deck: Path, tmp_path: Path) -> None:
    with pytest.raises(RenderError) as caught:
        render_deck(
            deck,
            tmp_path / "out",
            binary=tmp_path / "soffice",
            runner=Runner(writes=_pdf(2)),
        )

    assert caught.value.code is RenderCode.PAGE_COUNT_MISMATCH
    assert "2 page(s)" in caught.value.detail
    assert "1 slide(s)" in caught.value.detail


def test_an_unreadable_pdf_is_refused(deck: Path, tmp_path: Path) -> None:
    with pytest.raises(RenderError) as caught:
        render_deck(
            deck,
            tmp_path / "out",
            binary=tmp_path / "soffice",
            runner=Runner(writes=b"%PDF-1.4\nnothing countable\n"),
        )

    assert caught.value.code is RenderCode.UNREADABLE_PDF


def test_a_successful_render_reports_counts_hashes_and_fonts(deck: Path, tmp_path: Path) -> None:
    pdf = _fonts_pdf("ABCDEF+Calibri")
    runner = Runner(writes=pdf)
    before = deck.read_bytes()

    receipt = render_deck(deck, tmp_path / "out", binary=tmp_path / "soffice", runner=runner)

    assert receipt.pptx_name == "deck.pptx"
    assert receipt.pptx_sha256 == hashlib.sha256(before).hexdigest()
    assert receipt.pdf_name == "deck.pdf"
    assert receipt.pdf_sha256 == hashlib.sha256(pdf).hexdigest()
    assert receipt.pdf_bytes == len(pdf)
    assert receipt.pdf_pages == 1
    assert receipt.slide_count == 1
    assert receipt.fonts == ("Calibri",)
    assert deck.read_bytes() == before


def test_the_command_is_headless_isolated_and_targets_pdf(deck: Path, tmp_path: Path) -> None:
    runner = Runner(writes=_pdf(1))

    render_deck(deck, tmp_path / "out", binary=tmp_path / "soffice", runner=runner)

    command = runner.calls[-1]
    assert command[0] == str(tmp_path / "soffice")
    assert "--headless" in command
    assert "--norestore" in command
    profile = next(item for item in command if item.startswith("-env:UserInstallation="))
    assert profile.startswith("-env:UserInstallation=file:///")
    assert command[command.index("--convert-to") + 1] == "pdf"
    assert command[command.index("--outdir") + 1] == str(tmp_path / "out")
    assert command[-1] == str(deck)


def test_declared_fonts_by_slide_keeps_package_order_and_empty_slides(tmp_path: Path) -> None:
    deck = _font_deck(tmp_path / "order.pptx", "Aptos", None, "Calibri", "Aptos")

    assert declared_fonts_by_slide(deck) == (("Aptos",), (), ("Calibri",), ("Aptos",))


def test_a_declared_face_absent_from_the_pdf_is_refused(tmp_path: Path) -> None:
    deck = _font_deck(tmp_path / "aptos.pptx", "Aptos")

    with pytest.raises(RenderError) as caught:
        render_deck(
            deck,
            tmp_path / "out",
            binary=tmp_path / "soffice",
            runner=Runner(writes=_fonts_pdf("ABCDEF+Calibri")),
        )

    assert caught.value.code is RenderCode.FONT_SUBSTITUTION
    assert "'Aptos' on 1 slide(s)" in caught.value.detail
    assert "permitted_missing" in caught.value.detail


def test_a_permitted_substitution_is_recorded_not_refused(tmp_path: Path) -> None:
    deck = _font_deck(tmp_path / "aptos.pptx", "Aptos")

    receipt = render_deck(
        deck,
        tmp_path / "out",
        binary=tmp_path / "soffice",
        runner=Runner(writes=_fonts_pdf("ABCDEF+Calibri")),
        permitted_missing=("aptos",),
    )

    assert receipt.substituted == ("Aptos",)
    assert receipt.fonts == ("Calibri",)
    assert (tmp_path / "out" / "aptos.pdf").is_file()


def test_a_declared_face_that_is_embedded_is_not_substitution(tmp_path: Path) -> None:
    deck = _font_deck(tmp_path / "calibri.pptx", "Calibri")

    receipt = render_deck(
        deck,
        tmp_path / "out",
        binary=tmp_path / "soffice",
        runner=Runner(writes=_fonts_pdf("ABCDEF+Calibri")),
        permitted_missing=("Aptos",),
    )

    assert receipt.substituted == ()
    assert receipt.fonts == ("Calibri",)


def test_the_real_binary_renders_a_one_slide_deck(deck: Path, tmp_path: Path) -> None:
    try:
        binary = recalc.find_binary()
    except recalc.RecalcError:
        pytest.skip("LibreOffice is not installed")

    receipt = render_deck(deck, tmp_path / "out", binary=binary)

    assert receipt.slide_count == 1
    assert receipt.pdf_pages == receipt.slide_count
    assert receipt.pdf_bytes > 0
    output = tmp_path / "out" / receipt.pdf_name
    assert output.read_bytes().startswith(b"%PDF-")
    assert hashlib.sha256(output.read_bytes()).hexdigest() == receipt.pdf_sha256
