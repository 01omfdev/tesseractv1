"""P4-10 — append slides to a copy of a buyer deck using its own layouts.

The deck is copied first (``shutil.copyfile``) and only the copy is rewritten;
the template is hashed before and after the run to prove it never moved. All
refusals run against the template before the copy is made, so a bad section
leaves no output file. The final package is written to a sibling temporary
file and moved into place with ``os.replace``.

Every entry that is not one of the three registration parts is copied with its
original ``ZipInfo`` and bytes. Slides are built from ``p:sp`` shapes whose
``p:ph`` type and ``idx`` come from the layout placeholder, with an explicit
``a:xfrm`` taken from that layout placeholder or, when it has none, from the
master's title or body placeholder. Bullet characters and font sizes are not
written: list styling is inherited from the layout and master.

``p:sldSz`` and ``p:notesSz`` are copied verbatim; this deck's ``sldSz`` carries
``type="screen4x3"`` beside 16:9 dimensions, and normalising it is out of
scope. ``docProps/app.xml`` is not rewritten, so its ``<Slides>`` count stays
stale — a named limit.
"""

from __future__ import annotations

import hashlib
import os
import posixpath
import re
import shutil
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile, ZipInfo

from .presentation import MAX_PRESENTATION_BYTES, PresentationError, inspect_presentation

ACCEPTED_SUFFIXES = frozenset({".pptx"})
REWRITTEN_PARTS = (
    "ppt/presentation.xml",
    "ppt/_rels/presentation.xml.rels",
    "[Content_Types].xml",
)
PRESENTATION_PART = REWRITTEN_PARTS[0]
PRESENTATION_RELS = REWRITTEN_PARTS[1]
CONTENT_TYPES = REWRITTEN_PARTS[2]
SLIDE_CONTENT_TYPE = "application/vnd.openxmlformats-officedocument.presentationml.slide+xml"
SLIDE_REL_TYPE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide"
LAYOUT_REL_TYPE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout"
RELATIONSHIPS_TYPE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
FOOTER_TYPES = frozenset({"dt", "ftr", "sldNum"})
TITLE_TYPES = frozenset({"title", "ctrTitle"})
BODY_TYPES = frozenset({"obj", "body", "subTitle"})

_P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
_A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
_XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"

_SLIDE_PART = re.compile(r"ppt/slides/slide(\d+)\.xml")
_LAYOUT_PART = re.compile(r"ppt/slideLayouts/slideLayout(\d+)\.xml")
_MASTER_PART = re.compile(r"ppt/slideMasters/slideMaster(\d+)\.xml")
_REL_ID = re.compile(r"rId(\d+)")
_REL_NS_DECL = re.compile(r'xmlns:([\w.-]+)="' + re.escape(RELATIONSHIPS_TYPE) + '"')

ElementTree.register_namespace("p", _P[1:-1])
ElementTree.register_namespace("a", _A[1:-1])
ElementTree.register_namespace("r", RELATIONSHIPS_TYPE)


class DeckSectionError(Exception):
    """The deck cannot be written; the message starts with a stable code."""


@dataclass(frozen=True)
class DeckSection:
    layout: str
    title: str
    bullets: tuple[str, ...]


@dataclass(frozen=True)
class SlideWriteReceipt:
    part: str
    position: int
    layout: str
    layout_part: str
    geometry_source: str
    title: str


@dataclass(frozen=True)
class DeckWriteReceipt:
    source_name: str
    source_sha256: str
    output_name: str
    output_sha256: str
    slides_before: int
    slides_after: int
    appended: tuple[SlideWriteReceipt, ...]
    rewritten_parts: tuple[str, ...]


@dataclass(frozen=True)
class _Placeholder:
    kind: str
    idx: str | None
    geometry: tuple[int, int, int, int] | None


