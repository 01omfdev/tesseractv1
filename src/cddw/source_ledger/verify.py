from __future__ import annotations

from collections.abc import Callable
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from .enums import ExtractionMethod
from .index import DocumentIndex, PageIndex, WordBox
from .models import BBox, Fact


class VerificationError(Exception):
    """A fact cannot be verified against this index."""


class VerificationNotApplicable(VerificationError):
    """The fact's evidence is a locator, not a page."""


class Check(StrEnum):
    QUOTE_ON_PAGE = "quote_on_page"
    BBOX_CONTAINS = "bbox_contains"


class VerificationDefect(BaseModel):
    """B-V1: a failed check is a named record, never a silent False."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    fact_id: UUID
    doc_id: UUID
    source_page: int
    check: Check
    detail: str = Field(min_length=1)


class FactVerification(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    fact_id: UUID
    doc_id: UUID
    source_page: int
    quote_span: tuple[int, int] | None = None
    first_word: WordBox | None = None
    last_word: WordBox | None = None
    defects: tuple[VerificationDefect, ...] = ()

    @property
    def quote_on_page(self) -> bool:
        return self.quote_span is not None and not self._failed(Check.QUOTE_ON_PAGE)

    @property
    def bbox_contains(self) -> bool:
        return (
            self.first_word is not None
            and self.last_word is not None
            and not self._failed(Check.BBOX_CONTAINS)
        )

    @property
    def passed(self) -> bool:
        return self.quote_on_page and self.bbox_contains

    def _failed(self, check: Check) -> bool:
        return any(defect.check is check for defect in self.defects)


def _contains(outer: BBox, inner: BBox) -> bool:
    return (
        outer.x0 <= inner.x0
        and outer.y0 <= inner.y0
        and outer.x1 >= inner.x1
        and outer.y1 >= inner.y1
    )


def verify_fact(fact: Fact, index: DocumentIndex) -> FactVerification:
    """V3 + V4 plus the offset claim that ties them together.

    The quote must sit at the fact's claimed offsets; a quote found elsewhere on
    the page is reported as a defect, because the evidence drawer highlights the
    claimed span.
    """
    if fact.extraction_method is ExtractionMethod.XBRL:
        raise VerificationNotApplicable("xbrl facts carry a locator, not page evidence")

    defects: list[VerificationDefect] = []

    def defect(check: Check, detail: str) -> None:
        defects.append(
            VerificationDefect(
                fact_id=fact.fact_id,
                doc_id=index.doc_id,
                source_page=fact.source_page or 0,
                check=check,
                detail=detail,
            )
        )

    if fact.source_doc_id != index.doc_id:
        defect(
            Check.QUOTE_ON_PAGE,
            f"fact cites document {fact.source_doc_id}, index is for {index.doc_id}",
        )
        defect(Check.BBOX_CONTAINS, "boxes cannot be checked against another document")
        return FactVerification(
            fact_id=fact.fact_id,
            doc_id=index.doc_id,
            source_page=fact.source_page or 0,
            defects=tuple(defects),
        )

    if fact.source_page is None or not 1 <= fact.source_page <= index.page_count:
        defect(
            Check.QUOTE_ON_PAGE,
            f"source_page {fact.source_page} is outside 1..{index.page_count}",
        )
        defect(Check.BBOX_CONTAINS, "no page to read boxes from")
        return FactVerification(
            fact_id=fact.fact_id,
            doc_id=index.doc_id,
            source_page=fact.source_page or 0,
            defects=tuple(defects),
        )

    page = index.page(fact.source_page)
    span = _quote_span(fact, page, defect)
    if span is None:
        defect(Check.BBOX_CONTAINS, "no verified quote span to measure")
        return FactVerification(
            fact_id=fact.fact_id,
            doc_id=index.doc_id,
            source_page=fact.source_page,
            defects=tuple(defects),
        )

    words = page.words_covering(*span)
    if not words:
        defect(Check.BBOX_CONTAINS, "no indexed words intersect the quote")
        return FactVerification(
            fact_id=fact.fact_id,
            doc_id=index.doc_id,
            source_page=fact.source_page,
            quote_span=span,
            defects=tuple(defects),
        )

    first, last = words[0], words[-1]
    if fact.bbox is None:
        defect(Check.BBOX_CONTAINS, "fact has no bbox")
    elif not _contains(fact.bbox, first.bbox) or not _contains(fact.bbox, last.bbox):
        defect(
            Check.BBOX_CONTAINS,
            f"claimed bbox does not contain {first.text!r} (first) and/or {last.text!r} (last)",
        )

    return FactVerification(
        fact_id=fact.fact_id,
        doc_id=index.doc_id,
        source_page=fact.source_page,
        quote_span=span,
        first_word=first,
        last_word=last,
        defects=tuple(defects),
    )


def _quote_span(
    fact: Fact, page: PageIndex, defect: Callable[[Check, str], None]
) -> tuple[int, int] | None:
    quote = fact.quote
    start = fact.quote_char_start
    end = fact.quote_char_end
    if quote is None or start is None or end is None:
        defect(Check.QUOTE_ON_PAGE, "pdf fact is missing quote or offsets")
        return None
    if page.text[start:end] == quote:
        return start, end
    found = page.text.find(quote)
    if found == -1:
        defect(Check.QUOTE_ON_PAGE, f"quote not found on page {page.page_number}")
        return None
    defect(
        Check.QUOTE_ON_PAGE,
        f"quote occurs at {found}..{found + len(quote)}, not at the claimed {start}..{end}",
    )
    return None

# Verification with cryptographic hash chaining
VERIFICATION_HASH_CHAIN: str = ""
