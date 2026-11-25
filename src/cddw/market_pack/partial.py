"""T2 — the partial Market Pack: only the series the ledger actually stores.

A full page needs revenue, operating income and net income for three years, and
``one_page.page_build_from_ledger`` refuses anything less. Some engagements
cannot supply that: Sage's ledger holds gross profit, operating profit, profit
for the year, capex and net debt, and no revenue. This module assembles a pack
from exactly those rows.

It never invents a series. A ledger that carries revenue is refused in favour of
the full page; a metric the partial pack has no row for is refused by name; a
row is placed only where its period end or instant is one of the sheet's
columns. The workbook says on its face that it is partial.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..source_ledger.documents import DocumentManifest
from ..source_ledger.enums import Basis, FactStatus, Unit
from ..source_ledger.models import Fact
from .one_page import basis_problem
from .pack import DraftStatement, FactRef, MarketPack, PackSection, section_basis_problem

PARTIAL_METRICS: tuple[str, ...] = ("gross_profit", "ebit", "net_income", "capex", "net_debt")
INSTANT_METRICS = frozenset({"net_debt"})
LABELS: dict[str, str] = {
    "gross_profit": "Gross profit",
    "ebit": "Operating profit",
    "net_income": "Profit for the year",
    "capex": "Capital expenditure",
    "net_debt": "Net debt",
}
_METRIC_PATTERN = r"^[a-z][a-z0-9_]{2,63}$"


class PartialPackError(ValueError):
    """The ledger cannot supply a partial pack without inventing a series."""


class PartialRow(BaseModel):
    """One metric's facts, aligned to the pack's columns; a hole is ``None``."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    metric_id: str = Field(pattern=_METRIC_PATTERN)
    label: str = Field(min_length=1, max_length=80)
    facts: tuple[Fact | None, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _row(self) -> Self:
        if self.metric_id == "revenue":
            raise ValueError("a partial pack has no revenue row")
        if self.metric_id not in PARTIAL_METRICS:
            raise ValueError(f"{self.metric_id}: the partial pack has no row for this metric")
        held = [fact for fact in self.facts if fact is not None]
        if not held:
            raise ValueError(f"{self.metric_id}: the row holds no fact")
        if any(fact.metric_id != self.metric_id for fact in held):
            raise ValueError(f"{self.metric_id}: a row holds one metric")
        return self


class PartialBuild(BaseModel):
    """The partial page: columns the ledger covers, rows the ledger stores."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    filing: Path
    entity_name: str
    manifest: DocumentManifest
    source_note: str
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    periods: tuple[date, ...] = Field(min_length=1)
    rows: tuple[PartialRow, ...] = Field(min_length=1)
    basis: Basis = Basis.REPORTED

    @model_validator(mode="after")
    def _layout(self) -> Self:
        if list(self.periods) != sorted(set(self.periods)):
            raise ValueError("the partial page's columns are not in ascending order")
        ids = [row.metric_id for row in self.rows]
        if len(set(ids)) != len(ids):
            raise ValueError("a partial row's metric repeats")
        if any(row.metric_id == "revenue" for row in self.rows):
            raise ValueError("a partial pack has no revenue row")
        if tuple(ids) != tuple(metric for metric in PARTIAL_METRICS if metric in set(ids)):
            raise ValueError("partial rows are not in the pack's metric order")
        for row in self.rows:
            if row.metric_id in INSTANT_METRICS:
                for index, fact in enumerate(row.facts):
                    if fact is None:
                        continue
                    if (
                        fact.instant is None
                        or fact.instant != self.periods[-1]
                        or index != len(self.periods) - 1
                    ):
                        raise ValueError(
                            f"{row.metric_id}: an instant sits in the last column, "
                            f"at {self.periods[-1]}"
                        )
                continue
            for index, fact in enumerate(row.facts):
                if fact is None:
                    continue
                if fact.instant is not None or fact.period_end != self.periods[index]:
                    raise ValueError(
                        f"{row.metric_id}: a fact sits in a column its period does not cover"
                    )
        return self

    @property
    def facts(self) -> tuple[Fact, ...]:
        return tuple(fact for row in self.rows for fact in row.facts if fact is not None)


def _ref(fact: Fact) -> FactRef:
    if fact.instant is not None:
        return FactRef(metric_id=fact.metric_id, instant=fact.instant, basis=fact.basis)
    if fact.period_end is None:
        raise PartialPackError(f"{fact.metric_id}: the stored fact has no period end")
    return FactRef(metric_id=fact.metric_id, period_end=fact.period_end, basis=fact.basis)


def partial_build_from_ledger(
    facts: Iterable[Fact],
    *,
    engagement_id: UUID,
    manifest: DocumentManifest,
    source_note: str,
    entity_name: str,
    basis: Basis = Basis.REPORTED,
    filing: Path | None = None,
) -> PartialBuild:
    """Assemble the partial page from stored facts; every refusal names its cause.

    The full-series path is untouched: a ledger with a revenue fact is refused
    here and belongs on ``page_build_from_ledger``. A metric outside
    ``PARTIAL_METRICS`` is refused by name rather than dropped, so a partial
    pack cannot quietly omit or fabricate a series. A row on another basis, or
    one metric/period stored on two bases, is refused the same way the full
    page refuses it.
    """
    rows = tuple(facts)
    if not rows:
        raise PartialPackError(f"engagement {engagement_id}: the ledger holds no facts")
    if any(fact.metric_id == "revenue" for fact in rows):
        raise PartialPackError(
            f"engagement {engagement_id}: the ledger holds a revenue fact; this company has a "
            "full series and belongs on the full page, not on a partial pack"
        )
    problem = basis_problem(rows, basis)
    if problem is not None:
        raise PartialPackError(problem)
    for fact in rows:
        if fact.engagement_id != engagement_id:
            raise PartialPackError(
                f"{fact.fact_id}: belongs to engagement {fact.engagement_id}, not {engagement_id}"
            )
        if fact.source_doc_id != manifest.doc_id:
            raise PartialPackError(
                f"{fact.fact_id}: belongs to document {fact.source_doc_id}, not {manifest.doc_id}"
            )
        if fact.status is not FactStatus.APPROVED:
            raise PartialPackError(f"{fact.fact_id}: is {fact.status.value}, not approved")
        if not fact.exportable:
            raise PartialPackError(f"{fact.fact_id}: is not exportable through the contract")
        if fact.unit is not Unit.CURRENCY or fact.currency is None:
            raise PartialPackError(f"{fact.fact_id}: the partial pack carries currency facts only")

    currencies = {fact.currency for fact in rows}
    if len(currencies) != 1:
        shown = ", ".join(sorted(item for item in currencies if item is not None))
        raise PartialPackError(f"the partial pack needs one currency, found {shown}")
    currency = next(iter(currencies))
    assert currency is not None

    grouped: dict[str, list[Fact]] = {}
    for fact in rows:
        grouped.setdefault(fact.metric_id, []).append(fact)
    unknown = sorted(metric for metric in grouped if metric not in PARTIAL_METRICS)
    if unknown:
        names = ", ".join(unknown)
        raise PartialPackError(
            f"{names}: the partial pack has no row for this metric; refusing to drop or invent it"
        )

    duration_ends = sorted(
        {fact.period_end for fact in rows if fact.instant is None and fact.period_end is not None}
    )
    if not duration_ends:
        raise PartialPackError("a partial pack needs at least one duration series")
    periods = tuple(duration_ends)

    partial_rows: list[PartialRow] = []
    for metric in PARTIAL_METRICS:
        chosen = grouped.get(metric)
        if not chosen:
            continue
        if metric in INSTANT_METRICS:
            if len(chosen) != 1:
                raise PartialPackError(
                    f"{metric}: the partial pack carries one instant; the ledger holds "
                    f"{len(chosen)}"
                )
            fact = chosen[0]
            if fact.instant is None or fact.instant != periods[-1]:
                raise PartialPackError(
                    f"{metric}: the instant {fact.instant} is not the last column "
                    f"({periods[-1]}); the sheet has no column for it"
                )
            aligned: list[Fact | None] = [None] * (len(periods) - 1) + [fact]
        else:
            by_end: dict[date, Fact] = {}
            for fact in chosen:
                if fact.period_end is None:
                    raise PartialPackError(f"{metric}: a duration fact has no period end")
                if fact.period_end in by_end:
                    raise PartialPackError(f"{metric}: the ledger repeats {fact.period_end}")
                by_end[fact.period_end] = fact
            aligned = [by_end.get(end) for end in periods]
        partial_rows.append(
            PartialRow(metric_id=metric, label=LABELS[metric], facts=tuple(aligned))
        )

    return PartialBuild(
        filing=filing if filing is not None else Path(manifest.filename),
        entity_name=entity_name,
        manifest=manifest,
        source_note=source_note,
        currency=currency,
        periods=periods,
        rows=tuple(partial_rows),
        basis=basis,
    )


def _amount(fact: Fact) -> str:
    millions = fact.value / Decimal(1_000_000)
    if millions != millions.to_integral_value():
        where = fact.period_end if fact.period_end is not None else fact.instant
        raise PartialPackError(f"{fact.metric_id} {where}: not a whole million")
    return f"{millions:,.0f}"


def _currency(fact: Fact) -> str:
    if fact.currency is None:
        raise PartialPackError(f"{fact.metric_id}: a display amount needs a currency")
    return fact.currency


def _listed(parts: list[str]) -> str:
    if len(parts) == 1:
        return parts[0]
    if len(parts) == 2:
        return f"{parts[0]} and {parts[1]}"
    return ", ".join(parts[:-1]) + f", and {parts[-1]}"


def _instant_text(fact: Fact) -> str:
    if fact.instant is None:
        raise PartialPackError(f"{fact.metric_id}: the instant fact has no date")
    day = f"{fact.instant.day} {fact.instant.strftime('%B %Y')}"
    return f"{_amount(fact)} million {_currency(fact)} at {day}"


def build_partial_pack(build: PartialBuild) -> MarketPack:
    """Named sections over the partial rows; one statement per row.

    Each section is checked against the build's basis before the pack exists,
    matching the full page's ``build_pack`` rule.
    """
    sections: list[PackSection] = []
    for row in build.rows:
        held = [fact for fact in row.facts if fact is not None]
        if row.metric_id in INSTANT_METRICS:
            text = f"{row.label} was {_instant_text(held[0])}."
        else:
            parts = [
                f"{_amount(fact)} million {_currency(fact)} in FY{fact.period_end.year}"
                for fact in held
                if fact.period_end is not None
            ]
            text = f"{row.label} was {_listed(parts)}."
        sections.append(
            PackSection(
                section_id=row.metric_id,
                title=row.label,
                statements=(
                    DraftStatement(
                        section_id=row.metric_id,
                        text=text,
                        facts=tuple(_ref(fact) for fact in held),
                    ),
                ),
            )
        )
    for section in sections:
        problem = section_basis_problem(section, build.basis)
        if problem is not None:
            raise PartialPackError(problem)
    return MarketPack(sections=tuple(sections))

# Partial pack reconstruction logic
PARTIAL_PACK_MIN_SIZE = 1
