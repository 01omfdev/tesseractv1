"""T4 — review flags. P3-03 to P3-07 are the unsupported-claim,
number-without-source, maths, inconsistent-figures and stale-source flags.

A flag is a named defect on one claim. Its id covers the claim and the kind (and,
for a numeric token, the token and its offset; for a maths assertion, its index;
for an inconsistency, the other claim; for a stale source, the document and the
cutoff), so re-running detection over unchanged claims yields the same flags, and
a corrected claim is a new id rather than an edited old flag.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import UTC, date
from decimal import Decimal
from enum import StrEnum
from typing import TYPE_CHECKING, Self
from uuid import NAMESPACE_URL, UUID, uuid5

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..analysis.calc import (
    CalculationError,
    Quantity,
    cagr,
    difference,
    percent_change,
    percent_points,
    sum_quantities,
)
from ..analysis.tolerance import within_tolerance
from ..source_ledger.conflicts import series_key
from ..source_ledger.documents import DocumentManifest
from ..source_ledger.enums import Unit
from ..source_ledger.models import Fact
from .arithmetic import ArithmeticAssertion, ArithmeticKind
from .claims import Claim
from .numbers import NumberToken, numeric_tokens

if TYPE_CHECKING:
    from ..analysis.registry import MetricRegistry


class FlagKind(StrEnum):
    UNSUPPORTED_CLAIM = "unsupported_claim"
    NUMBER_WITHOUT_SOURCE = "number_without_source"
    MATH_DOES_NOT_RECONCILE = "math_does_not_reconcile"
    INCONSISTENT_FIGURES = "inconsistent_figures"
    STALE_SOURCE = "stale_source"


def _flag_id(
    kind: FlagKind,
    claim_id: UUID,
    token: str | None = None,
    char_start: int | None = None,
    assertion_index: int | None = None,
    related_claim_id: UUID | None = None,
    source_doc_id: UUID | None = None,
    cutoff: date | None = None,
) -> UUID:
    parts = f"cddw:flag:{kind.value}:{claim_id}"
    if token is not None:
        parts += f":{char_start}:{token}"
    elif assertion_index is not None:
        parts += f":{assertion_index}"
    elif related_claim_id is not None:
        parts += f":{related_claim_id}"
    elif source_doc_id is not None:
        parts += f":{cutoff}:{source_doc_id}"
    return uuid5(NAMESPACE_URL, parts)


class ClaimFlag(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    flag_id: UUID
    claim_id: UUID
    kind: FlagKind
    detail: str = Field(min_length=1)
    token: str | None = Field(default=None, min_length=1)
    char_start: int | None = Field(default=None, ge=0)
    assertion_index: int | None = Field(default=None, ge=0)
    related_claim_id: UUID | None = None
    source_doc_id: UUID | None = None
    cutoff: date | None = None

    @model_validator(mode="after")
    def _rules(self) -> Self:
        if "\n" in self.detail or "\r" in self.detail:
            raise ValueError("detail must be a single line")
        if self.kind is FlagKind.UNSUPPORTED_CLAIM:
            if self.token is not None or self.char_start is not None:
                raise ValueError("an unsupported-claim flag carries no numeric token")
            if self.assertion_index is not None:
                raise ValueError("an unsupported-claim flag carries no assertion")
            if self.related_claim_id is not None:
                raise ValueError("an unsupported-claim flag carries no related claim")
            if self.source_doc_id is not None or self.cutoff is not None:
                raise ValueError("an unsupported-claim flag carries no source")
        elif self.kind is FlagKind.NUMBER_WITHOUT_SOURCE:
            if self.token is None or self.char_start is None:
                raise ValueError("a number-without-source flag names the token and its offset")
            if self.assertion_index is not None:
                raise ValueError("a number-without-source flag carries no assertion")
            if self.related_claim_id is not None:
                raise ValueError("a number-without-source flag carries no related claim")
            if self.source_doc_id is not None or self.cutoff is not None:
                raise ValueError("a number-without-source flag carries no source")
        elif self.kind is FlagKind.MATH_DOES_NOT_RECONCILE:
            if self.assertion_index is None:
                raise ValueError("a maths flag names the assertion it checked")
            if self.token is not None or self.char_start is not None:
                raise ValueError("a maths flag carries no numeric token")
            if self.related_claim_id is not None:
                raise ValueError("a maths flag carries no related claim")
            if self.source_doc_id is not None or self.cutoff is not None:
                raise ValueError("a maths flag carries no source")
        elif self.kind is FlagKind.INCONSISTENT_FIGURES:
            if self.related_claim_id is None:
                raise ValueError("an inconsistent-figures flag names the other claim")
            if self.related_claim_id == self.claim_id:
                raise ValueError("an inconsistent-figures flag relates two different claims")
            if self.token is not None or self.char_start is not None:
                raise ValueError("an inconsistent-figures flag carries no numeric token")
            if self.assertion_index is not None:
                raise ValueError("an inconsistent-figures flag carries no assertion")
            if self.source_doc_id is not None or self.cutoff is not None:
                raise ValueError("an inconsistent-figures flag carries no source")
        else:
            if self.source_doc_id is None or self.cutoff is None:
                raise ValueError("a stale-source flag names the document and the cutoff")
            if self.token is not None or self.char_start is not None:
                raise ValueError("a stale-source flag carries no numeric token")
            if self.assertion_index is not None:
                raise ValueError("a stale-source flag carries no assertion")
            if self.related_claim_id is not None:
                raise ValueError("a stale-source flag carries no related claim")
        if self.flag_id != _flag_id(
            self.kind,
            self.claim_id,
            self.token,
            self.char_start,
            self.assertion_index,
            self.related_claim_id,
            self.source_doc_id,
            self.cutoff,
        ):
            raise ValueError("flag_id does not match the claim and kind")
        return self


def unsupported_claim_flags(claims: Iterable[Claim]) -> tuple[ClaimFlag, ...]:
    """One flag for every claim that names no fact; reordering the input changes nothing."""
    unique = {claim.claim_id: claim for claim in claims}
    flags = [
        ClaimFlag(
            flag_id=_flag_id(FlagKind.UNSUPPORTED_CLAIM, claim.claim_id),
            claim_id=claim.claim_id,
            kind=FlagKind.UNSUPPORTED_CLAIM,
            detail=f"no fact supports the claim in section {claim.section_id}",
        )
        for claim in unique.values()
        if not claim.supported
    ]
    return tuple(sorted(flags, key=lambda flag: str(flag.flag_id)))


def _operands(assertion: ArithmeticAssertion, facts: Mapping[UUID, Fact]) -> list[Quantity]:
    operands: list[Quantity] = []
    for fact_id in assertion.fact_ids:
        fact = facts.get(fact_id)
        if fact is None:
            raise LookupError(f"fact {fact_id} is not in the ledger")
        operands.append(Quantity(value=fact.value, unit=fact.unit, currency=fact.currency))
    return operands


def _recompute(assertion: ArithmeticAssertion, facts: Mapping[UUID, Fact]) -> Quantity:
    operands = _operands(assertion, facts)
    if assertion.kind is ArithmeticKind.SUM:
        return sum_quantities(operands)
    if assertion.kind is ArithmeticKind.PERCENT_CHANGE:
        return percent_change(operands[0], operands[1])
    if assertion.periods is None:
        raise CalculationError("a CAGR assertion needs its period count")
    return percent_points(cagr(operands[0], operands[1], Decimal(assertion.periods)))


def _shown(value: Decimal) -> str:
    if value == 0:
        return "0"
    return format(value.normalize(), "f")


def check_assertion(
    claim_id: UUID,
    assertion_index: int,
    assertion: ArithmeticAssertion,
    facts: Mapping[UUID, Fact],
) -> ClaimFlag | None:
    """The flag for one stated relationship, or ``None`` when it re-derives.

    An assertion whose operands cannot be fetched or combined is flagged too: the
    reviewer must see that the sentence was not checked, not assume it passed.
    """
    kind = FlagKind.MATH_DOES_NOT_RECONCILE

    def flag(detail: str) -> ClaimFlag:
        return ClaimFlag(
            flag_id=_flag_id(kind, claim_id, assertion_index=assertion_index),
            claim_id=claim_id,
            kind=kind,
            detail=detail,
            assertion_index=assertion_index,
        )

    try:
        computed = _recompute(assertion, facts)
    except (LookupError, CalculationError) as exc:
        return flag(f"{assertion.kind.value} cannot be checked: {exc}")

    stated = Quantity(value=assertion.stated, unit=computed.unit, currency=computed.currency)
    gap = difference(computed, stated).value
    if abs(gap) <= assertion.tolerance:
        return None
    return flag(
        f"{assertion.kind.value} re-derives as {_shown(computed.value)}, "
        f"the claim states {_shown(assertion.stated)}"
    )


def math_not_reconciled_flags(
    claims: Iterable[Claim],
    facts: Mapping[UUID, Fact],
) -> tuple[ClaimFlag, ...]:
    """One flag per stated relationship that the recalculation does not support."""
    unique = {claim.claim_id: claim for claim in claims}
    flags: list[ClaimFlag] = []
    for claim in unique.values():
        for index, assertion in enumerate(claim.math):
            found = check_assertion(claim.claim_id, index, assertion, facts)
            if found is not None:
                flags.append(found)
    return tuple(sorted(flags, key=lambda flag: str(flag.flag_id)))


def _supported(token: NumberToken, facts: Iterable[Fact]) -> bool:
    for fact in facts:
        if abs(fact.value - token.value) > token.band:
            continue
        if token.unit is Unit.PERCENT:
            if fact.unit is Unit.PERCENT:
                return True
        elif token.currency is not None:
            if fact.unit is Unit.CURRENCY and fact.currency == token.currency:
                return True
        else:
            return True
    return False


def number_without_source_flags(
    claims: Iterable[Claim],
    facts: Mapping[UUID, Fact],
) -> tuple[ClaimFlag, ...]:
    """One flag per figure in a claim that none of its linked facts can support.

    A linked fact id absent from ``facts`` supports nothing. A figure that rounds
    inside its written band of a linked fact is sourced; a figure outside every
    band is flagged.
    """
    unique = {claim.claim_id: claim for claim in claims}
    flags: list[ClaimFlag] = []
    for claim in unique.values():
        linked = [facts[fact_id] for fact_id in claim.fact_ids if fact_id in facts]
        for token in numeric_tokens(claim.assertion):
            if _supported(token, linked):
                continue
            flags.append(
                ClaimFlag(
                    flag_id=_flag_id(
                        FlagKind.NUMBER_WITHOUT_SOURCE, claim.claim_id, token.text, token.start
                    ),
                    claim_id=claim.claim_id,
                    kind=FlagKind.NUMBER_WITHOUT_SOURCE,
                    detail=f"{token.text} has no matching fact",
                    token=token.text,
                    char_start=token.start,
                )
            )
    return tuple(sorted(flags, key=lambda flag: str(flag.flag_id)))


def _disagreement(left: Fact, right: Fact, registry: MetricRegistry) -> str | None:
    """Why two facts of one series cannot both be right, or ``None`` if they can."""
    if series_key(left) != series_key(right):
        return None
    if left.unit is not right.unit:
        units = " and ".join(sorted({left.unit.value, right.unit.value}))
        return f"units {units}"
    if left.unit is Unit.CURRENCY and left.currency != right.currency:
        currencies = " and ".join(sorted({left.currency or "", right.currency or ""}))
        return f"currencies {currencies}"
    tolerance = registry.get(left.metric_id).tolerance_pct
    if within_tolerance(left.value, right.value, tolerance):
        return None
    low, high = sorted((left.value, right.value))
    return f"values {_shown(low)} {left.unit.value} and {_shown(high)} {left.unit.value}"


def _first_disagreement(
    left: Iterable[Fact],
    right: Iterable[Fact],
    registry: MetricRegistry,
) -> tuple[Fact, str] | None:
    found: list[tuple[str, str, str, str, Fact, str]] = []
    for first in left:
        for second in right:
            if first.fact_id == second.fact_id:
                continue
            why = _disagreement(first, second, registry)
            if why is not None:
                found.append(
                    (
                        first.metric_id,
                        why,
                        str(first.fact_id),
                        str(second.fact_id),
                        first,
                        why,
                    )
                )
    if not found:
        return None
    _, _, _, _, first, why = min(found, key=lambda item: item[:4])
    return first, why


def inconsistent_figures_flags(
    claims: Iterable[Claim],
    facts: Mapping[UUID, Fact],
    registry: MetricRegistry,
) -> tuple[ClaimFlag, ...]:
    """Pair flags for two sections citing one series with values that disagree.

    A claim cites a series through its linked facts. Two claims in different
    sections whose cited facts share a series key (tenancy, entity, metric, basis,
    period) disagree when the units or currencies differ or the values differ by
    more than the metric's tolerance. Both claims receive a flag naming the other;
    within one section, or on the same fact, nothing is flagged.
    """
    unique = {claim.claim_id: claim for claim in claims}
    cited = {
        claim.claim_id: [facts[fact_id] for fact_id in claim.fact_ids if fact_id in facts]
        for claim in unique.values()
    }
    ordered = sorted(unique.values(), key=lambda claim: str(claim.claim_id))

    flags: list[ClaimFlag] = []
    for index, left in enumerate(ordered):
        for right in ordered[index + 1 :]:
            if left.section_id == right.section_id:
                continue
            found = _first_disagreement(cited[left.claim_id], cited[right.claim_id], registry)
            if found is None:
                continue
            first, why = found
            sections = " vs ".join(sorted((left.section_id, right.section_id)))
            detail = f"{first.metric_id} differs across sections ({sections}): {why}"
            for own, other in ((left, right), (right, left)):
                flags.append(
                    ClaimFlag(
                        flag_id=_flag_id(
                            FlagKind.INCONSISTENT_FIGURES,
                            own.claim_id,
                            related_claim_id=other.claim_id,
                        ),
                        claim_id=own.claim_id,
                        kind=FlagKind.INCONSISTENT_FIGURES,
                        detail=detail,
                        related_claim_id=other.claim_id,
                    )
                )
    return tuple(sorted(flags, key=lambda flag: str(flag.flag_id)))


def stale_source_flags(
    claims: Iterable[Claim],
    facts: Mapping[UUID, Fact],
    manifests: Mapping[UUID, DocumentManifest],
    cutoff: date,
) -> tuple[ClaimFlag, ...]:
    """One flag per claim and source document retrieved before the cutoff.

    A source retrieved on the cutoff date is fresh. A cited document with no
    manifest cannot be shown fresh and is flagged as unchecked. The cutoff travels
    in the flag id, so moving the policy produces a new flag rather than rewriting
    the old one.
    """
    unique = {claim.claim_id: claim for claim in claims}
    flags: list[ClaimFlag] = []
    for claim in unique.values():
        doc_ids = sorted(
            {facts[fact_id].source_doc_id for fact_id in claim.fact_ids if fact_id in facts},
            key=str,
        )
        for doc_id in doc_ids:
            manifest = manifests.get(doc_id)
            if manifest is None:
                detail = f"source document {doc_id} has no manifest; freshness cannot be checked"
            else:
                retrieved = manifest.retrieved_at.astimezone(UTC).date()
                if retrieved >= cutoff:
                    continue
                detail = (
                    f"source document {doc_id} was retrieved {retrieved} before the {cutoff} cutoff"
                )
            flags.append(
                ClaimFlag(
                    flag_id=_flag_id(
                        FlagKind.STALE_SOURCE,
                        claim.claim_id,
                        source_doc_id=doc_id,
                        cutoff=cutoff,
                    ),
                    claim_id=claim.claim_id,
                    kind=FlagKind.STALE_SOURCE,
                    detail=detail,
                    source_doc_id=doc_id,
                    cutoff=cutoff,
                )
            )
    return tuple(sorted(flags, key=lambda flag: str(flag.flag_id)))

# Flag lifecycle tracking with state transitions
FLAG_LIFECYCLE_STATES = ["open", "in_review", "resolved", "reopened"]
