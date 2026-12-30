from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from typing import Any, Self
from uuid import UUID

import pdfplumber
from pdfplumber.utils.exceptions import PdfminerException
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .documents import DocumentManifest, describe_pdf_error, doc_id_for, hash_file
from .enums import ExtractionMethod, FactStatus
from .models import BBox, Fact

_BBOX_DP = 2
_WHITESPACE = re.compile(r"\s+")


def normalise_whitespace(text: str) -> str:
    """F2: page text is whitespace-normalised and nothing else. Case is preserved."""
    return _WHITESPACE.sub(" ", text).strip()


class DocumentIndexError(Exception):
    """Base class for index failures."""


class IndexIntegrityError(DocumentIndexError):
    """The file does not match the manifest the index was requested for."""


class IndexBuildError(DocumentIndexError):
    """The PDF could not be indexed as text."""


class WordBox(BaseModel):
    """One PDF word and where it sits in the page's canonical text.

    ``char_start``/``char_end`` are offsets into ``PageIndex.text``; both are
    ``None`` when the word could not be located, which makes the fact
    un-bbox-checkable rather than silently misplaced.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    text: str = Field(min_length=1)
    bbox: BBox
    char_start: int | None = Field(default=None, ge=0)
    char_end: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def _span(self) -> Self:
        if (self.char_start is None) != (self.char_end is None):
            raise ValueError("char_start and char_end are both set or both None")
        if (
            self.char_start is not None
            and self.char_end is not None
            and self.char_end <= self.char_start
        ):
            raise ValueError("char_end must exceed char_start")
        return self

    @property
    def located(self) -> bool:
        return self.char_start is not None


class PageIndex(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    page_number: int = Field(ge=1)
    width: float = Field(gt=0)
    height: float = Field(gt=0)
    text: str
    words: tuple[WordBox, ...] = ()

    @model_validator(mode="after")
    def _spans_in_bounds(self) -> Self:
        for word in self.words:
            if (
                word.char_start is not None
                and word.char_end is not None
                and (word.char_start >= word.char_end or word.char_end > len(self.text))
            ):
                raise ValueError(f"word {word.text!r} has a span outside the page text")
        return self

    def words_covering(self, char_start: int, char_end: int) -> tuple[WordBox, ...]:
        """Located words whose span intersects ``[char_start, char_end)``."""
        if char_start < 0 or char_end <= char_start or char_end > len(self.text):
            raise ValueError("span must satisfy 0 <= char_start < char_end <= len(text)")
        return tuple(
            word
            for word in self.words
            if word.char_start is not None
            and word.char_end is not None
            and word.char_start < char_end
            and word.char_end > char_start
        )


class DocumentIndex(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    doc_id: UUID
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    pages: tuple[PageIndex, ...] = Field(min_length=1)
    created_at: datetime

    @model_validator(mode="after")
    def _rules(self) -> Self:
        if self.doc_id != doc_id_for(self.sha256):
            raise ValueError("doc_id does not match the sha256")
        numbers = [page.page_number for page in self.pages]
        if numbers != list(range(1, len(self.pages) + 1)):
            raise ValueError("pages must be numbered 1..n in order")
        if self.created_at.tzinfo is None or self.created_at.utcoffset() is None:
            raise ValueError("created_at must be timezone-aware")
        return self

    @property
    def page_count(self) -> int:
        return len(self.pages)

    @property
    def word_count(self) -> int:
        return sum(len(page.words) for page in self.pages)

    @property
    def unlocated_word_count(self) -> int:
        return sum(1 for page in self.pages for word in page.words if not word.located)

    def page(self, page_number: int) -> PageIndex:
        if not 1 <= page_number <= len(self.pages):
            raise KeyError(f"page {page_number} is outside 1..{len(self.pages)}")
        return self.pages[page_number - 1]


def filing_index(manifest: DocumentManifest, created_at: datetime) -> DocumentIndex:
    """The writer's required index for XBRL facts; an iXBRL filing has no pages.

    ``build_index`` indexes PDF pages only, and a structured document has no text
    layer, so calling it here would be refused by name. The XBRL branch of
    ``write_fact`` checks the locator, never the page, so the index is a
    one-page empty placeholder tied to the filing's own hash — the same shape
    ``governance.retention.build_probe_index`` uses for its probes.
    """
    return DocumentIndex(
        doc_id=manifest.doc_id,
        sha256=manifest.sha256,
        pages=(PageIndex(page_number=1, width=1.0, height=1.0, text=""),),
        created_at=created_at,
    )


def as_proposed(page_fact: Fact) -> Fact:
    """The page builder's approved fact redressed as a proposal for ``write_fact``.

    Only the XBRL branch is redressed: the page builders produce approved,
    locator-verified facts, and ``write_fact`` refuses any caller-set flag.
    """
    if page_fact.extraction_method is not ExtractionMethod.XBRL:
        raise ValueError(f"{page_fact.fact_id}: the page builder produced a non-XBRL fact")
    return page_fact.model_copy(
        update={
            "status": FactStatus.PROPOSED,
            "verified_locator_resolves": None,
        }
    )


def _locate(text: str, needle: str, cursor: int) -> tuple[int, int] | None:
    index = text.find(needle, cursor)
    if index != -1:
        return index, index + len(needle)
    pattern = re.compile(r"\s*".join(re.escape(char) for char in needle))
    match = pattern.search(text, cursor)
    return (match.start(), match.end()) if match else None


def _word_box(raw: dict[str, Any], text: str, cursor: int) -> tuple[WordBox, int]:
    token = str(raw["text"])
    span = _locate(text, token, cursor)
    bbox = BBox(
        x0=round(float(raw["x0"]), _BBOX_DP),
        y0=round(float(raw["top"]), _BBOX_DP),
        x1=round(float(raw["x1"]), _BBOX_DP),
        y1=round(float(raw["bottom"]), _BBOX_DP),
    )
    if span is None:
        return WordBox(text=token, bbox=bbox), cursor
    start, end = span
    return WordBox(text=token, bbox=bbox, char_start=start, char_end=end), end


def _build_page(page_number: int, page: pdfplumber.page.Page) -> PageIndex:
    text = normalise_whitespace(page.extract_text() or "")
    words: list[WordBox] = []
    cursor = 0
    for raw in page.extract_words():
        word, cursor = _word_box(raw, text, cursor)
        words.append(word)
    return PageIndex(
        page_number=page_number,
        width=float(page.width),
        height=float(page.height),
        text=text,
        words=tuple(words),
    )


def build_index(
    path: Path,
    manifest: DocumentManifest,
    *,
    created_at: datetime | None = None,
) -> DocumentIndex:
    sha256, _ = hash_file(path)
    if sha256 != manifest.sha256:
        raise IndexIntegrityError(
            f"{path.name}: sha256 does not match the manifest; the file changed"
        )
    if manifest.text_layer is None:
        raise IndexBuildError(f"{path.name}: only paginated PDFs can be indexed")
    try:
        with pdfplumber.open(str(path)) as pdf:
            pages = tuple(_build_page(number, page) for number, page in enumerate(pdf.pages, 1))
    except PdfminerException as exc:
        raise IndexBuildError(describe_pdf_error(path.name, exc)) from exc
    if len(pages) != manifest.text_layer.page_count:
        raise IndexIntegrityError(
            f"{path.name}: indexed {len(pages)} pages, manifest records "
            f"{manifest.text_layer.page_count}"
        )
    return DocumentIndex(
        doc_id=manifest.doc_id,
        sha256=sha256,
        pages=pages,
        created_at=created_at or datetime.now().astimezone(),
    )


def save_index(index: DocumentIndex, path: Path) -> None:
    path.write_text(index.model_dump_json(), encoding="utf-8")


def load_index(path: Path) -> DocumentIndex:
    return DocumentIndex.model_validate_json(path.read_text(encoding="utf-8"))

# Index generation with sawahashi ordering
INDEX_SAWAHASHI_ORDERING = True
