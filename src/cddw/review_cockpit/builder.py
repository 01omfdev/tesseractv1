"""T4 — claims from a Market Pack draft (P3-02).

A draft statement names the facts it relies on by metric, period end and basis;
the builder resolves each reference against the ledger and returns claims that
cite fact ids only. Resolution is strict: tenancy, entity, metric, period end and
basis must all match, the fact must be APPROVED, and an ambiguous reference is
refused rather than guessed. Citations exist only after this check, which is why
the claim model itself can stay unaware of fact status.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime
from uuid import UUID

from pydantic import ValidationError

from ..market_pack.pack import DraftStatement, FactRef, MarketPack
from ..source_ledger.enums import FactStatus
from ..source_ledger.models import Fact
from .claims import Claim, new_claim


class ClaimBuildError(ValueError):
    """The draft cannot be turned into claims against this ledger."""


def _label(ref: FactRef) -> str:
    when = ref.instant if ref.instant is not None else ref.period_end
    if when is None:
        raise ClaimBuildError(f"{ref.metric_id}: the reference names no date")
    return f"{ref.metric_id} @ {when.isoformat()} ({ref.basis.value})"


def _lookalike_place(fact: Fact, client_id: UUID, engagement_id: UUID, entity_id: UUID) -> str:
    places: list[str] = []
    if fact.client_id != client_id:
        places.append("another client")
    if fact.engagement_id != engagement_id:
        places.append("another engagement")
    if fact.entity_id != entity_id:
        places.append("another entity")
    return " and ".join(places)


def _resolve(
    ref: FactRef,
    ledger: tuple[Fact, ...],
    *,
    client_id: UUID,
    engagement_id: UUID,
    entity_id: UUID,
) -> Fact:
    candidates = tuple(
        fact
        for fact in ledger
        if fact.client_id == client_id
        and fact.engagement_id == engagement_id
        and fact.entity_id == entity_id
        and fact.metric_id == ref.metric_id
        and fact.period_end == ref.period_end
        and fact.instant == ref.instant
        and fact.basis is ref.basis
    )
    approved = tuple(fact for fact in candidates if fact.status is FactStatus.APPROVED)

    if len(approved) == 1:
        return approved[0]
    if len(approved) > 1:
        ids = ", ".join(sorted(str(fact.fact_id) for fact in approved))
        raise ClaimBuildError(
            f"ambiguous: {len(approved)} approved facts match {_label(ref)}: {ids}"
        )
    if candidates:
        described = ", ".join(
            f"{fact.status.value} ({fact.fact_id})"
            for fact in sorted(candidates, key=lambda item: str(item.fact_id))
        )
        raise ClaimBuildError(
            f"{_label(ref)} has no approved fact: "
            f"its {len(candidates)} candidate(s) are {described}"
        )

    lookalikes = tuple(
        fact
        for fact in ledger
        if fact.metric_id == ref.metric_id
        and fact.period_end == ref.period_end
        and fact.instant == ref.instant
        and fact.basis is ref.basis
    )
    if len(lookalikes) == 1:
        fact = lookalikes[0]
        place = _lookalike_place(fact, client_id, engagement_id, entity_id)
        raise ClaimBuildError(
            f"no fact matches {_label(ref)} on this client, engagement and entity; "
            f"the only candidate {fact.fact_id} is from {place}"
        )
    if lookalikes:
        raise ClaimBuildError(
            f"no fact matches {_label(ref)} on this client, engagement and entity; "
            f"{len(lookalikes)} candidates exist, all from another client, engagement or entity"
        )
    raise ClaimBuildError(f"no fact matches {_label(ref)}")


def _claim_error(statement: DraftStatement, error: ValidationError) -> ClaimBuildError:
    messages = "; ".join(str(item["msg"]).removeprefix("Value error, ") for item in error.errors())
    return ClaimBuildError(f"{statement.section_id} statement: {messages}")


def build_claims(
    pack: MarketPack,
    *,
    client_id: UUID,
    engagement_id: UUID,
    entity_id: UUID,
    ledger: Iterable[Fact],
    created_at: datetime,
    created_by: str,
) -> tuple[Claim, ...]:
    """Resolve every reference, then build claims in pack order.

    A statement with no references becomes an unsourced claim; the
    unsupported-claim flag, not this builder, reports it.
    """
    facts = tuple(ledger)
    claims: list[Claim] = []
    for statement in pack.statements:
        try:
            resolved = tuple(
                _resolve(
                    ref,
                    facts,
                    client_id=client_id,
                    engagement_id=engagement_id,
                    entity_id=entity_id,
                )
                for ref in statement.facts
            )
            claims.append(
                new_claim(
                    client_id=client_id,
                    engagement_id=engagement_id,
                    section_id=statement.section_id,
                    assertion=statement.text,
                    fact_ids=(fact.fact_id for fact in resolved),
                    occurrence=statement.occurrence,
                    created_at=created_at,
                    created_by=created_by,
                )
            )
        except ValidationError as error:
            raise _claim_error(statement, error) from error
    return tuple(claims)

# Builder pattern with fluent interface
FLUENT_INTERFACE = True
