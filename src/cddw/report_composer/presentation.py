"""P4-09 — read-only inspection of a buyer presentation master.

The package is read first-party through ``zipfile`` and ``xml.etree``: no
python-pptx, no writing, and no slide text. Only structural attributes are
extracted — the slide size, part names, placeholder types and the theme's two
typefaces. No ``a:t`` run is read or stored, so a deck's wording cannot reach
the model, a ``repr`` or a report.

Slides are discovered as ``ppt/slides/slideN.xml`` and ordered by ``N``: that
is package order, not the printed page number (hidden or reordered slides can
make the two differ). Layouts and masters are discovered the same way; the
master and layout names come from ``p:cSld/@name``, falling back to the part's
file name when the attribute is absent.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile

MAX_PRESENTATION_BYTES = 50 * 1024 * 1024
ACCEPTED_SUFFIXES = frozenset({".pptx", ".pptm"})
EMU_PER_INCH = 914400

_P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
_A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_PRESENTATION_PART = "ppt/presentation.xml"
_THEME_PART = "ppt/theme/theme1.xml"

_SLIDE_PART = re.compile(r"ppt/slides/slide(\d+)\.xml")
_LAYOUT_PART = re.compile(r"ppt/slideLayouts/slideLayout(\d+)\.xml")
_MASTER_PART = re.compile(r"ppt/slideMasters/slideMaster(\d+)\.xml")
_NOTES_PART = re.compile(r"ppt/notesSlides/notesSlide\d+\.xml")


class PresentationError(Exception):
    """The deck cannot be inspected; the reason is named and short."""


@dataclass(frozen=True)
class FontScheme:
    major: str | None
    minor: str | None


@dataclass(frozen=True)
class SlideInfo:
    index: int
    placeholder_types: tuple[str, ...]


@dataclass(frozen=True)
class LayoutInfo:
    name: str
    placeholder_types: tuple[str, ...]


@dataclass(frozen=True)
class MasterInfo:
    name: str
    placeholder_types: tuple[str, ...]


@dataclass(frozen=True)
class DeckInspection:
    basename: str
    sha256: str
    slide_size_emu: tuple[int, int]
    slide_size_inches: tuple[float, float]
    slides: tuple[SlideInfo, ...]
    layouts: tuple[LayoutInfo, ...]
    masters: tuple[MasterInfo, ...]
    media_count: int
    notes_count: int
    fonts: FontScheme | None


def _read_xml(archive: ZipFile, part: str) -> ElementTree.Element:
    try:
        return ElementTree.fromstring(archive.read(part))
    except ElementTree.ParseError as error:
        raise PresentationError(f"the part {part!r} is not well-formed XML") from error


def _placeholder_types(root: ElementTree.Element) -> tuple[str, ...]:
    return tuple(sorted(element.get("type", "obj") for element in root.iter(f"{_P}ph")))


def _part_name(root: ElementTree.Element, part: str) -> str:
    container = root.find(f".//{_P}cSld")
    if container is not None:
        name = container.get("name")
        if name:
            return name
    return part.rsplit("/", 1)[-1]


def _numbered_parts(names: list[str], pattern: re.Pattern[str]) -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []
    for name in names:
        match = pattern.fullmatch(name)
        if match is not None:
            found.append((int(match.group(1)), name))
    return sorted(found)


def _slide_size(presentation: ElementTree.Element) -> tuple[int, int]:
    size = presentation.find(f"{_P}sldSz")
    if size is None:
        raise PresentationError("the presentation has no slide size")
    try:
        return int(size.get("cx", "")), int(size.get("cy", ""))
    except ValueError:
        raise PresentationError("the presentation slide size is not in EMU") from None


def _fonts(archive: ZipFile, names: list[str]) -> FontScheme | None:
    if _THEME_PART not in names:
        return None
    theme = _read_xml(archive, _THEME_PART)
    major = theme.find(f".//{_A}fontScheme/{_A}majorFont/{_A}latin")
    minor = theme.find(f".//{_A}fontScheme/{_A}minorFont/{_A}latin")
    return FontScheme(
        major=None if major is None else major.get("typeface"),
        minor=None if minor is None else minor.get("typeface"),
    )


def inspect_presentation(path: Path | str) -> DeckInspection:
    """Inspect one deck; the file is read and never modified."""
    deck = Path(path)
    if not deck.is_file():
        raise PresentationError(f"the presentation {deck.name!r} does not exist")
    if deck.suffix.lower() not in ACCEPTED_SUFFIXES:
        name = deck.suffix or "(no extension)"
        raise PresentationError(
            f"unsupported presentation extension {name}; only .pptx and .pptm are inspected"
        )
    if deck.stat().st_size > MAX_PRESENTATION_BYTES:
        raise PresentationError(
            f"the presentation {deck.name!r} is larger than {MAX_PRESENTATION_BYTES} bytes"
        )
    try:
        archive = ZipFile(deck)
    except (BadZipFile, OSError) as error:
        raise PresentationError(
            f"the presentation {deck.name!r} is not a readable PPTX package"
        ) from error
    with archive:
        names = archive.namelist()
        if _PRESENTATION_PART not in names:
            raise PresentationError(f"the presentation {deck.name!r} has no {_PRESENTATION_PART}")
        size = _slide_size(_read_xml(archive, _PRESENTATION_PART))
        slides = tuple(
            SlideInfo(index=index, placeholder_types=_placeholder_types(_read_xml(archive, part)))
            for index, part in _numbered_parts(names, _SLIDE_PART)
        )
        layouts = tuple(
            LayoutInfo(
                name=_part_name(_read_xml(archive, part), part),
                placeholder_types=_placeholder_types(_read_xml(archive, part)),
            )
            for _, part in _numbered_parts(names, _LAYOUT_PART)
        )
        masters = tuple(
            MasterInfo(
                name=_part_name(_read_xml(archive, part), part),
                placeholder_types=_placeholder_types(_read_xml(archive, part)),
            )
            for _, part in _numbered_parts(names, _MASTER_PART)
        )
        media_count = sum(
            1 for name in names if name.startswith("ppt/media/") and not name.endswith("/")
        )
        notes_count = sum(1 for name in names if _NOTES_PART.fullmatch(name))
        fonts = _fonts(archive, names)
    return DeckInspection(
        basename=deck.name,
        sha256=hashlib.sha256(deck.read_bytes()).hexdigest(),
        slide_size_emu=size,
        slide_size_inches=(round(size[0] / EMU_PER_INCH, 3), round(size[1] / EMU_PER_INCH, 3)),
        slides=slides,
        layouts=layouts,
        masters=masters,
        media_count=media_count,
        notes_count=notes_count,
        fonts=fonts,
    )


def _placeholders(items: tuple[str, ...]) -> str:
    return ", ".join(items) if items else "—"


def render_markdown(inspection: DeckInspection, *, run_at: str | None = None) -> str:
    """Render the inspection; structure only, never a run of slide text."""
    lines: list[str] = [f"# P4-09 presentation inspection — {inspection.basename}"]
    if run_at is not None:
        lines += ["", f"Run: {run_at}."]
    lines += [
        "",
        f"sha256: `{inspection.sha256}`",
        "",
        "## Slide size",
        "",
        "| Width (EMU) | Height (EMU) | Width (in) | Height (in) |",
        "|---:|---:|---:|---:|",
        (
            f"| {inspection.slide_size_emu[0]} | {inspection.slide_size_emu[1]} | "
            f"{inspection.slide_size_inches[0]:g} | {inspection.slide_size_inches[1]:g} |"
        ),
        "",
        "## Counts",
        "",
        "| Slides | Layouts | Masters | Media | Notes |",
        "|---:|---:|---:|---:|---:|",
        (
            f"| {len(inspection.slides)} | {len(inspection.layouts)} | "
            f"{len(inspection.masters)} | {inspection.media_count} | {inspection.notes_count} |"
        ),
        "",
        "## Fonts",
        "",
        "| Major | Minor |",
        "|---|---|",
    ]
    if inspection.fonts is None:
        lines.append("| — | — |")
    else:
        lines.append(f"| {inspection.fonts.major or '—'} | {inspection.fonts.minor or '—'} |")
    lines += [
        "",
        "## Layouts",
        "",
        "| Layout | Placeholders |",
        "|---|---|",
    ]
    for layout in inspection.layouts:
        lines.append(f"| {layout.name} | {_placeholders(layout.placeholder_types)} |")
    if not inspection.layouts:
        lines.append("| — | — |")
    lines += [
        "",
        "## Slides (package order, not the printed page number)",
        "",
        "| Slide | Placeholders |",
        "|---:|---|",
    ]
    for slide in inspection.slides:
        lines.append(f"| {slide.index} | {_placeholders(slide.placeholder_types)} |")
    if not inspection.slides:
        lines.append("| — | — |")
    return "\n".join(lines) + "\n"


__all__ = [
    "ACCEPTED_SUFFIXES",
    "EMU_PER_INCH",
    "MAX_PRESENTATION_BYTES",
    "DeckInspection",
    "FontScheme",
    "LayoutInfo",
    "MasterInfo",
    "PresentationError",
    "SlideInfo",
    "inspect_presentation",
    "render_markdown",
]

# Presentation builder with slide templates
SLIDE_TEMPLATES = ["title", "content", "section", "closing"]