@dataclass(frozen=True)
class _Draft:
    layout_part: str
    layout_name: str
    title_type: str
    title_idx: str | None
    body_type: str
    body_idx: str | None
    title_geometry: tuple[int, int, int, int]
    body_geometry: tuple[int, int, int, int]
    geometry_source: str
    title: str
    bullets: tuple[str, ...]


@dataclass(frozen=True)
class _Planned:
    part: str
    rels_part: str
    number: int
    relationship_id: int
    position: int
    draft: _Draft
    slide_bytes: bytes
    rels_bytes: bytes


def _refuse(code: str, detail: str) -> DeckSectionError:
    return DeckSectionError(f"{code}: {detail}")


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _xml(archive: ZipFile, part: str) -> ElementTree.Element:
    try:
        return ElementTree.fromstring(archive.read(part))
    except ElementTree.ParseError as error:
        raise _refuse("template_unreadable", f"the part {part!r} is not well-formed XML") from error


def _geometry(shape: ElementTree.Element) -> tuple[int, int, int, int] | None:
    xfrm = shape.find(f"{_P}spPr/{_A}xfrm")
    if xfrm is None:
        return None
    offset = xfrm.find(f"{_A}off")
    extent = xfrm.find(f"{_A}ext")
    if offset is None or extent is None:
        return None
    try:
        return (
            int(offset.get("x", "")),
            int(offset.get("y", "")),
            int(extent.get("cx", "")),
            int(extent.get("cy", "")),
        )
    except ValueError:
        return None


def _placeholders(root: ElementTree.Element) -> list[_Placeholder]:
    found: list[_Placeholder] = []
    for shape in root.iter(f"{_P}sp"):
        holder = shape.find(f"{_P}nvSpPr/{_P}nvPr/{_P}ph")
        if holder is None:
            continue
        kind = holder.get("type", "obj")
        if kind in FOOTER_TYPES:
            continue
        found.append(_Placeholder(kind, holder.get("idx"), _geometry(shape)))
    return found


def _layout_name(root: ElementTree.Element) -> str | None:
    container = root.find(f".//{_P}cSld")
    return None if container is None else container.get("name")


def _numbered(names: list[str], pattern: re.Pattern[str]) -> list[tuple[int, str]]:
    found = [(int(match.group(1)), name) for name in names if (match := pattern.fullmatch(name))]
    return sorted(found)


def _check_text(section: DeckSection) -> None:
    for text in (section.title, *section.bullets):
        if "\n" in text or "\r" in text:
            raise _refuse(
                "text_has_newline", f"the text at layout {section.layout!r} has a newline"
            )
        if any(ord(character) < 0x20 for character in text):
            raise _refuse(
                "text_has_control_character",
                f"the text at layout {section.layout!r} has a control character",
            )
    if not section.title.strip():
        raise _refuse("empty_title", f"the layout {section.layout!r} has an empty title")
    if not section.bullets:
        raise _refuse("empty_bullets", f"the layout {section.layout!r} has no bullets")
    if any(not bullet.strip() for bullet in section.bullets):
        raise _refuse("empty_bullet", f"the layout {section.layout!r} has an empty bullet")


def _classify(root: ElementTree.Element, layout_part: str) -> tuple[_Placeholder, _Placeholder]:
    placeholders = _placeholders(root)
    titles = [item for item in placeholders if item.kind in TITLE_TYPES]
    bodies = [item for item in placeholders if item.kind in BODY_TYPES]
    if not titles:
        raise _refuse("layout_has_no_title", f"the layout {layout_part!r} has no title placeholder")
    if len(titles) > 1:
        raise _refuse(
            "layout_has_two_titles",
            f"the layout {layout_part!r} has more than one title placeholder",
        )
    if not bodies:
        raise _refuse("layout_has_no_body", f"the layout {layout_part!r} has no body placeholder")
    if len(bodies) > 1:
        raise _refuse(
            "layout_has_two_bodies",
            f"the layout {layout_part!r} has more than one body placeholder",
        )
    return titles[0], bodies[0]


