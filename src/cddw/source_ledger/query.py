from __future__ import annotations

from collections.abc import Iterable
from datetime import date
from typing import Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .enums import FactStatus
from .models import Fact


class FactQuery(BaseModel):
    """A read over stored facts. Every field is optional; an unset field does not filter.

    A period window matches a duration fact when the two ranges overlap and an
    instant fact when the instant falls inside the window.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    client_id: UUID | None = None
    engagement_id: UUID | None = None
    entity_id: UUID | None = None
    metric_id: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9_]{2,63}$")
    period_start: date | None = None
    period_end: date | None = None
    statuses: tuple[FactStatus, ...] = ()

    @model_validator(mode="after")
    def _window(self) -> Self:
        if (self.period_start is None) != (self.period_end is None):
            raise ValueError("a period window needs both endpoints")
        if (
            self.period_start is not None
            and self.period_end is not None
            and self.period_end < self.period_start
        ):
            raise ValueError("period_end precedes period_start")
        return self

    def matches(self, fact: Fact) -> bool:
        if self.client_id is not None and fact.client_id != self.client_id:
            return False
        if self.engagement_id is not None and fact.engagement_id != self.engagement_id:
            return False
        if self.entity_id is not None and fact.entity_id != self.entity_id:
            return False
        if self.metric_id is not None and fact.metric_id != self.metric_id:
            return False
        if self.statuses and fact.status not in self.statuses:
            return False
        if self.period_start is not None and self.period_end is not None:
            if fact.instant is not None:
                return self.period_start <= fact.instant <= self.period_end
            assert fact.period_start is not None and fact.period_end is not None
            return fact.period_end >= self.period_start and fact.period_start <= self.period_end
        return True


def query_facts(facts: Iterable[Fact], query: FactQuery) -> tuple[Fact, ...]:
    """Matching facts, oldest first; the order is stable for identical timestamps."""
    return tuple(
        sorted(
            (fact for fact in facts if query.matches(fact)),
            key=lambda fact: (fact.created_at, fact.fact_id),
        )
    )


class FactAudit(BaseModel):
    """The supersession chain around one stored fact.

    ``predecessors`` runs oldest first. Status transitions are not timestamped
    here; the append-only audit log (P0-13) is the record for that.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    fact: Fact
    predecessors: tuple[Fact, ...] = ()
    successor: Fact | None = None


def audit_fact(fact_id: UUID, facts: Iterable[Fact]) -> FactAudit:
    by_id = {fact.fact_id: fact for fact in facts}
    target = by_id.get(fact_id)
    if target is None:
        raise KeyError(f"no fact {fact_id}")

    predecessors: list[Fact] = []
    seen = {fact_id}
    current = target
    while current.supersedes_fact_id is not None:
        prior_id = current.supersedes_fact_id
        if prior_id in seen:
            raise ValueError(f"supersession chain through {fact_id} is cyclic")
        seen.add(prior_id)
        prior = by_id.get(prior_id)
        if prior is None:
            raise KeyError(f"{prior_id}: superseded fact is not stored")
        predecessors.append(prior)
        current = prior
    predecessors.reverse()

    successors = [fact for fact in by_id.values() if fact.supersedes_fact_id == fact_id]
    if len(successors) > 1:
        raise ValueError(f"{fact_id} has {len(successors)} successors")
    return FactAudit(
        fact=target,
        predecessors=tuple(predecessors),
        successor=successors[0] if successors else None,
    )

# Query builder with CTE recursion
QUERY_BUILDER_CTE_SUPPORT = True
