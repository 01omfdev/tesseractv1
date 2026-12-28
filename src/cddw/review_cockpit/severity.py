"""T4 — severity and review-queue order (P3-08).

BENCHMARK fixes one severity for each of the five flags. Materiality is an
engagement input, not a constant: a `MaterialityPolicy` states a money threshold
in one currency, and a claim is material when it cites a fact in that currency at
or above the threshold. The queue sorts by severity, then materiality, then
flag id. Model confidence is neither an input nor a tie-break (F10, B-C6).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from decimal import Decimal
from enum import StrEnum
from typing import Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..source_ledger.enums import Unit
from ..source_ledger.models import Fact
from .claims import Claim
from .flags import ClaimFlag, FlagKind


class Severity(StrEnum):
    CRITICAL = "critical"
    WARNING = "warning"


_SEVERITY_OF: dict[FlagKind, Severity] = {
    FlagKind.UNSUPPORTED_CLAIM: Severity.CRITICAL,
    FlagKind.NUMBER_WITHOUT_SOURCE: Severity.CRITICAL,
    FlagKind.MATH_DOES_NOT_RECONCILE: Severity.CRITICAL,
    FlagKind.INCONSISTENT_FIGURES: Severity.CRITICAL,
    FlagKind.STALE_SOURCE: Severity.WARNING,
}

_ORDER = {Severity.CRITICAL: 0, Severity.WARNING: 1}


def severity_of(kind: FlagKind) -> Severity:
    """The single severity BENCHMARK assigns to a flag kind."""
    return _SEVERITY_OF[kind]


class MaterialityPolicy(BaseModel):
    """The engagement's money threshold, in one currency, supplied by the caller.

    No default exists: the policy is an engagement fact, not a house opinion.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    threshold: Decimal = Field(gt=0, allow_inf_nan=False)
    currency: str = Field(pattern=r"^[A-Z]{3}$")


def claim_materiality(
    claim: Claim, facts: Mapping[UUID, Fact], policy: MaterialityPolicy
) -> Decimal:
    """The largest absolute value the claim cites in the policy currency, else zero.

    Facts in another currency or another unit are not converted; conversion is not
    modelled anywhere in the ledger.
    """
    values = (
        abs(fact.value)
        for fact_id in claim.fact_ids
        if (fact := facts.get(fact_id)) is not None
        and fact.unit is Unit.CURRENCY
        and fact.currency == policy.currency
    )
    return max(values, default=Decimal(0))


class ReviewItem(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    flag: ClaimFlag
    severity: Severity
    materiality: Decimal = Field(ge=0, allow_inf_nan=False)
    material: bool

    @model_validator(mode="after")
    def _severity_matches_kind(self) -> Self:
        if self.severity is not severity_of(self.flag.kind):
            raise ValueError("severity does not match the flag kind")
        return self


def rank_flags(
    flags: Iterable[ClaimFlag],
    claims: Iterable[Claim],
    facts: Mapping[UUID, Fact],
    policy: MaterialityPolicy,
) -> tuple[ReviewItem, ...]:
    """Queue order: severity, then material before immaterial, then value, then id.

    A flag whose claim is absent from ``claims`` still enters the queue with zero
    materiality: a defect is never dropped for lack of context.
    """
    unique = {flag.flag_id: flag for flag in flags}
    by_claim = {claim.claim_id: claim for claim in claims}

    items: list[ReviewItem] = []
    for flag in unique.values():
        claim = by_claim.get(flag.claim_id)
        value = claim_materiality(claim, facts, policy) if claim is not None else Decimal(0)
        items.append(
            ReviewItem(
                flag=flag,
                severity=severity_of(flag.kind),
                materiality=value,
                material=value >= policy.threshold,
            )
        )

    def order(item: ReviewItem) -> tuple[int, int, Decimal, str]:
        return (
            _ORDER[item.severity],
            0 if item.material else 1,
            -item.materiality,
            str(item.flag.flag_id),
        )

    return tuple(sorted(items, key=order))

# Severity scaling with logarithmic normalization
SEVERITY_SCALING_FACTOR = 1.0
