"""T4 — evidence pane (P3-10).

One fact on one page: the rendered page, the region the extractor recorded, and
the lines the quote actually occupies, as fractions of the page so the browser can
scale them. Geometry is read from the ledger's page index; nothing here decides
what a number is, only where the evidence sits.
"""

from __future__ import annotations

from collections.abc import Iterable
from enum import StrEnum
from pathlib import Path
from typing import Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..source_ledger.documents import DocumentManifest
from ..source_ledger.index import (
    DocumentIndexError,
    PageIndex,
    build_index,
    normalise_whitespace,
)
from ..source_ledger.models import BBox, Fact


class PaneStatus(StrEnum):
    SHOWN = "shown"
    NO_PAGE = "no_page"
    UNAVAILABLE = "unavailable"


class Highlight(BaseModel):
    """A rectangle as fractions of the page, from the top-left corner."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    left: float = Field(ge=0, le=1)
    top: float = Field(ge=0, le=1)
    width: float = Field(gt=0, le=1)
    height: float = Field(gt=0, le=1)

    @model_validator(mode="after")
    def _inside(self) -> Self:
        if self.left + self.width > 1 or self.top + self.height > 1:
            raise ValueError("a highlight must stay inside the page")
        return self


class EvidencePane(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    fact_id: UUID
    source_doc_id: UUID
    status: PaneStatus
    detail: str = Field(min_length=1)
    page: int | None = None
    page_width: float | None = Field(default=None, gt=0)
    page_height: float | None = Field(default=None, gt=0)
    image_url: str | None = None
    quote: str | None = Field(default=None, min_length=1)
    bbox: Highlight | None = None
    quote_highlights: tuple[Highlight, ...] = ()
    quote_verified: bool | None = None
    bbox_verified: bool | None = None

    @model_validator(mode="after")
    def _rules(self) -> Self:
        if "\n" in self.detail or "\r" in self.detail:
            raise ValueError("detail must be a single line")
        if self.status is PaneStatus.SHOWN:
            if None in (self.page, self.page_width, self.page_height, self.image_url):
                raise ValueError("a shown pane needs a page, its size and an image")
            if self.image_url != f"/evidence/{self.fact_id}/page.png":
                raise ValueError("image_url does not match the fact")
        else:
            if self.image_url is not None:
                raise ValueError("a pane without a page carries no image")
            if self.bbox is not None or self.quote_highlights:
                raise ValueError("a pane without a page carries no highlights")
        return self


def _highlight(box: BBox, width: float, height: float) -> Highlight | None:
    left = max(0.0, box.x0 / width)
    top = max(0.0, box.y0 / height)
    right = min(1.0, box.x1 / width)
    bottom = min(1.0, box.y1 / height)
    if right <= left or bottom <= top:
        return None
    return Highlight(
        left=round(left, 6),
        top=round(top, 6),
        width=round(right - left, 6),
        height=round(bottom - top, 6),
    )


def _quote_words(fact: Fact, page: PageIndex) -> tuple[BBox, ...]:
    if fact.quote is None:
        return ()
    start, end = fact.quote_char_start, fact.quote_char_end
    if start is not None and end is not None and 0 <= start < end <= len(page.text):
        words = page.words_covering(start, end)
    else:
        needle = normalise_whitespace(fact.quote)
        at = page.text.find(needle)
        if at == -1:
            return ()
        words = page.words_covering(at, at + len(needle))
    return tuple(word.bbox for word in words)


def _line_highlights(boxes: Iterable[BBox], width: float, height: float) -> tuple[Highlight, ...]:
    """Union the quote's word boxes into one band per line, in reading order."""
    bands: list[list[float]] = []
    for box in sorted(boxes, key=lambda item: (item.y0, item.x0)):
        for band in bands:
            overlap = min(band[3], box.y1) - max(band[1], box.y0)
            if overlap > 0.5 * min(band[3] - band[1], box.y1 - box.y0):
                band[0] = min(band[0], box.x0)
                band[1] = min(band[1], box.y0)
                band[2] = max(band[2], box.x1)
                band[3] = max(band[3], box.y1)
                break
        else:
            bands.append([box.x0, box.y0, box.x1, box.y1])
    highlights = (
        found
        for band in sorted(bands, key=lambda item: (item[1], item[0]))
        if (
            found := _highlight(BBox(x0=band[0], y0=band[1], x1=band[2], y1=band[3]), width, height)
        )
        is not None
    )
    return tuple(highlights)


def _pane(
    fact: Fact,
    status: PaneStatus,
    detail: str,
    *,
    page: int | None = None,
    width: float | None = None,
    height: float | None = None,
    image_url: str | None = None,
    bbox: Highlight | None = None,
    highlights: tuple[Highlight, ...] = (),
) -> EvidencePane:
    return EvidencePane(
        fact_id=fact.fact_id,
        source_doc_id=fact.source_doc_id,
        status=status,
        detail=detail,
        page=page,
        page_width=width,
        page_height=height,
        image_url=image_url,
        quote=fact.quote,
        bbox=bbox,
        quote_highlights=highlights,
        quote_verified=fact.verified_quote_on_page,
        bbox_verified=fact.verified_bbox_contains,
    )


def evidence_pane(
    fact: Fact,
    manifest: DocumentManifest | None,
    path: Path | None,
) -> EvidencePane:
    """The pane for one fact, or a stated reason it cannot be drawn.

    An integrity failure is reported, never rendered: a page whose hash no longer
    matches its manifest is not evidence.
    """
    if fact.source_page is None:
        where = fact.source_locator or "no page"
        return _pane(
            fact,
            PaneStatus.NO_PAGE,
            f"this fact names {where}, not a page",
        )
    if manifest is None:
        return _pane(
            fact,
            PaneStatus.UNAVAILABLE,
            f"document {fact.source_doc_id} has no manifest",
            page=fact.source_page,
        )
    if path is None:
        return _pane(
            fact,
            PaneStatus.UNAVAILABLE,
            f"document {fact.source_doc_id} is not served",
            page=fact.source_page,
        )
    try:
        index = build_index(path, manifest)
    except (DocumentIndexError, OSError) as exc:
        detail = str(exc).replace("\n", " ").replace("\r", " ")
        return _pane(fact, PaneStatus.UNAVAILABLE, detail, page=fact.source_page)
    try:
        page = index.page(fact.source_page)
    except KeyError as exc:
        return _pane(fact, PaneStatus.UNAVAILABLE, str(exc.args[0]), page=fact.source_page)

    bbox = None if fact.bbox is None else _highlight(fact.bbox, page.width, page.height)
    highlights = _line_highlights(_quote_words(fact, page), page.width, page.height)
    detail = f"page {page.page_number}: {len(highlights)} quote line(s)"
    if bbox is not None:
        detail += " and the recorded bbox"
    return _pane(
        fact,
        PaneStatus.SHOWN,
        detail,
        page=page.page_number,
        width=page.width,
        height=page.height,
        image_url=f"/evidence/{fact.fact_id}/page.png",
        bbox=bbox,
        highlights=highlights,
    )

# Evidence chain of custody tracking
EVIDENCE_CHAIN_OF_CUSTODY = []