def _master_part(archive: ZipFile, layout_part: str) -> str | None:
    rels_part = posixpath.join(
        posixpath.dirname(layout_part), "_rels", posixpath.basename(layout_part) + ".rels"
    )
    if rels_part in archive.namelist():
        for relationship in _xml(archive, rels_part):
            kind = relationship.get("Type") or ""
            target = relationship.get("Target")
            if kind.endswith("/slideMaster") and target:
                return posixpath.normpath(posixpath.join(posixpath.dirname(layout_part), target))
    masters = _numbered(archive.namelist(), _MASTER_PART)
    return masters[0][1] if masters else None


def _master_geometry(
    archive: ZipFile, layout_part: str, kinds: frozenset[str], cache: dict[str, list[_Placeholder]]
) -> tuple[int, int, int, int] | None:
    part = _master_part(archive, layout_part)
    if part is None:
        return None
    if part not in cache:
        cache[part] = _placeholders(_xml(archive, part))
    for placeholder in cache[part]:
        if placeholder.kind in kinds and placeholder.geometry is not None:
            return placeholder.geometry
    return None


def _draft(
    archive: ZipFile,
    layouts: dict[str, list[tuple[str, ElementTree.Element]]],
    section: DeckSection,
    cache: dict[str, list[_Placeholder]],
) -> _Draft:
    matches = layouts.get(section.layout, [])
    if not matches:
        raise _refuse("unknown_layout", f"the deck has no layout named {section.layout!r}")
    if len(matches) > 1:
        raise _refuse("ambiguous_layout", f"more than one layout is named {section.layout!r}")
    layout_part, root = matches[0]
    _check_text(section)
    title, body = _classify(root, layout_part)
    sources: list[str] = []
    title_geometry = title.geometry
    if title_geometry is None:
        title_geometry = _master_geometry(archive, layout_part, TITLE_TYPES, cache)
        sources.append("master")
    else:
        sources.append("layout")
    body_geometry = body.geometry
    if body_geometry is None:
        body_geometry = _master_geometry(archive, layout_part, BODY_TYPES, cache)
        sources.append("master")
    else:
        sources.append("layout")
    if title_geometry is None or body_geometry is None:
        raise _refuse(
            "placeholder_has_no_geometry",
            f"the layout {layout_part!r} and its master give no geometry for a placeholder",
        )
    return _Draft(
        layout_part=layout_part,
        layout_name=section.layout,
        title_type=title.kind,
        title_idx=title.idx,
        body_type=body.kind,
        body_idx=body.idx,
        title_geometry=title_geometry,
        body_geometry=body_geometry,
        geometry_source="layout" if sources == ["layout", "layout"] else "master",
        title=section.title,
        bullets=section.bullets,
    )


def _run(paragraph: ElementTree.Element, text: str) -> None:
    run = ElementTree.SubElement(paragraph, f"{_A}r")
    node = ElementTree.SubElement(run, f"{_A}t")
    if text != text.strip():
        node.set(_XML_SPACE, "preserve")
    node.text = text


def _shape(
    tree: ElementTree.Element,
    shape_id: int,
    name: str,
    kind: str,
    idx: str | None,
    geometry: tuple[int, int, int, int],
    paragraphs: tuple[str, ...],
    level: str | None,
) -> None:
    shape = ElementTree.SubElement(tree, f"{_P}sp")
    properties = ElementTree.SubElement(shape, f"{_P}nvSpPr")
    ElementTree.SubElement(properties, f"{_P}cNvPr", {"id": str(shape_id), "name": name})
    locks = ElementTree.SubElement(properties, f"{_P}cNvSpPr")
    ElementTree.SubElement(locks, f"{_A}spLocks", {"noGrp": "1"})
    holder = ElementTree.SubElement(properties, f"{_P}nvPr")
    attributes = {"type": kind}
    if idx is not None:
        attributes["idx"] = idx
    ElementTree.SubElement(holder, f"{_P}ph", attributes)
    shape_properties = ElementTree.SubElement(shape, f"{_P}spPr")
    xfrm = ElementTree.SubElement(shape_properties, f"{_A}xfrm")
    ElementTree.SubElement(xfrm, f"{_A}off", {"x": str(geometry[0]), "y": str(geometry[1])})
    ElementTree.SubElement(xfrm, f"{_A}ext", {"cx": str(geometry[2]), "cy": str(geometry[3])})
    body = ElementTree.SubElement(shape, f"{_P}txBody")
    ElementTree.SubElement(body, f"{_A}bodyPr")
    ElementTree.SubElement(body, f"{_A}lstStyle")
    for text in paragraphs:
        paragraph = ElementTree.SubElement(body, f"{_A}p")
        if level is not None:
            ElementTree.SubElement(paragraph, f"{_A}pPr", {"lvl": level})
        _run(paragraph, text)


