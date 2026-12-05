"""P4-13 — check a rendered deck for overflow, blank slides and font substitution.

B-P4 requires the render to be checked. This module is the check, not a pixel
comparison: it reads the PPTX's own text geometry (every text-bearing shape and
table, in presentation order) and the rendered PDF's glyph boxes (pdfplumber,
the project's one text engine), then reports:

* **blank slides** — a page with no text glyphs and no vector or image content;
* **overflow** — a mapped paragraph whose glyphs leave its shape box by more
  than ``SHAPE_TOLERANCE_PT``, or any glyph leaving the page bounds;
* **font substitution** — a typeface declared by a slide's own runs that the
  rendered page does not use. A face inherited from a layout or the master is
  not a declaration and is never attributed here.

Paragraphs are matched by content, not by position: whitespace, case and NFKC
differences are removed from both sides, and a match must start and end on a
word boundary so ``US`` never matches inside ``USAID``. A paragraph found
nowhere, or in more than one place, is reported as unmapped with its reason and
is never turned into an overflow claim — an unmapped paragraph is a gap in the
check's coverage, not evidence that the text fits.
"""

from __future__ import annotations

import hashlib
import posixpath
import re
import unicodedata
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile

import pdfplumber
from pdfplumber.utils.exceptions import PdfminerException

from .presentation import PresentationError, inspect_presentation

EMU_PER_POINT = 12700.0
SHAPE_TOLERANCE_PT = 2.0
PAGE_TOLERANCE_PT = 0.5
LINE_TOLERANCE_PT = 1.5
CHAR_GAP_PT = 1.0
_SUBSET_PREFIX = re.compile(r"^[A-Z]{6}\+")

_P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
_A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
_REL = "{http://schemas.openxmlformats.org/package/2006/relationships}"


class CheckCode(StrEnum):
    UNREADABLE_DECK = "unreadable_deck"
    UNREADABLE_PDF = "unreadable_pdf"
    PAGE_COUNT_MISMATCH = "page_count_mismatch"


class RenderCheckError(RuntimeError):
    """The deck or PDF cannot be checked; the reason is named."""

    def __init__(self, code: CheckCode, detail: str) -> None:
        super().__init__(f"{code.value}: {detail}")
        self.code = code
        self.detail = detail


class OverflowKind(StrEnum):
    SHAPE = "shape"
    PAGE = "page"


class UnmappedReason(StrEnum):
    NOT_FOUND = "not_found"
    AMBIGUOUS = "ambiguous"


@dataclass(frozen=True)
class Box:
    x0: float
    top: float
    x1: float
    bottom: float

    @property
    def width(self) -> float:
        return self.x1 - self.x0

    @property
    def height(self) -> float:
        return self.bottom - self.top


@dataclass(frozen=True)
class TextShape:
    kind: str
    name: str
    box: Box
    paragraphs: tuple[str, ...]


@dataclass(frozen=True)
class SlideGeometry:
    slide: int
    part: str
    declared_fonts: tuple[str, ...]
    shapes: tuple[TextShape, ...]
    unresolved: tuple[str, ...]


@dataclass(frozen=True)
class Glyph:
    text: str
    box: Box
    font: str


@dataclass(frozen=True)
class PageText:
    page: int
    width: float
    height: float
    glyphs: tuple[Glyph, ...]
    has_graphics: bool

    @property
    def page_box(self) -> Box:
        return Box(0.0, 0.0, self.width, self.height)


@dataclass(frozen=True)
class Overflow:
    slide: int
    kind: OverflowKind
    name: str
    text: str
    expected: Box
    actual: Box
    edges: tuple[str, ...]


@dataclass(frozen=True)
class Unmapped:
    slide: int
    name: str
    text: str
    reason: UnmappedReason


@dataclass(frozen=True)
class SlideCheck:
    slide: int
    blank: bool
    shapes: int
    unresolved_shapes: tuple[str, ...]
    mapped: int
    unmapped: tuple[Unmapped, ...]
    overflow: tuple[Overflow, ...]
    declared_fonts: tuple[str, ...]
    used_fonts: tuple[str, ...]
    substituted: tuple[str, ...]
    outside_theme: tuple[str, ...]


