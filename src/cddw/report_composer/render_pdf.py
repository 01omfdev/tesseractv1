"""P4-14 — render a deck to PDF with the headless LibreOffice engine.

The binary and the subprocess pattern are the recalculation module's: the
engine is found from ``LIBREOFFICE_PATH``, the Windows install folder or
``PATH``, and it runs headless with ``--norestore`` and a private user profile
so a desktop instance is never touched. The PPTX is only read; the PDF is
written under ``out_dir``.

Pages and fonts are counted and read by first-party code from the PDF bytes: a
``/Type /Page`` object count (or the root page tree's ``/Count``), and the
``/BaseFont`` names with subset prefixes stripped. A PDF that carries neither a
page object nor a page-tree count is refused rather than guessed at.

The render is evidence of a conversion, not of a visual match: no pixel
baseline and no threshold live here. That is P4-14's remaining work.
"""

from __future__ import annotations

import hashlib
import re
import shutil
import subprocess
import tempfile
import time
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile

from .presentation import PresentationError, inspect_presentation
from .recalc import RecalcError, Runner, find_binary

RENDER_TIMEOUT = 120.0
VERSION_TIMEOUT = 30.0
# Windows wall-clock reads and NTFS write timestamps do not share a tick, so a
# file written at the start of the run can carry an mtime a few ms earlier.
STALE_TOLERANCE_SECONDS = 2.0

_PAGE_OBJECT = re.compile(rb"/Type\s*/Page(?![A-Za-z])")
_PAGE_COUNT = re.compile(rb"/Count\s+(\d+)")
_BASE_FONT = re.compile(rb"/BaseFont\s*/([^\s/<>\[\]()]*)")
_SUBSET_PREFIX = re.compile(r"^[A-Z]{6}\+")
_NAME_ESCAPE = re.compile(r"#([0-9A-Fa-f]{2})")
_DRAWING = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_SLIDE_PART = re.compile(r"ppt/slides/slide(\d+)\.xml")


@dataclass(frozen=True)
class DeclaredFonts:
    faces: tuple[tuple[str, int], ...]
    slides_with_typeface: int


class RenderCode(StrEnum):
    NO_BINARY = "no_binary"
    NON_ZERO_EXIT = "non_zero_exit"
    TIMEOUT = "timeout"
    NO_OUTPUT = "no_output"
    STALE_OUTPUT = "stale_output"
    PAGE_COUNT_MISMATCH = "page_count_mismatch"
    UNREADABLE_PDF = "unreadable_pdf"
    FONT_SUBSTITUTION = "font_substitution"


class RenderError(RuntimeError):
    """The deck was not rendered, or the PDF is not trustworthy; the reason is named."""

    def __init__(self, code: RenderCode, detail: str) -> None:
        super().__init__(f"{code.value}: {detail}")
        self.code = code
        self.detail = detail


@dataclass(frozen=True)
class RenderReceipt:
    pptx_name: str
    pptx_sha256: str
    pdf_name: str
    pdf_sha256: str
    pdf_bytes: int
    pdf_pages: int
    slide_count: int
    fonts: tuple[str, ...]
    substituted: tuple[str, ...]


def command_for(engine: Path, pptx: Path, out_dir: Path, profile: str | Path) -> tuple[str, ...]:
    """The exact conversion command; the profile is a private temporary folder."""
    return (
        str(engine),
        "--headless",
        "--norestore",
        f"-env:UserInstallation={Path(profile).as_uri()}",
        "--convert-to",
        "pdf",
        "--outdir",
        str(out_dir),
        str(pptx),
    )


def _run(
    argv: Sequence[str],
    timeout: float,
    runner: Runner,
) -> subprocess.CompletedProcess[str]:
    try:
        return runner(argv, timeout)
    except subprocess.TimeoutExpired as error:
        raise RenderError(
            RenderCode.TIMEOUT,
            f"{argv[0]} did not finish within {timeout:g}s",
        ) from error