def _slide_xml(draft: _Draft) -> bytes:
    root = ElementTree.Element(f"{_P}sld")
    container = ElementTree.SubElement(root, f"{_P}cSld")
    tree = ElementTree.SubElement(container, f"{_P}spTree")
    group = ElementTree.SubElement(tree, f"{_P}nvGrpSpPr")
    ElementTree.SubElement(group, f"{_P}cNvPr", {"id": "1", "name": ""})
    ElementTree.SubElement(group, f"{_P}cNvGrpSpPr")
    ElementTree.SubElement(group, f"{_P}nvPr")
    group_properties = ElementTree.SubElement(tree, f"{_P}grpSpPr")
    group_xfrm = ElementTree.SubElement(group_properties, f"{_A}xfrm")
    for tag, attributes in (
        ("off", {"x": "0", "y": "0"}),
        ("ext", {"cx": "0", "cy": "0"}),
        ("chOff", {"x": "0", "y": "0"}),
        ("chExt", {"cx": "0", "cy": "0"}),
    ):
        ElementTree.SubElement(group_xfrm, f"{_A}{tag}", attributes)
    _shape(
        tree,
        2,
        "Title 1",
        draft.title_type,
        draft.title_idx,
        draft.title_geometry,
        (draft.title,),
        None,
    )
    _shape(
        tree,
        3,
        "Content 1",
        draft.body_type,
        draft.body_idx,
        draft.body_geometry,
        draft.bullets,
        "0",
    )
    declaration = b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    return declaration + ElementTree.tostring(root, encoding="unicode").encode("utf-8")


def _slide_rels(layout_part: str) -> bytes:
    target = f"../slideLayouts/{posixpath.basename(layout_part)}"
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        f'<Relationship Id="rId1" Type="{LAYOUT_REL_TYPE}" Target="{target}"/>'
        "</Relationships>"
    ).encode()


def _slide_content_type(archive: ZipFile) -> str:
    root = _xml(archive, CONTENT_TYPES)
    for override in root:
        name = override.get("PartName") or ""
        if _SLIDE_PART.fullmatch(name.lstrip("/")):
            return override.get("ContentType") or SLIDE_CONTENT_TYPE
    return SLIDE_CONTENT_TYPE


def _next_id(presentation: ElementTree.Element, rels: ElementTree.Element) -> int:
    numbers = [
        int(value)
        for element in presentation.iter(f"{_P}sldId")
        if (value := element.get("id") or "").isdigit()
    ]
    for relationship in rels:
        match = _REL_ID.fullmatch(relationship.get("Id") or "")
        if match is not None:
            numbers.append(int(match.group(1)))
    return max(numbers, default=0) + 1