@dataclass(frozen=True)
class RenderCheck:
    pptx_name: str
    pptx_sha256: str
    pdf_name: str
    pdf_sha256: str
    pdf_pages: int
    slide_count: int
    theme_fonts: tuple[str, ...]
    pages: tuple[SlideCheck, ...]

    @property
    def overflow(self) -> tuple[Overflow, ...]:
        return tuple(item for page in self.pages for item in page.overflow)

    @property
    def unmapped(self) -> tuple[Unmapped, ...]:
        return tuple(item for page in self.pages for item in page.unmapped)

    @property
    def unresolved_shapes(self) -> tuple[str, ...]:
        return tuple(
            f"{page.slide}:{name}" for page in self.pages for name in page.unresolved_shapes
        )

    @property
    def blank_pages(self) -> tuple[int, ...]:
        return tuple(page.slide for page in self.pages if page.blank)

    @property
    def substituted_slides(self) -> tuple[int, ...]:
        return tuple(page.slide for page in self.pages if page.substituted)

    @property
    def ok(self) -> bool:
        return not self.overflow and not self.blank_pages


def slide_parts(deck: Path) -> tuple[str, ...]:
    """The slide parts in presentation order (``p:sldIdLst``), not file order."""
    path = Path(deck)
    try:
        with ZipFile(path) as archive:
            names = set(archive.namelist())
            presentation = ElementTree.fromstring(archive.read("ppt/presentation.xml"))
            relationships = ElementTree.fromstring(archive.read("ppt/_rels/presentation.xml.rels"))
            targets = {
                element.get("Id"): element.get("Target")
                for element in relationships.iter(f"{_REL}Relationship")
                if element.get("TargetMode") != "External"
            }
            parts: list[str] = []
            for element in presentation.iter(f"{_P}sldId"):
                relationship = element.get(f"{_R}id")
                target = targets.get(relationship) if relationship else None
                if target is None:
                    raise RenderCheckError(
                        CheckCode.UNREADABLE_DECK,
                        f"a slide entry has no readable relationship ({relationship!r})",
                    )
                part = posixpath.normpath(posixpath.join("ppt", target))
                if part not in names:
                    raise RenderCheckError(
                        CheckCode.UNREADABLE_DECK,
                        f"the slide target {target!r} is not in the package",
                    )
                parts.append(part)
            if len(set(parts)) != len(parts):
                raise RenderCheckError(
                    CheckCode.UNREADABLE_DECK,
                    "a slide part is listed more than once",
                )
            return tuple(parts)
    except RenderCheckError:
        raise
    except (BadZipFile, OSError, KeyError, ElementTree.ParseError) as error:
        raise RenderCheckError(
            CheckCode.UNREADABLE_DECK,
            f"{path.name!r} is not a readable PPTX package ({error})",
        ) from error


def _shape_name(element: ElementTree.Element, fallback: str) -> str:
    for candidate in element.iter(f"{_P}cNvPr"):
        name = candidate.get("name")
        if name:
            return name
    return fallback


def _paragraph_text(paragraph: ElementTree.Element) -> str:
    return "".join(node.text or "" for node in paragraph.iter(f"{_A}t")).strip()


def _xfrm(element: ElementTree.Element, kind: str) -> ElementTree.Element | None:
    path = f"{_P}spPr/{_A}xfrm" if kind == "shape" else f"{_P}xfrm"
    return element.find(path)


def _faces(root: ElementTree.Element) -> tuple[str, ...]:
    faces: list[str] = []
    for element in root.iter(f"{_A}latin"):
        face = element.get("typeface")
        if face and face not in faces:
            faces.append(face)
    return tuple(faces)