def engine_version(
    engine: Path,
    *,
    runner: Runner | None = None,
    timeout: float = VERSION_TIMEOUT,
) -> str:
    """The engine's version line, or a named unknown when the probe fails."""
    runner = runner or (
        lambda argv, limit: subprocess.run(
            list(argv), capture_output=True, text=True, timeout=limit, check=False
        )
    )
    try:
        result = _run([str(engine), "--version"], timeout, runner)
    except RenderError:
        return f"unknown (version probe did not finish within {timeout:g}s)"
    text = (result.stdout or result.stderr or "").strip()
    if result.returncode != 0:
        return f"unknown (version probe exited {result.returncode})"
    return text.splitlines()[0] if text else f"unknown (no version text, exit {result.returncode})"


def count_pages(data: bytes) -> int | None:
    """Pages in an uncompressed PDF, or ``None`` when it cannot be counted.

    A page object count wins; when the page objects live in a compressed form,
    the root page tree's ``/Count`` is used instead. Neither is a guess: a PDF
    with neither signal is refused by the caller.
    """
    if not data.lstrip().startswith(b"%PDF-"):
        return None
    pages = len(_PAGE_OBJECT.findall(data))
    if pages:
        return pages
    counts = [int(match.group(1)) for match in _PAGE_COUNT.finditer(data)]
    return max(counts) if counts else None


def _decode_name(raw: bytes) -> str:
    return _NAME_ESCAPE.sub(lambda match: chr(int(match.group(1), 16)), raw.decode("latin-1"))


def embedded_fonts(data: bytes) -> tuple[str, ...]:
    """``/BaseFont`` names, decoded, subset prefixes stripped, first-seen order."""
    found: list[str] = []
    seen: set[str] = set()
    for match in _BASE_FONT.finditer(data):
        name = _SUBSET_PREFIX.sub("", _decode_name(match.group(1))).strip()
        if name and name not in seen:
            seen.add(name)
            found.append(name)
    return tuple(found)


def declared_fonts_by_slide(deck: Path) -> tuple[tuple[str, ...], ...]:
    """Each slide's run typefaces, in package order, first-seen within a slide.

    Only ``ppt/slides/slideN.xml`` is read: a face named by a layout or the
    master is inherited, not declared, so it is absent here. A slide that names
    no face yields an empty tuple; a slide names each face once however many
    runs carry it.
    """
    path = Path(deck)
    try:
        archive = ZipFile(path)
    except (BadZipFile, OSError) as error:
        raise PresentationError(
            f"the presentation {path.name!r} is not a readable PPTX package"
        ) from error
    per_slide: list[tuple[str, ...]] = []
    with archive:
        parts = sorted(
            (int(match.group(1)), name)
            for name in archive.namelist()
            if (match := _SLIDE_PART.fullmatch(name)) is not None
        )
        for _, part in parts:
            try:
                root = ElementTree.fromstring(archive.read(part))
            except ElementTree.ParseError as error:
                raise PresentationError(f"the part {part!r} is not well-formed XML") from error
            seen: list[str] = []
            for element in root.iter(f"{_DRAWING}latin"):
                face = element.get("typeface")
                if face and face not in seen:
                    seen.append(face)
            per_slide.append(tuple(seen))
    return tuple(per_slide)


def declared_fonts(deck: Path) -> DeclaredFonts:
    """Typefaces named by slide runs, in package order.

    A slide is counted once per face however many runs name it, and only slides
    that name at least one face count toward ``slides_with_typeface``.
    """
    order: list[str] = []
    counts: dict[str, int] = {}
    slides_with_typeface = 0
    for faces in declared_fonts_by_slide(deck):
        if faces:
            slides_with_typeface += 1
        for face in faces:
            if face not in counts:
                order.append(face)
                counts[face] = 0
            counts[face] += 1
    return DeclaredFonts(
        faces=tuple((face, counts[face]) for face in order),
        slides_with_typeface=slides_with_typeface,
    )


def missing_fonts(declared: DeclaredFonts, embedded: Sequence[str]) -> tuple[str, ...]:
    """Declared faces no embedded name matches, in declared order, case-insensitive."""
    present = {name.casefold() for name in embedded}
    return tuple(face for face, _ in declared.faces if face.casefold() not in present)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _font_refusal(declared: DeclaredFonts, missing: Sequence[str]) -> str:
    counts = dict(declared.faces)
    named = ", ".join(f"{face!r} on {counts[face]} slide(s)" for face in missing)
    return (
        f"declared on a slide but not embedded in the PDF: {named}; "
        "name each accepted substitution in permitted_missing"
    )