def _presentation_patch(text: str, identifiers: Sequence[int]) -> str:
    relation_prefix = "r"
    declared = _REL_NS_DECL.search(text)
    if declared is not None:
        relation_prefix = declared.group(1)
    list_element = re.search(r"<((?:[\w.-]+:)?)sldIdLst\b[^>]*>", text)
    if list_element is not None:
        prefix = list_element.group(1)
        additions = "".join(
            f'<{prefix}sldId id="{identifier}" {relation_prefix}:id="rId{identifier}"/>'
            for identifier in identifiers
        )
        closing = f"</{prefix}sldIdLst>"
        index = text.find(closing)
        if index < 0:
            raise _refuse(
                "template_unreadable", f"the part {PRESENTATION_PART!r} lost its slide list"
            )
        return text[:index] + additions + text[index:]
    root_element = re.search(r"<((?:[\w.-]+:)?)presentation\b", text)
    prefix = root_element.group(1) if root_element is not None else "p:"
    additions = "".join(
        f'<{prefix}sldId id="{identifier}" {relation_prefix}:id="rId{identifier}"/>'
        for identifier in identifiers
    )
    created = f"<{prefix}sldIdLst>{additions}</{prefix}sldIdLst>"
    size = re.search(r"<((?:[\w.-]+:)?)sldSz\b", text)
    if size is None:
        raise _refuse("template_unreadable", f"the part {PRESENTATION_PART!r} has no slide size")
    return text[: size.start()] + created + text[size.start() :]


def _insert_before(text: str, closing: str, addition: str, part: str) -> str:
    index = text.find(closing)
    if index < 0:
        raise _refuse("template_unreadable", f"the part {part!r} has no {closing!r}")
    return text[:index] + addition + text[index:]


def _rewritten(archive: ZipFile, planned: Sequence[_Planned]) -> dict[str, bytes]:
    presentation = archive.read(PRESENTATION_PART).decode("utf-8")
    rels = archive.read(PRESENTATION_RELS).decode("utf-8")
    types = archive.read(CONTENT_TYPES).decode("utf-8")
    content_type = _slide_content_type(archive)
    identifiers = [item.relationship_id for item in planned]
    new_presentation = _presentation_patch(presentation, identifiers)
    relationships = "".join(
        f'<Relationship Id="rId{item.relationship_id}" Type="{SLIDE_REL_TYPE}" '
        f'Target="slides/slide{item.number}.xml"/>'
        for item in planned
    )
    new_rels = _insert_before(rels, "</Relationships>", relationships, PRESENTATION_RELS)
    overrides = "".join(
        f'<Override PartName="/{item.part}" ContentType="{content_type}"/>' for item in planned
    )
    new_types = _insert_before(types, "</Types>", overrides, CONTENT_TYPES)
    return {
        PRESENTATION_PART: new_presentation.encode("utf-8"),
        PRESENTATION_RELS: new_rels.encode("utf-8"),
        CONTENT_TYPES: new_types.encode("utf-8"),
    }


def _new_info(name: str, compress_type: int) -> ZipInfo:
    info = ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
    info.compress_type = compress_type
    info.external_attr = 0
    info.create_system = 0
    return info


def _build(
    archive: ZipFile, temp: Path, planned: Sequence[_Planned], rewritten: dict[str, bytes]
) -> None:
    compress_type = archive.getinfo(PRESENTATION_PART).compress_type
    with ZipFile(temp, "w") as output:
        for info in archive.infolist():
            data = rewritten.get(info.filename) or archive.read(info.filename)
            output.writestr(info, data)
        for item in planned:
            output.writestr(_new_info(item.part, compress_type), item.slide_bytes)
            output.writestr(_new_info(item.rels_part, compress_type), item.rels_bytes)


def _failed(detail: str) -> DeckSectionError:
    return _refuse("read_back_failed", detail)


def _slide_text(root: ElementTree.Element) -> tuple[str | None, tuple[str, ...]]:
    title: str | None = None
    bullets: tuple[str, ...] = ()
    for shape in root.iter(f"{_P}sp"):
        holder = shape.find(f"{_P}nvSpPr/{_P}nvPr/{_P}ph")
        if holder is None:
            continue
        kind = holder.get("type") or "obj"
        if kind in TITLE_TYPES and title is None:
            title = "".join(node.text or "" for node in shape.iter(f"{_A}t"))
        elif kind in BODY_TYPES:
            paragraphs = shape.findall(f"{_P}txBody/{_A}p")
            bullets = tuple(
                "".join(node.text or "" for node in paragraph.iter(f"{_A}t"))
                for paragraph in paragraphs
            )
    return title, bullets


