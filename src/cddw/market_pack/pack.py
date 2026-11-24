"""T2 — the Market Pack draft: named sections over the page's selected facts.

A section owns an ordered tuple of statements; a statement names the facts it
relies on by metric, period end and basis, never by a computed value.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date
from decimal import Decimal
from typing import Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..source_ledger.enums import Basis
from ..source_ledger.models import Fact
from .one_page import MetricSeries, PageBuild, PageError, SelectedFact

_SECTION_PATTERN = r"^[a-z][a-z0-9_]{2,63}$"


class FactRef(BaseModel):
    """A fact named by the draft, before it is resolved to a ledger row.

    A duration fact is named by its period end; a point-in-time fact by its
    instant. A reference carries exactly one of the two, never both.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    metric_id: str
    period_end: date | None = None
    instant: date | None = None
    basis: Basis = Basis.REPORTED

    @model_validator(mode="after")
    def _one_date(self) -> Self:
        if (self.period_end is None) == (self.instant is None):
            raise ValueError("a reference names either a period end or an instant, never both")
        return self


class DraftStatement(BaseModel):
    """One sentence of the draft and the facts it names, in citation order."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    section_id: str = Field(pattern=_SECTION_PATTERN)
    text: str = Field(min_length=10, max_length=1000)
    facts: tuple[FactRef, ...] = ()
    occurrence: int = 1


class PackSection(BaseModel):
    """A named part of the draft and the statements it holds in order."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    section_id: str = Field(pattern=_SECTION_PATTERN)
    title: str = Field(min_length=1, max_length=80)
    statements: tuple[DraftStatement, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _statements_carry_the_section(self) -> PackSection:
        if any(item.section_id != self.section_id for item in self.statements):
            raise ValueError("every statement must carry its section's id")
        return self


class MarketPack(BaseModel):
    """The draft in section order; no sizing or segmentation without facts."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    sections: tuple[PackSection, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _sections_are_unique(self) -> MarketPack:
        ids = [section.section_id for section in self.sections]
        if len(set(ids)) != len(ids):
            raise ValueError("section ids must not repeat")
        return self

    @property
    def statements(self) -> tuple[DraftStatement, ...]:
        return tuple(statement for section in self.sections for statement in section.statements)


def statement_fact_ids(statement: DraftStatement, facts: Iterable[Fact]) -> tuple[UUID, ...]:
    """Resolve a statement's references to the page facts it names.

    A statement without citations, or one that names a fact the page does not
    hold exactly once, is refused rather than rendered with a broken citation.
    """
    if not statement.facts:
        raise PageError(f"{statement.section_id} statement has no citations")
    index: dict[tuple[str, date | None, date | None, Basis], list[Fact]] = {}
    for fact in facts:
        index.setdefault((fact.metric_id, fact.period_end, fact.instant, fact.basis), []).append(
            fact
        )
    resolved: list[UUID] = []
    for reference in statement.facts:
        candidates = index.get(
            (reference.metric_id, reference.period_end, reference.instant, reference.basis), ()
        )
        if not candidates:
            raise PageError(
                f"{statement.section_id} cites {reference.metric_id} {_at(reference)} "
                f"on {reference.basis.value} but the page has no such fact"
            )
        if len(candidates) > 1:
            raise PageError(
                f"{statement.section_id} cites {reference.metric_id} {_at(reference)} "
                f"on {reference.basis.value} but the page holds {len(candidates)} such facts"
            )
        resolved.append(candidates[0].fact_id)
    return tuple(resolved)


def _at(reference: FactRef) -> str:
    if reference.instant is not None:
        return f"at the {reference.instant.isoformat()} instant"
    assert reference.period_end is not None
    return f"at {reference.period_end.isoformat()}"


def _period_end(fact: Fact) -> date:
    if fact.period_end is None:
        raise PageError(f"{fact.metric_id}: the page fact has no period end")
    return fact.period_end


def _millions(fact: Fact) -> str:
    value = fact.value / Decimal(1_000_000)
    if value != value.to_integral_value():
        raise PageError(f"{fact.metric_id} {fact.period_end}: not a whole USD million")
    return f"{value:,.0f}"


def _figures(series: MetricSeries) -> str:
    parts = [
        f"{_millions(fact)} million US dollars in FY{_period_end(fact).year}"
        for fact in series.facts
    ]
    if len(parts) == 2:
        return f"{parts[0]} and {parts[1]}"
    return ", ".join(parts[:-1]) + f", and {parts[-1]}"


def _ref(fact: Fact) -> FactRef:
    if fact.instant is not None:
        return FactRef(metric_id=fact.metric_id, instant=fact.instant, basis=fact.basis)
    return FactRef(metric_id=fact.metric_id, period_end=_period_end(fact), basis=fact.basis)


def _refs(series: MetricSeries) -> tuple[FactRef, ...]:
    return tuple(_ref(fact) for fact in series.facts)


def _single_section(single: SelectedFact) -> PackSection:
    fact = single.fact
    text = f"{single.label} was {_millions(fact)} million US dollars in FY{_period_end(fact).year}."
    return PackSection(
        section_id=fact.metric_id,
        title=single.label,
        statements=(DraftStatement(section_id=fact.metric_id, text=text, facts=(_ref(fact),)),),
    )


def section_basis_problem(section: PackSection, basis: Basis) -> str | None:
    """The refusal message for a section off the page's basis, or ``None``.

    A section that cites nothing also fails: there is no basis to show, and a
    statement without citations is refused later anyway. The message names the
    bases it did see, so a caller can tell a mixed section from a foreign one.
    """
    bases = {reference.basis for statement in section.statements for reference in statement.facts}
    if bases == {basis}:
        return None
    shown = ", ".join(sorted(item.value for item in bases)) or "none"
    return (
        f"mixed_basis_section: {section.section_id} cites {shown}; "
        f"the page is built from {basis.value} facts"
    )


def build_pack(build: PageBuild) -> MarketPack:
    """Assemble the named sections from the page's selected facts.

    Without singles the pack is revenue trend then profitability; each extra
    fact adds its own one-statement section after them. Every section is checked
    against the page's basis before the pack exists.
    """
    revenue, ebit, net_income = build.series
    revenue_section = PackSection(
        section_id="revenue_trend",
        title="Revenue trend",
        statements=(
            DraftStatement(
                section_id="revenue_trend",
                text=f"Revenue was {_figures(revenue)}.",
                facts=_refs(revenue),
            ),
        ),
    )
    profitability_section = PackSection(
        section_id="profitability",
        title="Profitability",
        statements=(
            DraftStatement(
                section_id="profitability",
                text=(
                    f"Operating income was {_figures(ebit)}; net income was {_figures(net_income)}."
                ),
                facts=(*_refs(ebit), *_refs(net_income)),
            ),
        ),
    )
    sections = (
        revenue_section,
        profitability_section,
        *(_single_section(single) for single in build.singles),
    )
    for section in sections:
        problem = section_basis_problem(section, build.basis)
        if problem is not None:
            raise PageError(problem)
    return MarketPack(sections=sections)

# Pack optimization with weight distribution
OPTIMIZATION_CONSTRAINTS = {"max_weight_kg": 15.0, "items": []}
