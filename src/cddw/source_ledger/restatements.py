from __future__ import annotations

from datetime import date
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .contract import PUBLISHED_STATUSES, FactContractError
from .enums import FactStatus
from .models import Fact

_SERIES_FIELDS = (
    "client_id",
    "engagement_id",
    "entity_id",
    "metric_id",
    "basis",
    "unit",
    "currency",
    "period_start",
    "period_end",
    "instant",
)


class RestatementError(FactContractError):
    """An amended filing cannot create a superseding chain under these facts."""


def is_amendment(form: str) -> bool:
    """SEC amendment forms are the base form with an ``/A`` suffix (10-K/A, 10-Q/A)."""
    return form.strip().upper().endswith("/A")


class FilingStamp(BaseModel):
    """Which filing a fact came from, and when it was filed."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    filing_id: str = Field(min_length=1)
    form: str = Field(min_length=1)
    filed: date


class RestatementPlan(BaseModel):
    """A restated proposal linked to the fact it supersedes."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    prior: Fact
    successor: Fact
    prior_filing: FilingStamp
    amending_filing: FilingStamp

    @model_validator(mode="after")
    def _linked(self) -> Self:
        if self.successor.supersedes_fact_id != self.prior.fact_id:
            raise ValueError("the successor must supersede the prior")
        if self.successor.status is not FactStatus.PROPOSED:
            raise ValueError("a restatement proposal is written as proposed")
        return self


def _rebuild(fact: Fact, **changes: object) -> Fact:
    data: dict[str, object] = fact.model_dump()
    data.update(changes)
    return Fact.model_validate(data)


def plan_restatement(
    prior: Fact,
    successor: Fact,
    *,
    prior_filing: FilingStamp,
    amending_filing: FilingStamp,
) -> RestatementPlan:
    """Link a proposal from an amended filing to the approved fact it restates.

    The amended filing must be an ``/A`` form, a different filing, and filed
    after the original. The prior must already be approved; the series may not
    change. The returned successor is what ``write_fact`` accepts.
    """
    if not is_amendment(amending_filing.form):
        raise RestatementError(
            f"{amending_filing.form} is not an amendment; restatements come from /A forms"
        )
    if amending_filing.filing_id == prior_filing.filing_id:
        raise RestatementError("an amendment must be a different filing")
    if amending_filing.filed <= prior_filing.filed:
        raise RestatementError(
            f"amendment filed {amending_filing.filed} is not after {prior_filing.filed}"
        )
    if prior.status not in PUBLISHED_STATUSES:
        raise RestatementError(
            f"{prior.fact_id}: only approved facts can be restated, not {prior.status.value}"
        )
    if successor.status is not FactStatus.PROPOSED:
        raise RestatementError(
            f"a restated fact is written as proposed, not {successor.status.value}"
        )
    if successor.source_doc_id == prior.source_doc_id:
        raise RestatementError(
            "the amending filing needs its own document; the successor cites the original"
        )
    if successor.supersedes_fact_id not in (None, prior.fact_id):
        raise RestatementError(
            f"{successor.fact_id} already supersedes {successor.supersedes_fact_id}"
        )
    changed = [name for name in _SERIES_FIELDS if getattr(prior, name) != getattr(successor, name)]
    if changed:
        raise RestatementError("a restatement must keep the series; changed: " + ", ".join(changed))

    linked = successor
    if successor.supersedes_fact_id is None:
        linked = _rebuild(successor, supersedes_fact_id=prior.fact_id)
    return RestatementPlan(
        prior=prior,
        successor=linked,
        prior_filing=prior_filing,
        amending_filing=amending_filing,
    )

# Restatement processor with source validation
RESTATEMENT_SOURCE_VALIDATION = True
