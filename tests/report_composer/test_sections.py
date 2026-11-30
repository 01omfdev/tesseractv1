"""P4-10 — the section builder appends to a copy and refuses by code."""

from __future__ import annotations

import hashlib
import os
import shutil
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZIP_DEFLATED, ZipFile

import pytest

from cddw.report_composer.deck_sections import (
    REWRITTEN_PARTS,
    DeckSection,
    DeckSectionError,
    append_sections,
)
from cddw.report_composer.presentation import MAX_PRESENTATION_BYTES, inspect_presentation

P = "http://schemas.openxmlformats.org/presentationml/2006/main"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
CT = "http://schemas.openxmlformats.org/package/2006/content-types"
REL = "http://schemas.openxmlformats.org/package/2006/relationships"
NS = f'xmlns:p="{P}" xmlns:a="{A}" xmlns:r="{R}"'

MASTER_TITLE = (10, 20, 300, 40)
MASTER_BODY = (10, 100, 300, 200)

SECTION = DeckSection(layout="Title Slide", title="Agenda", bullets=("One", "Two"))


def _ph(
    shape_id: int,
    kind: str,
    idx: str | None = None,
    geometry: tuple[int, int, int, int] | None = None,
) -> str:
    idx_attr = f' idx="{idx}"' if idx is not None else ""
    if geometry is None:
        properties = "<p:spPr/>"
    else:
        properties = (
            f'<p:spPr><a:xfrm><a:off x="{geometry[0]}" y="{geometry[1]}"/>'
            f'<a:ext cx="{geometry[2]}" cy="{geometry[3]}"/></a:xfrm></p:spPr>'
        )
    return (
        f'<p:sp><p:nvSpPr><p:cNvPr id="{shape_id}" name="Placeholder {shape_id}"/>'
        f'<p:cNvSpPr/><p:nvPr><p:ph type="{kind}"{idx_attr}/></p:nvPr></p:nvSpPr>'
        f"{properties}"
        "<p:txBody><a:bodyPr/><a:lstStyle/><a:p/></p:txBody></p:sp>"
    )


def _layout(name: str, shapes: str) -> str:
    return (
        f'<p:sldLayout {NS}><p:cSld name="{name}"><p:spTree>'
        '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
        f"<p:grpSpPr/>{shapes}"
        "</p:spTree></p:cSld></p:sldLayout>"
    )


def _layouts(extras: tuple[tuple[int, str, str], ...] = ()) -> list[tuple[int, str, str]]:
    return [
        (
            1,
            "Title Slide",
            _layout(
                "Title Slide",
                _ph(1, "ctrTitle", None, (5, 6, 310, 50))
                + _ph(2, "subTitle", "1", (5, 60, 310, 120)),
            ),
        ),
        (
            2,
            "Title and Content",
            _layout("Title and Content", _ph(1, "title") + _ph(2, "obj", "1")),
        ),
        (
            3,
            "Blank",
            _layout("Blank", _ph(1, "dt") + _ph(2, "ftr") + _ph(3, "sldNum")),
        ),
        (
            4,
            "Two Content",
            _layout(
                "Two Content",
                _ph(1, "title")
                + _ph(2, "obj", "1", (5, 60, 150, 120))
                + _ph(3, "obj", "2", (160, 60, 150, 120)),
            ),
        ),
        *extras,
    ]


def _master(geometry: bool = True) -> str:
    if geometry:
        title = _ph(1, "title", None, MASTER_TITLE)
        body = _ph(2, "body", "1", MASTER_BODY)
    else:
        title = _ph(1, "title")
        body = _ph(2, "body", "1")
    return (
        f'<p:sldMaster {NS}><p:cSld name="Office Theme"><p:spTree>'
        '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
        f"<p:grpSpPr/>{title}{body}"
        "</p:spTree></p:cSld></p:sldMaster>"
    )


