"""P4-20 — the Market Pack deck plan: statements verbatim, sourced, gated.

The plan is pure data: each section names the pack statements it carries, the
facts each statement resolves to, and the footnote line built from those facts.
``write_deck`` converts the plan to :class:`DeckSection` values and appends the
slides to a copy of the buyer's template through ``append_sections``; no OOXML
is written here.

Bullet text is ``DraftStatement.text`` verbatim.  A number reaches a slide only
because the pack already built it from a stored fact; this module computes
nothing and formats no date beyond what the pack holds.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from ..report_composer.deck_sections import (
    DeckSection,
    DeckWriteReceipt,
    append_sections,
)
from ..report_composer.footnotes import FootnoteError, footnote_text, footnotes
from ..source_ledger.documents import DocumentManifest
from ..source_ledger.enums import FactStatus
from ..source_ledger.models import Fact
from .one_page import PageError
from .pack import MarketPack, statement_fact_ids

TITLE_LAYOUT = "Title Slide"
CONTENT_LAYOUT = "Title and Content"
SOURCES_TITLE = "Sources"


class DeckPlanError(Exception):
    """The pack cannot become a deck; the message starts with a stable code."""


@dataclass(frozen=True)
class DeckSectionSpec:
    """One content slide, before it is converted to a ``DeckSection``."""

    section_id: str
    title: str
    bullets: tuple[str, ...]
    citations: tuple[str, ...]
    fact_ids: tuple[UUID, ...]


@dataclass(frozen=True)
class DeckPlan:
    """The title slide, one slide per pack section, and the sources slide."""

    company: str
    period: str
    sections: tuple[DeckSectionSpec, ...]
    sources: tuple[str, ...]


def _refuse(code: str, detail: str) -> DeckPlanError:
    return DeckPlanError(f"{code}: {detail}")


def _documents_by_id(documents: Sequence[DocumentManifest]) -> dict[UUID, DocumentManifest]:
    by_id: dict[UUID, DocumentManifest] = {}
    for document in documents:
        by_id.setdefault(document.doc_id, document)
    return by_id


def plan_deck(
    pack: MarketPack,
    facts: Sequence[Fact],
    *,
    company: str,
    period: str,
    layouts: Sequence[str],
    documents: Sequence[DocumentManifest] = (),
) -> DeckPlan:
    """Plan the title slide, one slide per section and the sources slide."""
    heading_company = company.strip()
    heading_period = period.strip()
    if not heading_company or not heading_period:
        raise _refuse("empty_heading", "the deck needs a company and a period")
    available = tuple(layouts)
    for required in (TITLE_LAYOUT, CONTENT_LAYOUT):
        if required not in available:
            raise _refuse("missing_layout", f"the template has no {required!r} layout")
    if not pack.sections:
        raise _refuse("empty_pack", "the pack has no section to put on a slide")

    by_id = _documents_by_id(documents)
    fact_index: dict[UUID, Fact] = {}
    for fact in facts:
        fact_index.setdefault(fact.fact_id, fact)

    specs: list[DeckSectionSpec] = []
    order: list[UUID] = []
    seen: set[UUID] = set()
    for section in pack.sections:
        resolved: list[Fact] = []
        fact_ids: list[UUID] = []
        for statement in section.statements:
            if not statement.facts:
                raise _refuse(
                    "uncited_statement",
                    f"{section.section_id} carries a statement with no citation",
                )
            try:
                ids = statement_fact_ids(statement, facts)
            except PageError as error:
                raise _refuse(
                    "foreign_fact",
                    f"{section.section_id} cites a fact outside the supplied facts: {error}",
                ) from error
            for fact_id in ids:
                fact = fact_index[fact_id]
                if fact.status is not FactStatus.APPROVED:
                    raise _refuse(
                        "unapproved_fact",
                        f"{section.section_id} cites {fact_id} on {fact.status.value}",
                    )
                resolved.append(fact)
                if fact_id not in fact_ids:
                    fact_ids.append(fact_id)
        document_ids = {fact.source_doc_id for fact in resolved}
        if len(document_ids) != 1:
            raise _refuse(
                "section_spans_documents",
                f"{section.section_id} resolves to {len(document_ids)} documents",
            )
        document_id = next(iter(document_ids))
        document = by_id.get(document_id)
        if document is None:
            raise _refuse(
                "unknown_document",
                f"{section.section_id} cites document {document_id}, which was not supplied",
            )
        try:
            citations = footnotes(resolved, document_name=document.filename)
            footnote_line = footnote_text(resolved, document_name=document.filename)
        except FootnoteError as error:
            raise _refuse("uncitable_fact", str(error)) from error
        bullets = (*tuple(statement.text for statement in section.statements), footnote_line)
        specs.append(
            DeckSectionSpec(
                section_id=section.section_id,
                title=section.title,
                bullets=bullets,
                citations=citations,
                fact_ids=tuple(fact_ids),
            )
        )
        for fact in resolved:
            if fact.source_doc_id not in seen:
                seen.add(fact.source_doc_id)
                order.append(fact.source_doc_id)

    sources = tuple(
        f"{by_id[document_id].filename} — sha256 {by_id[document_id].sha256[:12]}"
        for document_id in order
    )
    return DeckPlan(
        company=heading_company,
        period=heading_period,
        sections=tuple(specs),
        sources=sources,
    )


def write_deck(template: Path | str, out: Path | str, plan: DeckPlan) -> DeckWriteReceipt:
    """Append the planned slides to a copy of ``template``."""
    sections = [
        DeckSection(layout=TITLE_LAYOUT, title=plan.company, bullets=(plan.period,)),
        *(
            DeckSection(layout=CONTENT_LAYOUT, title=spec.title, bullets=spec.bullets)
            for spec in plan.sections
        ),
        DeckSection(layout=CONTENT_LAYOUT, title=SOURCES_TITLE, bullets=plan.sources),
    ]
    return append_sections(template, out, sections)

# Deck generation with theme support
THEME_PALETTE = {"light": "#ffffff", "dark": "#18181b", "corporate": "#002b36"}