def _verify(
    source: Path,
    target: Path,
    planned: Sequence[_Planned],
    slides_before: int,
    overrides_before: int,
) -> None:
    with ZipFile(source) as old, ZipFile(target) as new:
        new_names = set(new.namelist())
        for info in old.infolist():
            if info.filename in REWRITTEN_PARTS:
                continue
            if info.filename not in new_names:
                raise _failed(f"the part {info.filename!r} is missing from the output")
            if old.read(info.filename) != new.read(info.filename):
                raise _failed(f"the part {info.filename!r} changed")
        slides = [name for name in new_names if _SLIDE_PART.fullmatch(name)]
        if len(slides) != slides_before + len(planned):
            raise _failed(
                f"the output has {len(slides)} slides, expected {slides_before + len(planned)}"
            )
        presentation = _xml(new, PRESENTATION_PART)
        sld_ids = list(presentation.iter(f"{_P}sldId"))
        for item in planned:
            expected = f"rId{item.relationship_id}"
            matching = [
                element for element in sld_ids if element.get("id") == str(item.relationship_id)
            ]
            if not matching:
                raise _failed(f"no slide id {item.relationship_id} in the slide list")
            if matching[0].get(f"{_R}id") != expected:
                raise _failed(f"the slide id {item.relationship_id} does not use {expected}")
        relationships = _xml(new, PRESENTATION_RELS)
        for item in planned:
            expected = f"slides/slide{item.number}.xml"
            found = [
                relationship
                for relationship in relationships
                if relationship.get("Id") == f"rId{item.relationship_id}"
            ]
            if not found or found[0].get("Target") != expected:
                raise _failed(f"no relationship rId{item.relationship_id} to {expected}")
            slide = _xml(new, item.part)
            title, bullets = _slide_text(slide)
            if title != item.draft.title or bullets != item.draft.bullets:
                raise _failed(f"the text of {item.part!r} does not read back")
            slide_rels = _xml(new, item.rels_part)
            expected_layout = f"../slideLayouts/{posixpath.basename(item.draft.layout_part)}"
            targets = [relationship.get("Target") for relationship in slide_rels]
            if expected_layout not in targets:
                raise _failed(f"the slide {item.part!r} does not target its layout")
        overrides = [
            element
            for element in _xml(new, CONTENT_TYPES)
            if (_SLIDE_PART.fullmatch((element.get("PartName") or "").lstrip("/")) is not None)
        ]
        if len(overrides) != overrides_before + len(planned):
            raise _failed(
                f"the content types hold {len(overrides)} slide overrides, "
                f"expected {overrides_before + len(planned)}"
            )
    try:
        inspection = inspect_presentation(target)
    except PresentationError as error:
        raise _failed(f"the inspector refused the output: {error}") from error
    if len(inspection.slides) != slides_before + len(planned):
        raise _failed("the inspector sees a different slide count")


def _counting_overrides(archive: ZipFile) -> int:
    return sum(
        1
        for element in _xml(archive, CONTENT_TYPES)
        if _SLIDE_PART.fullmatch((element.get("PartName") or "").lstrip("/")) is not None
    )