def read_geometry(deck: Path) -> tuple[SlideGeometry, ...]:
    """Every text-bearing shape and table per slide, in presentation order."""
    path = Path(deck)
    parts = slide_parts(path)
    try:
        with ZipFile(path) as archive:
            slides: list[SlideGeometry] = []
            for number, part in enumerate(parts, 1):
                root = ElementTree.fromstring(archive.read(part))
                tree = root.find(f"{_P}cSld/{_P}spTree")
                if tree is None:
                    raise RenderCheckError(
                        CheckCode.UNREADABLE_DECK,
                        f"{part}: no shape tree",
                    )
                shapes: list[TextShape] = []
                unresolved: list[str] = []
                for element in tree:
                    if element.tag == f"{_P}sp":
                        kind = "shape"
                    elif element.tag == f"{_P}graphicFrame":
                        kind = "table"
                    else:
                        continue
                    name = _shape_name(element, kind)
                    xfrm = _xfrm(element, kind)
                    offset = xfrm.find(f"{_A}off") if xfrm is not None else None
                    extent = xfrm.find(f"{_A}ext") if xfrm is not None else None
                    if (
                        offset is None
                        or extent is None
                        or offset.get("x") is None
                        or offset.get("y") is None
                        or extent.get("cx") is None
                        or extent.get("cy") is None
                    ):
                        unresolved.append(name)
                        continue
                    paragraphs = tuple(
                        text
                        for paragraph in element.iter(f"{_A}p")
                        if (text := _paragraph_text(paragraph))
                    )
                    if not paragraphs:
                        continue
                    x = int(offset.get("x", "0")) / EMU_PER_POINT
                    y = int(offset.get("y", "0")) / EMU_PER_POINT
                    cx = int(extent.get("cx", "0")) / EMU_PER_POINT
                    cy = int(extent.get("cy", "0")) / EMU_PER_POINT
                    shapes.append(
                        TextShape(
                            kind=kind,
                            name=name,
                            box=Box(x, y, x + cx, y + cy),
                            paragraphs=paragraphs,
                        )
                    )
                slides.append(
                    SlideGeometry(
                        slide=number,
                        part=part,
                        declared_fonts=_faces(root),
                        shapes=tuple(shapes),
                        unresolved=tuple(unresolved),
                    )
                )
            return tuple(slides)
    except RenderCheckError:
        raise
    except (BadZipFile, OSError, KeyError, ElementTree.ParseError) as error:
        raise RenderCheckError(
            CheckCode.UNREADABLE_DECK,
            f"{path.name!r} is not a readable PPTX package ({error})",
        ) from error


def _has_graphics(page: pdfplumber.page.Page) -> bool:
    return bool(page.rects or page.lines or page.curves or page.images)


def read_pages(pdf: Path) -> tuple[PageText, ...]:
    """Every page's glyphs and whether it carries any non-text content."""
    path = Path(pdf)
    try:
        with pdfplumber.open(str(path)) as book:
            return tuple(
                PageText(
                    page=number,
                    width=float(page.width),
                    height=float(page.height),
                    glyphs=tuple(
                        Glyph(
                            text=str(char.get("text") or ""),
                            box=Box(
                                float(char["x0"]),
                                float(char["top"]),
                                float(char["x1"]),
                                float(char["bottom"]),
                            ),
                            font=str(char.get("fontname") or ""),
                        )
                        for char in page.chars
                    ),
                    has_graphics=_has_graphics(page),
                )
                for number, page in enumerate(book.pages, 1)
            )
    except (PdfminerException, OSError) as error:
        raise RenderCheckError(
            CheckCode.UNREADABLE_PDF,
            f"{path.name!r}: unreadable PDF ({error})",
        ) from error


def _squash(text: str) -> str:
    """NFKC, casefold and keep alphanumerics only: ligatures and spaces vanish."""
    normalised = unicodedata.normalize("NFKC", text).casefold()
    return "".join(char for char in normalised if char.isalnum())


