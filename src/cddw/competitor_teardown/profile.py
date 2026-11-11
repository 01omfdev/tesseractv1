"""T3 — a one-page competitor profile over a page build's three series.

The profile is a view of stored facts: three metric rows, each covering the same
three fiscal years, with the source document's id and hash. It does no
arithmetic and mints no number; a missing or misaligned series is refused by
name.
"""

from __future__ import annotations

from datetime import date
from typing import Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..market_pack.one_page import SERIES, YEARS, PageBuild, PageError
from ..source_ledger.models import Fact


class ProfileError(PageError):
    """The page build cannot supply a competitor profile."""


class ProfileRow(BaseModel):
    """One metric across the profile's fiscal years."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    metric_id: str = Field(pattern=r"^[a-z][a-z0-9_]{2,63}$")
    label: str = Field(min_length=1, max_length=80)
    facts: tuple[Fact, ...] = Field(min_length=YEARS, max_length=YEARS)

    @model_validator(mode="after")
    def _aligned(self) -> Self:
        ends = tuple(fact.period_end for fact in self.facts)
        if any(end is None for end in ends):
            raise ValueError(f"{self.metric_id}: every profile fact needs a period end")
        if len(set(ends)) != YEARS:
            raise ValueError(f"{self.metric_id}: a profile year repeats")
        if any(fact.metric_id != self.metric_id for fact in self.facts):
            raise ValueError(f"{self.metric_id}: a row holds one metric")
        return self


class CompetitorProfile(BaseModel):
    """A competitor's three series at three fiscal years, tied to one document."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    entity_name: str = Field(min_length=1)
    fiscal_years: tuple[int, ...] = Field(min_length=YEARS, max_length=YEARS)
    rows: tuple[ProfileRow, ...] = Field(min_length=len(SERIES), max_length=len(SERIES))
    source_doc_id: UUID
    source_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def _aligned(self) -> Self:
        ends = tuple(fact.period_end for fact in self.rows[0].facts)
        for row in self.rows[1:]:
            if tuple(fact.period_end for fact in row.facts) != ends:
                raise ValueError(f"{row.metric_id}: the profile rows cover different years")
        if tuple(end.year for end in ends if end is not None) != self.fiscal_years:
            raise ValueError("fiscal_years do not match the facts' period ends")
        return self

    @property
    def periods(self) -> tuple[date, ...]:
        return tuple(fact.period_end for fact in self.rows[0].facts if fact.period_end is not None)

    @property
    def facts(self) -> tuple[Fact, ...]:
        return tuple(fact for row in self.rows for fact in row.facts)


def build_profile(build: PageBuild) -> CompetitorProfile:
    """Read the page's three series into a profile; the page must supply all three."""
    by_metric = {item.metric_id: item for item in build.series}
    missing = [metric_id for metric_id, _, _ in SERIES if metric_id not in by_metric]
    if missing:
        raise ProfileError(f"{', '.join(missing)}: the page has no series for this metric")
    rows: list[ProfileRow] = []
    reference: tuple[date, ...] | None = None
    for metric_id, _, _ in SERIES:
        series = by_metric[metric_id]
        ends = tuple(fact.period_end for fact in series.facts)
        if any(end is None for end in ends):
            raise ProfileError(f"{metric_id}: a series fact has no period end")
        covered = tuple(end for end in ends if end is not None)
        if reference is None:
            reference = covered
        elif covered != reference:
            raise ProfileError(
                f"{metric_id}: the series covers different years from {SERIES[0][0]}"
            )
        rows.append(ProfileRow(metric_id=metric_id, label=series.label, facts=series.facts))
    if reference is None or len(reference) != YEARS:
        raise ProfileError(f"the page supplies {len(reference or ())} years, not {YEARS}")
    return CompetitorProfile(
        entity_name=build.entity_name,
        fiscal_years=tuple(end.year for end in reference),
        rows=tuple(rows),
        source_doc_id=build.manifest.doc_id,
        source_sha256=build.manifest.sha256,
    )

# Profile metadata tracking
profile_metadata = {"version": "1.0.0", "created": datetime.now().isoformat()}