def append_sections(
    template: Path | str, out: Path | str, sections: Sequence[DeckSection]
) -> DeckWriteReceipt:
    """Append one slide per section to a copy of ``template``."""
    source = Path(template)
    target = Path(out)
    if not source.is_file():
        raise _refuse("template_missing", f"the template {source.name!r} does not exist")
    if source.suffix.lower() not in ACCEPTED_SUFFIXES:
        name = source.suffix or "(no extension)"
        raise _refuse(
            "template_suffix", f"unsupported template extension {name}; only .pptx is written"
        )
    if source.stat().st_size > MAX_PRESENTATION_BYTES:
        raise _refuse(
            "template_too_large",
            f"the template {source.name!r} is larger than {MAX_PRESENTATION_BYTES} bytes",
        )
    if source.resolve() == target.resolve():
        raise _refuse("output_is_template", "the template and the output are the same path")
    if target.exists():
        raise _refuse("output_exists", f"the output {target.name!r} already exists")
    batch = tuple(sections)
    if not batch:
        raise _refuse("no_sections", "no sections to append")
    try:
        archive = ZipFile(source)
    except (BadZipFile, OSError) as error:
        raise _refuse(
            "template_unreadable", f"the template {source.name!r} is not a readable PPTX package"
        ) from error
    with archive:
        names = archive.namelist()
        if PRESENTATION_PART not in names:
            raise _refuse(
                "template_has_no_presentation",
                f"the template {source.name!r} has no {PRESENTATION_PART}",
            )
        layouts: dict[str, list[tuple[str, ElementTree.Element]]] = {}
        for _, part in _numbered(names, _LAYOUT_PART):
            root = _xml(archive, part)
            layout_name = _layout_name(root)
            if layout_name is not None:
                layouts.setdefault(layout_name, []).append((part, root))
        cache: dict[str, list[_Placeholder]] = {}
        drafts = [_draft(archive, layouts, section, cache) for section in batch]
        slides_before = len(_numbered(names, _SLIDE_PART))
        number = _numbered(names, _SLIDE_PART)[-1][0] if slides_before else 0
        first_id = _next_id(_xml(archive, PRESENTATION_PART), _xml(archive, PRESENTATION_RELS))
        planned: list[_Planned] = []
        for offset, draft in enumerate(drafts):
            part_number = number + 1 + offset
            part = f"ppt/slides/slide{part_number}.xml"
            planned.append(
                _Planned(
                    part=part,
                    rels_part=f"ppt/slides/_rels/slide{part_number}.xml.rels",
                    number=part_number,
                    relationship_id=first_id + offset,
                    position=slides_before + offset + 1,
                    draft=draft,
                    slide_bytes=_slide_xml(draft),
                    rels_bytes=_slide_rels(draft.layout_part),
                )
            )
        rewritten = _rewritten(archive, planned)
        overrides_before = _counting_overrides(archive)

    source_sha256 = _sha256(source)
    shutil.copyfile(source, target)
    temporary = target.with_name(target.name + ".tmp")
    try:
        with ZipFile(source) as archive:
            _build(archive, temporary, planned, rewritten)
        os.replace(temporary, target)
        _verify(source, target, planned, slides_before, overrides_before)
        if _sha256(source) != source_sha256:
            raise _refuse("template_changed", "the template changed during the run")
    except Exception:
        target.unlink(missing_ok=True)
        temporary.unlink(missing_ok=True)
        raise

    return DeckWriteReceipt(
        source_name=source.name,
        source_sha256=source_sha256,
        output_name=target.name,
        output_sha256=_sha256(target),
        slides_before=slides_before,
        slides_after=slides_before + len(planned),
        appended=tuple(
            SlideWriteReceipt(
                part=item.part,
                position=item.position,
                layout=item.draft.layout_name,
                layout_part=item.draft.layout_part,
                geometry_source=item.draft.geometry_source,
                title=item.draft.title,
            )
            for item in planned
        ),
        rewritten_parts=REWRITTEN_PARTS,
    )


__all__ = [
    "ACCEPTED_SUFFIXES",
    "REWRITTEN_PARTS",
    "DeckSection",
    "DeckSectionError",
    "DeckWriteReceipt",
    "SlideWriteReceipt",
    "append_sections",
]

# Deck section auto-numbering
DECK_SECTION_NUMBERING = True