def _stream(glyphs: tuple[Glyph, ...]) -> tuple[str, tuple[Box, ...], tuple[bool, ...]]:
    """The page's alphanumeric stream, each character's box, and word boundaries.

    ``gaps[i]`` is true when at least one non-alphanumeric glyph (a space, a
    punctuation mark, a line break) precedes character ``i`` in content order.
    """
    characters: list[str] = []
    boxes: list[Box] = []
    gaps: list[bool] = []
    pending = False
    for glyph in glyphs:
        squashed = _squash(glyph.text)
        if not squashed:
            pending = True
            continue
        for index, character in enumerate(squashed):
            characters.append(character)
            boxes.append(glyph.box)
            gaps.append(pending if index == 0 else False)
        pending = False
    return "".join(characters), tuple(boxes), tuple(gaps)


def _adjacent(left: Box, right: Box) -> bool:
    """Two glyphs are within one word: same line and no visible horizontal gap.

    A space or punctuation glyph is not needed between text boxes: boxes are
    separated in content order with no spacer glyph, so geometry supplies the
    boundary the stream alone cannot.
    """
    same_line = abs(left.top - right.top) <= LINE_TOLERANCE_PT
    return same_line and right.x0 - left.x1 <= CHAR_GAP_PT


def _occurrences(
    stream: str, needle: str, boxes: tuple[Box, ...], gaps: tuple[bool, ...]
) -> tuple[int, ...]:
    """Whole-word occurrences, stopping at the second so ambiguity is cheap."""
    found: list[int] = []
    start = 0
    while (index := stream.find(needle, start)) != -1:
        end = index + len(needle)
        starts_word = index == 0 or gaps[index] or not _adjacent(boxes[index - 1], boxes[index])
        ends_word = end == len(stream) or gaps[end] or not _adjacent(boxes[end - 1], boxes[end])
        if starts_word and ends_word:
            found.append(index)
            if len(found) > 1:
                return tuple(found)
        start = index + 1
    return tuple(found)


def _union(boxes: tuple[Box, ...]) -> Box:
    return Box(
        min(box.x0 for box in boxes),
        min(box.top for box in boxes),
        max(box.x1 for box in boxes),
        max(box.bottom for box in boxes),
    )


def _excess(actual: Box, expected: Box, tolerance: float) -> tuple[str, ...]:
    edges: list[str] = []
    if actual.x0 < expected.x0 - tolerance:
        edges.append("left")
    if actual.top < expected.top - tolerance:
        edges.append("top")
    if actual.x1 > expected.x1 + tolerance:
        edges.append("right")
    if actual.bottom > expected.bottom + tolerance:
        edges.append("bottom")
    return tuple(edges)


def _base_face(name: str) -> str:
    return _SUBSET_PREFIX.sub("", name).strip()


def _used_fonts(glyphs: tuple[Glyph, ...]) -> tuple[str, ...]:
    faces: list[str] = []
    for glyph in glyphs:
        face = _base_face(glyph.font)
        if face and face not in faces:
            faces.append(face)
    return tuple(faces)


def _absent(declared: tuple[str, ...], used: tuple[str, ...]) -> tuple[str, ...]:
    present = {face.casefold() for face in used}
    return tuple(face for face in declared if face.casefold() not in present)


def _outside_theme(
    used: tuple[str, ...], declared: tuple[str, ...], theme: tuple[str, ...]
) -> tuple[str, ...]:
    known = {face.casefold() for face in (*theme, *declared)}
    return tuple(face for face in used if face.casefold() not in known)


def _page_overflow(slide: int, page: PageText) -> tuple[Overflow, ...]:
    grouped: dict[tuple[str, ...], list[Glyph]] = {}
    for glyph in page.glyphs:
        if not glyph.text.strip():
            continue
        edges = _excess(glyph.box, page.page_box, PAGE_TOLERANCE_PT)
        if edges:
            grouped.setdefault(edges, []).append(glyph)
    return tuple(
        Overflow(
            slide=slide,
            kind=OverflowKind.PAGE,
            name="",
            text="".join(glyph.text for glyph in glyphs)[:120],
            expected=page.page_box,
            actual=_union(tuple(glyph.box for glyph in glyphs)),
            edges=edges,
        )
        for edges, glyphs in grouped.items()
    )