CONTENT_TYPES = (
    f'<Types xmlns="{CT}">'
    '<Default Extension="rels" '
    'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="xml" ContentType="application/xml"/>'
    '<Override PartName="/ppt/presentation.xml" '
    'ContentType="application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"/>'
    '<Override PartName="/ppt/slideMasters/slideMaster1.xml" '
    'ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideMaster+xml"/>'
    "{overrides}"
    '<Override PartName="/docProps/app.xml" '
    'ContentType="application/vnd.openxmlformats-officedocument.extended-properties+xml"/>'
    "</Types>"
)

PRESENTATION = (
    f"<p:presentation {NS}>"
    '<p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId1"/></p:sldMasterIdLst>'
    '<p:sldIdLst><p:sldId id="256" r:id="rId2"/></p:sldIdLst>'
    '<p:sldSz cx="12192000" cy="6858000" type="screen4x3"/>'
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
    'Target="../slideLayouts/slideLayout2.xml"/>'
    "</Relationships>"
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

APP = (
    '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties">'
    "<Slides>1</Slides>"
    "</Properties>"
)


def _deck(
    path: Path,
    *,
    master_geometry: bool = True,
    extras: tuple[tuple[int, str, str], ...] = (),
    with_presentation: bool = True,
) -> Path:
    layouts = _layouts(extras)
    overrides = "".join(
        f'<Override PartName="/ppt/slideLayouts/slideLayout{index}.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideLayout+xml"/>'
        for index, _, _ in layouts
    ) + (
        '<Override PartName="/ppt/slides/slide1.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>'
    )
    with ZipFile(path, "w", ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", CONTENT_TYPES.format(overrides=overrides))
        archive.writestr("_rels/.rels", PACKAGE_RELS)
        archive.writestr("docProps/app.xml", APP)
        if with_presentation:
            archive.writestr("ppt/presentation.xml", PRESENTATION)
            archive.writestr("ppt/_rels/presentation.xml.rels", PRESENTATION_RELS)
        archive.writestr("ppt/slideMasters/slideMaster1.xml", _master(master_geometry))
        for index, _, xml in layouts:
            archive.writestr(f"ppt/slideLayouts/slideLayout{index}.xml", xml)
            archive.writestr(f"ppt/slideLayouts/_rels/slideLayout{index}.xml.rels", LAYOUT_RELS)
        archive.writestr("ppt/slides/slide1.xml", SLIDE)
        archive.writestr("ppt/slides/_rels/slide1.xml.rels", SLIDE_RELS)
    return path


def _part(path: Path, name: str) -> ElementTree.Element:
    with ZipFile(path) as archive:
        return ElementTree.fromstring(archive.read(name))


def _code(error: pytest.ExceptionInfo[DeckSectionError]) -> str:
    return str(error.value).split(":", 1)[0]


def _xfrm(path: Path, part: str, kind: str) -> tuple[int, int, int, int]:
    for shape in _part(path, part).iter(f"{{{P}}}sp"):
        holder = shape.find(f"{{{P}}}nvSpPr/{{{P}}}nvPr/{{{P}}}ph")
        if holder is not None and (holder.get("type") or "obj") == kind:
            xfrm = shape.find(f"{{{P}}}spPr/{{{A}}}xfrm")
            assert xfrm is not None
            offset = xfrm.find(f"{{{A}}}off")
            extent = xfrm.find(f"{{{A}}}ext")
            assert offset is not None and extent is not None
            return (
                int(offset.get("x", "")),
                int(offset.get("y", "")),
                int(extent.get("cx", "")),
                int(extent.get("cy", "")),
            )
    raise AssertionError(f"no {kind} placeholder in {part}")


def test_happy_path_appends_one_slide_and_the_inspector_sees_it(tmp_path: Path) -> None:
    deck = _deck(tmp_path / "buyer.pptx")
    receipt = append_sections(deck, tmp_path / "buyer-sections.pptx", [SECTION])
    assert (receipt.slides_before, receipt.slides_after) == (1, 2)
    (slide,) = receipt.appended
    assert slide.part == "ppt/slides/slide2.xml"
    assert slide.position == 2
    assert slide.layout == "Title Slide"
    assert slide.layout_part == "ppt/slideLayouts/slideLayout1.xml"
    assert slide.geometry_source == "layout"
    inspection = inspect_presentation(tmp_path / "buyer-sections.pptx")
    assert len(inspection.slides) == 2


def test_text_with_markup_and_padding_round_trips(tmp_path: Path) -> None:
    deck = _deck(tmp_path / "buyer.pptx")
    section = DeckSection(
        layout="Title Slide",
        title=" padded ",
        bullets=("R&D <plan>", "a & b"),
    )
    append_sections(deck, tmp_path / "out.pptx", [section])
    slide = _part(tmp_path / "out.pptx", "ppt/slides/slide2.xml")
    texts = [node.text for node in slide.iter(f"{{{A}}}t")]
    assert texts == [" padded ", "R&D <plan>", "a & b"]
    preserved = [node for node in slide.iter(f"{{{A}}}t") if node.text == " padded "]
    assert preserved[0].get("{http://www.w3.org/XML/1998/namespace}space") == "preserve"


def test_title_and_content_takes_geometry_from_the_master(tmp_path: Path) -> None:
    deck = _deck(tmp_path / "buyer.pptx")
    section = DeckSection("Title and Content", "Source discipline", ("One exact number.",))
    receipt = append_sections(deck, tmp_path / "out.pptx", [section])
    assert receipt.appended[0].geometry_source == "master"
    assert _xfrm(tmp_path / "out.pptx", "ppt/slides/slide2.xml", "title") == MASTER_TITLE
    assert _xfrm(tmp_path / "out.pptx", "ppt/slides/slide2.xml", "obj") == MASTER_BODY


def test_title_slide_takes_geometry_from_the_layout(tmp_path: Path) -> None:
    deck = _deck(tmp_path / "buyer.pptx")
    append_sections(deck, tmp_path / "out.pptx", [SECTION])
    assert _xfrm(tmp_path / "out.pptx", "ppt/slides/slide2.xml", "ctrTitle") == (5, 6, 310, 50)
    assert _xfrm(tmp_path / "out.pptx", "ppt/slides/slide2.xml", "subTitle") == (5, 60, 310, 120)


def test_source_sha256_and_bytes_are_unchanged(tmp_path: Path) -> None:
    deck = _deck(tmp_path / "buyer.pptx")
    before = hashlib.sha256(deck.read_bytes()).hexdigest()
    receipt = append_sections(deck, tmp_path / "out.pptx", [SECTION])
    assert hashlib.sha256(deck.read_bytes()).hexdigest() == before
    assert receipt.source_sha256 == before


def test_every_original_part_is_byte_identical_except_the_rewritten(tmp_path: Path) -> None:
    deck = _deck(tmp_path / "buyer.pptx")
    append_sections(deck, tmp_path / "out.pptx", [SECTION])
    with ZipFile(deck) as before, ZipFile(tmp_path / "out.pptx") as after:
        for name in before.namelist():
            if name in REWRITTEN_PARTS:
                continue
            assert after.read(name) == before.read(name), name
        assert after.read("docProps/app.xml") == before.read("docProps/app.xml")


def test_numbering_continues_in_ids_rels_and_parts(tmp_path: Path) -> None:
    deck = _deck(tmp_path / "buyer.pptx")
    append_sections(deck, tmp_path / "out.pptx", [SECTION])
    presentation = _part(tmp_path / "out.pptx", "ppt/presentation.xml")
    ids = [
        (element.get("id"), element.get(f"{{{R}}}id"))
        for element in presentation.iter(f"{{{P}}}sldId")
    ]
    assert ids == [("256", "rId2"), ("257", "rId257")]
    rels = _part(tmp_path / "out.pptx", "ppt/_rels/presentation.xml.rels")
    added = [element for element in rels if element.get("Id") == "rId257"]
    assert added[0].get("Target") == "slides/slide2.xml"
    with ZipFile(tmp_path / "out.pptx") as archive:
        assert "ppt/slides/slide2.xml" in archive.namelist()
        assert "ppt/slides/_rels/slide2.xml.rels" in archive.namelist()


def test_slide_size_is_copied_verbatim(tmp_path: Path) -> None:
    deck = _deck(tmp_path / "buyer.pptx")
    append_sections(deck, tmp_path / "out.pptx", [SECTION])
    with ZipFile(tmp_path / "out.pptx") as archive:
        text = archive.read("ppt/presentation.xml").decode()
    assert 'type="screen4x3"' in text
    assert 'cx="12192000" cy="6858000"' in text


def test_slide_override_count_grows(tmp_path: Path) -> None:
    deck = _deck(tmp_path / "buyer.pptx")
    append_sections(deck, tmp_path / "out.pptx", [SECTION])
    types = _part(tmp_path / "out.pptx", "[Content_Types].xml")
    overrides = [
        element
        for element in types
        if (element.get("PartName") or "").startswith("/ppt/slides/slide")
    ]
    assert len(overrides) == 2
    assert overrides[-1].get("PartName") == "/ppt/slides/slide2.xml"


def test_output_is_deterministic(tmp_path: Path) -> None:
    deck = _deck(tmp_path / "buyer.pptx")
    first = tmp_path / "first.pptx"
    second = tmp_path / "second.pptx"
    append_sections(deck, first, [SECTION])
    append_sections(deck, second, [SECTION])
    assert first.read_bytes() == second.read_bytes()


def test_unknown_layout_is_refused_by_code(tmp_path: Path) -> None:
    deck = _deck(tmp_path / "buyer.pptx")
    with pytest.raises(DeckSectionError, match=r"unknown_layout"):
        append_sections(deck, tmp_path / "out.pptx", [DeckSection("Agenda", "T", ("b",))])
    assert not (tmp_path / "out.pptx").exists()


def test_ambiguous_layout_is_refused_by_code(tmp_path: Path) -> None:
    duplicate = (
        5,
        "Title and Content",
        _layout("Title and Content", _ph(1, "title") + _ph(2, "obj", "1")),
    )
    deck = _deck(tmp_path / "buyer.pptx", extras=(duplicate,))
    with pytest.raises(DeckSectionError, match=r"ambiguous_layout"):
        append_sections(
            deck, tmp_path / "out.pptx", [DeckSection("Title and Content", "T", ("b",))]
        )
    assert not (tmp_path / "out.pptx").exists()


def test_blank_layout_has_no_title(tmp_path: Path) -> None:
    deck = _deck(tmp_path / "buyer.pptx")
    with pytest.raises(DeckSectionError) as error:
        append_sections(deck, tmp_path / "out.pptx", [DeckSection("Blank", "T", ("b",))])
    assert _code(error) == "layout_has_no_title"


def test_two_content_layout_has_two_bodies(tmp_path: Path) -> None:
    deck = _deck(tmp_path / "buyer.pptx")
    with pytest.raises(DeckSectionError) as error:
        append_sections(deck, tmp_path / "out.pptx", [DeckSection("Two Content", "T", ("b",))])
    assert _code(error) == "layout_has_two_bodies"


def test_title_only_layout_has_no_body(tmp_path: Path) -> None:
    title_only = (5, "Title Only", _layout("Title Only", _ph(1, "title")))
    deck = _deck(tmp_path / "buyer.pptx", extras=(title_only,))
    with pytest.raises(DeckSectionError) as error:
        append_sections(deck, tmp_path / "out.pptx", [DeckSection("Title Only", "T", ("b",))])
    assert _code(error) == "layout_has_no_body"


def test_two_titles_are_refused(tmp_path: Path) -> None:
    twins = (
        5,
        "Two Titles",
        _layout("Two Titles", _ph(1, "title") + _ph(2, "title") + _ph(3, "body", "1")),
    )
    deck = _deck(tmp_path / "buyer.pptx", extras=(twins,))
    with pytest.raises(DeckSectionError) as error:
        append_sections(deck, tmp_path / "out.pptx", [DeckSection("Two Titles", "T", ("b",))])
    assert _code(error) == "layout_has_two_titles"


def test_missing_master_geometry_is_refused(tmp_path: Path) -> None:
    deck = _deck(tmp_path / "buyer.pptx", master_geometry=False)
    with pytest.raises(DeckSectionError) as error:
        append_sections(
            deck, tmp_path / "out.pptx", [DeckSection("Title and Content", "T", ("b",))]
        )
    assert _code(error) == "placeholder_has_no_geometry"
    assert not (tmp_path / "out.pptx").exists()


def test_empty_title_is_refused(tmp_path: Path) -> None:
    deck = _deck(tmp_path / "buyer.pptx")
    with pytest.raises(DeckSectionError) as error:
        append_sections(deck, tmp_path / "out.pptx", [DeckSection("Title Slide", "  ", ("b",))])
    assert _code(error) == "empty_title"


def test_empty_bullets_are_refused(tmp_path: Path) -> None:
    deck = _deck(tmp_path / "buyer.pptx")
    with pytest.raises(DeckSectionError) as error:
        append_sections(deck, tmp_path / "out.pptx", [DeckSection("Title Slide", "T", ())])
    assert _code(error) == "empty_bullets"


def test_empty_bullet_is_refused(tmp_path: Path) -> None:
    deck = _deck(tmp_path / "buyer.pptx")
    with pytest.raises(DeckSectionError) as error:
        append_sections(deck, tmp_path / "out.pptx", [DeckSection("Title Slide", "T", ("ok", " "))])
    assert _code(error) == "empty_bullet"


def test_newline_in_a_bullet_is_refused(tmp_path: Path) -> None:
    deck = _deck(tmp_path / "buyer.pptx")
    with pytest.raises(DeckSectionError) as error:
        append_sections(deck, tmp_path / "out.pptx", [DeckSection("Title Slide", "T", ("a\nb",))])
    assert _code(error) == "text_has_newline"


def test_control_character_is_refused(tmp_path: Path) -> None:
    deck = _deck(tmp_path / "buyer.pptx")
    with pytest.raises(DeckSectionError) as error:
        append_sections(deck, tmp_path / "out.pptx", [DeckSection("Title Slide", "T", ("a\x07b",))])
    assert _code(error) == "text_has_control_character"


def test_existing_output_is_not_overwritten(tmp_path: Path) -> None:
    deck = _deck(tmp_path / "buyer.pptx")
    out = tmp_path / "out.pptx"
    out.write_bytes(b"keep")
    with pytest.raises(DeckSectionError) as error:
        append_sections(deck, out, [SECTION])
    assert _code(error) == "output_exists"
    assert out.read_bytes() == b"keep"


def test_output_equal_to_template_is_refused(tmp_path: Path) -> None:
    deck = _deck(tmp_path / "buyer.pptx")
    before = deck.read_bytes()
    with pytest.raises(DeckSectionError) as error:
        append_sections(deck, deck, [SECTION])
    assert _code(error) == "output_is_template"
    assert deck.read_bytes() == before


def test_refusal_on_the_second_section_leaves_no_output(tmp_path: Path) -> None:
    deck = _deck(tmp_path / "buyer.pptx")
    sections = [
        SECTION,
        DeckSection("No Such Layout", "T", ("b",)),
    ]
    with pytest.raises(DeckSectionError):
        append_sections(deck, tmp_path / "out.pptx", sections)
    assert not (tmp_path / "out.pptx").exists()
    assert not (tmp_path / "out.pptx.tmp").exists()


def test_pptm_is_refused(tmp_path: Path) -> None:
    deck = _deck(tmp_path / "deck.pptm")
    with pytest.raises(DeckSectionError) as error:
        append_sections(deck, tmp_path / "out.pptx", [SECTION])
    assert _code(error) == "template_suffix"


def test_missing_template_is_refused(tmp_path: Path) -> None:
    with pytest.raises(DeckSectionError) as error:
        append_sections(tmp_path / "absent.pptx", tmp_path / "out.pptx", [SECTION])
    assert _code(error) == "template_missing"


def test_unreadable_template_is_refused(tmp_path: Path) -> None:
    deck = tmp_path / "broken.pptx"
    deck.write_bytes(b"not a zip")
    with pytest.raises(DeckSectionError) as error:
        append_sections(deck, tmp_path / "out.pptx", [SECTION])
    assert _code(error) == "template_unreadable"


def test_deck_without_a_presentation_part_is_refused(tmp_path: Path) -> None:
    deck = _deck(tmp_path / "poor.pptx", with_presentation=False)
    with pytest.raises(DeckSectionError) as error:
        append_sections(deck, tmp_path / "out.pptx", [SECTION])
    assert _code(error) == "template_has_no_presentation"


def test_no_sections_is_refused(tmp_path: Path) -> None:
    deck = _deck(tmp_path / "buyer.pptx")
    with pytest.raises(DeckSectionError) as error:
        append_sections(deck, tmp_path / "out.pptx", [])
    assert _code(error) == "no_sections"


def test_a_template_changed_during_the_run_is_refused_and_leaves_no_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    deck = _deck(tmp_path / "buyer.pptx")
    out = tmp_path / "out.pptx"
    real_copyfile = shutil.copyfile

    def copyfile_then_change(
        source: str | os.PathLike[str],
        target: str | os.PathLike[str],
        *,
        follow_symlinks: bool = True,
    ) -> str | os.PathLike[str]:
        result = real_copyfile(source, target, follow_symlinks=follow_symlinks)
        changed = Path(source)
        changed.write_bytes(changed.read_bytes() + b"\x00")
        return result

    monkeypatch.setattr("cddw.report_composer.deck_sections.shutil.copyfile", copyfile_then_change)
    with pytest.raises(DeckSectionError) as error:
        append_sections(deck, out, [SECTION])
    assert "template_changed" in str(error.value)
    assert not out.exists()
    assert not (tmp_path / "out.pptx.tmp").exists()


def test_oversize_template_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    deck = _deck(tmp_path / "buyer.pptx")
    real_stat = Path.stat
    size = MAX_PRESENTATION_BYTES + 1

    def fake_stat(self: Path, *args: object, **kwargs: object) -> os.stat_result:
        result = real_stat(self)
        if self == deck:
            return os.stat_result(
                (
                    result.st_mode,
                    result.st_ino,
                    result.st_dev,
                    result.st_nlink,
                    result.st_uid,
                    result.st_gid,
                    size,
                    result.st_atime,
                    result.st_mtime,
                    result.st_ctime,
                )
            )
        return result

    monkeypatch.setattr(Path, "stat", fake_stat)
    with pytest.raises(DeckSectionError) as error:
        append_sections(deck, tmp_path / "out.pptx", [SECTION])
    assert _code(error) == "template_too_large"


def test_receipt_carries_no_absolute_path(tmp_path: Path) -> None:
    deck = _deck(tmp_path / "buyer.pptx")
    receipt = append_sections(deck, tmp_path / "out.pptx", [SECTION])
    rendered = repr(receipt)
    assert str(tmp_path) not in rendered
    assert "/" not in receipt.source_name and "/" not in receipt.output_name
    assert "\\" not in receipt.source_name and "\\" not in receipt.output_name
