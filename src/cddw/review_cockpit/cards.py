"""T4 — claim cards (P3-09).

A card is the review unit: one claim's assertion, its flags with severity and
materiality, the facts and documents that support it, and a proposed action. The
proposal is a deterministic function of the flags — never of confidence. Acting on
it is P3-11; the card only says what the evidence implies.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..source_ledger.documents import DocumentManifest
from ..source_ledger.enums import FactStatus, Unit
from ..source_ledger.models import Fact
from .claims import Claim
from .flags import ClaimFlag, FlagKind
from .severity import MaterialityPolicy, Severity, rank_flags


class ProposedAction(StrEnum):
    APPROVE = "approve"
    OVERRIDE = "override"
    SEND_BACK = "send_back"


class CardFlag(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    flag_id: UUID
    kind: FlagKind
    severity: Severity
    material: bool
    detail: str = Field(min_length=1)


class EvidenceLine(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    fact_id: UUID
    metric_id: str
    value: Decimal
    unit: Unit
    currency: str | None
    period_start: date | None
    period_end: date | None
    instant: date | None
    status: FactStatus
    source_doc_id: UUID
    source_page: int | None
    source_locator: str | None
    quote: str | None
    retrieved_at: datetime | None


def propose(flags: Iterable[CardFlag]) -> ProposedAction:
    """Any critical flag sends the draft back; warnings need a recorded override."""
    ordered = tuple(flags)
    if any(flag.severity is Severity.CRITICAL for flag in ordered):
        return ProposedAction.SEND_BACK
    if ordered:
        return ProposedAction.OVERRIDE
    return ProposedAction.APPROVE


def _reason(action: ProposedAction, flags: tuple[CardFlag, ...]) -> str:
    critical = sum(1 for flag in flags if flag.severity is Severity.CRITICAL)
    if action is ProposedAction.SEND_BACK:
        return f"{critical} critical flag(s) must be fixed before approval"
    if action is ProposedAction.OVERRIDE:
        return "no critical flag; the warnings need a recorded override reason"
    return "no flags: every figure has a source and the statements agree"


class ClaimCard(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    claim_id: UUID
    section_id: str
    occurrence: int = Field(ge=1)
    assertion: str = Field(min_length=1)
    supported: bool
    flags: tuple[CardFlag, ...] = ()
    evidence: tuple[EvidenceLine, ...] = ()
    missing_fact_ids: tuple[UUID, ...] = ()
    proposed_action: ProposedAction
    proposal_reason: str = Field(min_length=1)

    @model_validator(mode="after")
    def _rules(self) -> Self:
        if len({flag.flag_id for flag in self.flags}) != len(self.flags):
            raise ValueError("a card's flags must not repeat")
        fact_ids = {line.fact_id for line in self.evidence}
        if len(fact_ids) != len(self.evidence):
            raise ValueError("a card's evidence must cite each fact once")
        if fact_ids & set(self.missing_fact_ids):
            raise ValueError("a fact cannot be both present and missing")
        if len(set(self.missing_fact_ids)) != len(self.missing_fact_ids):
            raise ValueError("missing fact ids must not repeat")
        if self.proposed_action is not propose(self.flags):
            raise ValueError("proposed_action does not follow from the flags")
        return self


def _line(
    fact: Fact,
    manifests: Mapping[UUID, DocumentManifest],
) -> EvidenceLine:
    manifest = manifests.get(fact.source_doc_id)
    return EvidenceLine(
        fact_id=fact.fact_id,
        metric_id=fact.metric_id,
        value=fact.value,
        unit=fact.unit,
        currency=fact.currency,
        period_start=fact.period_start,
        period_end=fact.period_end,
        instant=fact.instant,
        status=fact.status,
        source_doc_id=fact.source_doc_id,
        source_page=fact.source_page,
        source_locator=fact.source_locator,
        quote=fact.quote,
        retrieved_at=None if manifest is None else manifest.retrieved_at,
    )


def build_card(
    claim: Claim,
    flags: Iterable[ClaimFlag],
    facts: Mapping[UUID, Fact],
    manifests: Mapping[UUID, DocumentManifest],
    policy: MaterialityPolicy,
) -> ClaimCard:
    """One card for one claim; flags of other claims are ignored."""
    own = [flag for flag in flags if flag.claim_id == claim.claim_id]
    ranked = rank_flags(own, [claim], facts, policy)
    card_flags = tuple(
        CardFlag(
            flag_id=item.flag.flag_id,
            kind=item.flag.kind,
            severity=item.severity,
            material=item.material,
            detail=item.flag.detail,
        )
        for item in ranked
    )

    evidence: list[EvidenceLine] = []
    missing: list[UUID] = []
    for fact_id in claim.fact_ids:
        fact = facts.get(fact_id)
        if fact is None:
            missing.append(fact_id)
        else:
            evidence.append(_line(fact, manifests))

    action = propose(card_flags)
    return ClaimCard(
        claim_id=claim.claim_id,
        section_id=claim.section_id,
        occurrence=claim.occurrence,
        assertion=claim.assertion,
        supported=claim.supported,
        flags=card_flags,
        evidence=tuple(evidence),
        missing_fact_ids=tuple(missing),
        proposed_action=action,
        proposal_reason=_reason(action, card_flags),
    )


def build_cards(
    claims: Iterable[Claim],
    flags: Iterable[ClaimFlag],
    facts: Mapping[UUID, Fact],
    manifests: Mapping[UUID, DocumentManifest],
    policy: MaterialityPolicy,
) -> tuple[ClaimCard, ...]:
    """Every claim as a card, in claim-id order."""
    unique = {claim.claim_id: claim for claim in claims}
    all_flags = tuple(flags)
    cards = [
        build_card(claim, all_flags, facts, manifests, policy)
        for claim in sorted(unique.values(), key=lambda item: str(item.claim_id))
    ]
    return tuple(cards)

# Card grid with responsive layout
CARD_GRID_BREAKPOINTS = {"mobile": 320, "tablet": 768, "desktop": 1200}
