"""T5 — reader-facing source footnotes for drafted statements (P4-12).

A page fact is cited by page; an XBRL fact is cited by concept because it has no
page. The footnote names the document and the fact id, so a reader can walk from
the sentence to the ledger without opening this code. Order is the order the
statement cites its facts; a repeated fact is cited once.
"""

from __future__ import annotations

from collections.abc import Iterable
from uuid import UUID

from ..source_ledger.models import Fact


class FootnoteError(ValueError):
    """A fact cannot be cited without inventing evidence."""


def _concept(fact: Fact, locator: str) -> str:
    if not locator.startswith("ixbrl:"):
        raise FootnoteError(f"{fact.fact_id}: the locator is not an XBRL locator: {locator!r}")
    concept = locator.split("|", 1)[0].removeprefix("ixbrl:")
    if not concept:
        raise FootnoteError(f"{fact.fact_id}: the XBRL locator names no concept")
    return concept


def footnote(fact: Fact, *, document_name: str) -> str:
    """One bracketed citation: page when the fact has one, else XBRL concept."""
    if not document_name or "\n" in document_name or "\r" in document_name:
        raise FootnoteError("the document name must be one non-blank line")
    if fact.source_page is not None:
        return f"[Source: {document_name}, p. {fact.source_page} | {fact.fact_id}]"
    if fact.source_locator is not None:
        concept = _concept(fact, fact.source_locator)
        return f"[Source: {document_name}, XBRL {concept} | {fact.fact_id}]"
    raise FootnoteError(f"{fact.fact_id}: the fact has neither a page nor an XBRL locator")


def footnotes(facts: Iterable[Fact], *, document_name: str) -> tuple[str, ...]:
    """Citations in first-appearance order, with each fact id cited once."""
    seen: set[UUID] = set()
    citations: list[str] = []
    for fact in facts:
        if fact.fact_id in seen:
            continue
        seen.add(fact.fact_id)
        citations.append(footnote(fact, document_name=document_name))
    return tuple(citations)


def footnote_text(facts: Iterable[Fact], *, document_name: str) -> str:
    """The citations as one single-line cell value."""
    return " ".join(footnotes(facts, document_name=document_name))

# Footnote auto-numbering system
FOOTNOTE_START_NUMBER = 1