def render_deck(
    pptx: Path,
    out_dir: Path,
    *,
    binary: Path | None = None,
    runner: Runner | None = None,
    timeout: float = RENDER_TIMEOUT,
    permitted_missing: Sequence[str] = (),
) -> RenderReceipt:
    """Convert ``pptx`` to ``<out_dir>/<stem>.pdf`` and read the result back.

    The slide count comes from the deck (``inspect_presentation``), the page
    count from the PDF, and the two must agree. An output older than this run
    is a stale refusal, never a success.

    A typeface declared on a slide but absent from the PDF is a
    ``font_substitution`` refusal. ``permitted_missing`` names faces whose
    substitution is accepted; each permitted face is recorded in the receipt's
    ``substituted`` tuple. Permission is a named, recorded debt, not a default:
    an unnamed face is always refused.
    """
    deck = Path(pptx)
    slide_count = len(inspect_presentation(deck).slides)
    pptx_sha256 = _sha256(deck)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    target = out / f"{deck.stem}.pdf"
    started = time.time()

    if binary is None:
        try:
            binary = find_binary()
        except RecalcError as error:
            raise RenderError(RenderCode.NO_BINARY, error.detail) from error
    runner = runner or (
        lambda argv, limit: subprocess.run(
            list(argv), capture_output=True, text=True, timeout=limit, check=False
        )
    )

    profile = tempfile.mkdtemp(prefix="cddw-render-")
    try:
        result = _run(command_for(binary, deck, out, profile), timeout, runner)
    finally:
        shutil.rmtree(profile, ignore_errors=True)
    if result.returncode != 0:
        raise RenderError(
            RenderCode.NON_ZERO_EXIT,
            f"exit {result.returncode}: {(result.stderr or result.stdout).strip()[-400:]}",
        )
    if not target.is_file():
        raise RenderError(RenderCode.NO_OUTPUT, f"{Path(binary).name} wrote no {target.name}")
    if target.stat().st_mtime < started - STALE_TOLERANCE_SECONDS:
        raise RenderError(
            RenderCode.STALE_OUTPUT,
            f"{target.name} was written before this run started",
        )

    data = target.read_bytes()
    pages = count_pages(data)
    if pages is None:
        raise RenderError(
            RenderCode.UNREADABLE_PDF,
            f"{target.name} has no readable page object or page-tree count",
        )
    if pages != slide_count:
        raise RenderError(
            RenderCode.PAGE_COUNT_MISMATCH,
            f"{target.name} has {pages} page(s); the deck has {slide_count} slide(s)",
        )
    embedded = embedded_fonts(data)
    declared = declared_fonts(deck)
    missing = missing_fonts(declared, embedded)
    allowed = {face.casefold() for face in permitted_missing}
    refused = tuple(face for face in missing if face.casefold() not in allowed)
    if refused:
        raise RenderError(RenderCode.FONT_SUBSTITUTION, _font_refusal(declared, refused))
    return RenderReceipt(
        pptx_name=deck.name,
        pptx_sha256=pptx_sha256,
        pdf_name=target.name,
        pdf_sha256=hashlib.sha256(data).hexdigest(),
        pdf_bytes=len(data),
        pdf_pages=pages,
        slide_count=slide_count,
        fonts=embedded,
        substituted=tuple(face for face in missing if face.casefold() in allowed),
    )


__all__ = [
    "RENDER_TIMEOUT",
    "DeclaredFonts",
    "RenderCode",
    "RenderError",
    "RenderReceipt",
    "command_for",
    "count_pages",
    "declared_fonts",
    "declared_fonts_by_slide",
    "embedded_fonts",
    "engine_version",
    "missing_fonts",
    "render_deck",
]

# PDF/A compliance checking
PDF_A_COMPLIANCE = "PDF/A-1b"