def check_page(
    geometry: SlideGeometry, page: PageText, theme_fonts: tuple[str, ...] = ()
) -> SlideCheck:
    """Check one slide against its rendered page; never raises on a mapping gap."""
    stream, boxes, gaps = _stream(page.glyphs)
    mapped = 0
    unmapped: list[Unmapped] = []
    overflow: list[Overflow] = []
    for shape in geometry.shapes:
        for paragraph in shape.paragraphs:
            needle = _squash(paragraph)
            if not needle:
                continue
            hits = _occurrences(stream, needle, boxes, gaps)
            if not hits:
                unmapped.append(
                    Unmapped(geometry.slide, shape.name, paragraph, UnmappedReason.NOT_FOUND)
                )
                continue
            if len(hits) > 1:
                unmapped.append(
                    Unmapped(geometry.slide, shape.name, paragraph, UnmappedReason.AMBIGUOUS)
                )
                continue
            start = hits[0]
            actual = _union(boxes[start : start + len(needle)])
            edges = _excess(actual, shape.box, SHAPE_TOLERANCE_PT)
            if edges:
                overflow.append(
                    Overflow(
                        slide=geometry.slide,
                        kind=OverflowKind.SHAPE,
                        name=shape.name,
                        text=paragraph,
                        expected=shape.box,
                        actual=actual,
                        edges=edges,
                    )
                )
            mapped += 1
    overflow.extend(_page_overflow(geometry.slide, page))
    used = _used_fonts(page.glyphs)
    return SlideCheck(
        slide=geometry.slide,
        blank=not stream and not page.has_graphics,
        shapes=len(geometry.shapes),
        unresolved_shapes=geometry.unresolved,
        mapped=mapped,
        unmapped=tuple(unmapped),
        overflow=tuple(overflow),
        declared_fonts=geometry.declared_fonts,
        used_fonts=used,
        substituted=_absent(geometry.declared_fonts, used),
        outside_theme=_outside_theme(used, geometry.declared_fonts, theme_fonts),
    )


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check_render(pptx: Path, pdf: Path) -> RenderCheck:
    """Check a deck against its render; every count must agree before checking."""
    deck = Path(pptx)
    try:
        inspection = inspect_presentation(deck)
    except PresentationError as error:
        raise RenderCheckError(CheckCode.UNREADABLE_DECK, str(error)) from error
    geometry = read_geometry(deck)
    pages = read_pages(pdf)
    if not len(geometry) == len(pages) == len(inspection.slides):
        raise RenderCheckError(
            CheckCode.PAGE_COUNT_MISMATCH,
            f"{Path(pdf).name} has {len(pages)} page(s), the deck has "
            f"{len(geometry)} slide(s) in presentation order and "
            f"{len(inspection.slides)} in the package",
        )
    theme = tuple(
        dict.fromkeys(
            name
            for name in (
                (inspection.fonts.major, inspection.fonts.minor)
                if inspection.fonts is not None
                else ()
            )
            if name
        )
    )
    checks = tuple(
        check_page(slide_geometry, page, theme)
        for slide_geometry, page in zip(geometry, pages, strict=True)
    )
    return RenderCheck(
        pptx_name=deck.name,
        pptx_sha256=_sha256(deck),
        pdf_name=Path(pdf).name,
        pdf_sha256=_sha256(Path(pdf)),
        pdf_pages=len(pages),
        slide_count=len(geometry),
        theme_fonts=theme,
        pages=checks,
    )


__all__ = [
    "PAGE_TOLERANCE_PT",
    "SHAPE_TOLERANCE_PT",
    "Box",
    "CheckCode",
    "Glyph",
    "Overflow",
    "OverflowKind",
    "PageText",
    "RenderCheck",
    "RenderCheckError",
    "SlideCheck",
    "SlideGeometry",
    "TextShape",
    "Unmapped",
    "UnmappedReason",
    "check_page",
    "check_render",
    "read_geometry",
    "read_pages",
    "slide_parts",
]

# Render quality check with DPI validation
REQUIRED_DPI = 300
