from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Iterable
from datetime import datetime
from enum import StrEnum
from typing import TYPE_CHECKING
from uuid import NAMESPACE_URL, UUID, uuid5

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .contract import FactContractError
from .enums import Basis, FactStatus
from .models import Fact

if TYPE_CHECKING:
    from .conflicts import ConflictCase
    from .writer import FactStore


class ResolutionKind(StrEnum):
    BASIS = "basis"
    RESTATEMENT = "restatement"
    EXTRACTION_ERROR = "extraction_error"
    DEFINITION = "definition"


class ResolutionError(FactContractError):
    """The decision does not fit the case, the facts or the contract."""


class ConflictUnresolved(FactContractError):
    """One or more conflict cases have no recorded human decision."""

    def __init__(self, case_ids: tuple[UUID, ...]) -> None:
        self.case_ids = case_ids
        joined = ", ".join(str(case_id) for case_id in case_ids)
        super().__init__(f"{len(case_ids)} unresolved conflict case(s): {joined}")


class ConflictResolution(BaseModel):
    """One human decision on one conflict case (F7).

    ``fact_ids`` names the facts the decision acts on: the rejected fact for an
    extraction error, the misfiled fact for a basis split, the superseded fact
    for a restatement, or every fact affected by a metric fix.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    resolution_id: UUID
    case_id: UUID
    kind: ResolutionKind
    decided_by: str = Field(min_length=1)
    decided_at: datetime
    reason: str = Field(min_length=10)
    fact_ids: tuple[UUID, ...] = Field(min_length=1)

    basis: Basis | None = None
    successor_fact_id: UUID | None = None
    metric_version: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def _rules(self) -> ConflictResolution:
        if self.decided_at.tzinfo is None or self.decided_at.utcoffset() is None:
            raise ValueError("decided_at must be timezone-aware")
        if "\n" in self.reason or "\r" in self.reason:
            raise ValueError("reason must be a single line")
        if len(set(self.fact_ids)) != len(self.fact_ids):
            raise ValueError("fact_ids must not repeat")

        if self.kind is ResolutionKind.BASIS:
            if self.basis is None:
                raise ValueError("a basis resolution needs the corrected basis")
            if self.successor_fact_id is not None or self.metric_version is not None:
                raise ValueError("a basis resolution carries no successor or metric version")
        elif self.kind is ResolutionKind.RESTATEMENT:
            if self.successor_fact_id is None:
                raise ValueError("a restatement resolution needs the successor fact")
            if len(self.fact_ids) != 1:
                raise ValueError("a restatement supersedes exactly one fact")
            if self.basis is not None or self.metric_version is not None:
                raise ValueError("a restatement resolution carries no basis or metric version")
        elif self.kind is ResolutionKind.EXTRACTION_ERROR:
            if self.basis is not None or self.successor_fact_id is not None:
                raise ValueError("an extraction-error resolution names rejected facts only")
            if self.metric_version is not None:
                raise ValueError("an extraction-error resolution carries no metric version")
        else:
            if self.metric_version is None:
                raise ValueError("a definition resolution needs the registry version that fixes it")
            if self.basis is not None or self.successor_fact_id is not None:
                raise ValueError("a definition resolution carries no basis or successor")
        return self


def _resolution_id(
    case_id: UUID,
    kind: ResolutionKind,
    decided_by: str,
    decided_at: datetime,
    reason: str,
    fact_ids: tuple[UUID, ...],
    basis: Basis | None,
    successor_fact_id: UUID | None,
    metric_version: int | None,
) -> UUID:
    payload = {
        "case_id": str(case_id),
        "kind": kind.value,
        "decided_by": decided_by,
        "decided_at": decided_at.isoformat(),
        "reason": reason,
        "fact_ids": sorted(str(fact_id) for fact_id in fact_ids),
        "basis": basis.value if basis is not None else None,
        "successor_fact_id": None if successor_fact_id is None else str(successor_fact_id),
        "metric_version": metric_version,
    }
    return uuid5(NAMESPACE_URL, "cddw:resolution:" + json.dumps(payload, sort_keys=True))


def _require_case_fact(case: ConflictCase, fact_id: UUID) -> None:
    if fact_id not in case.fact_ids:
        raise ResolutionError(f"{fact_id} is not a fact in case {case.case_id}")


def resolve_conflict(
    case: ConflictCase,
    *,
    store: FactStore,
    kind: ResolutionKind,
    decided_by: str,
    decided_at: datetime,
    reason: str,
    fact_ids: Iterable[UUID],
    basis: Basis | None = None,
    successor_fact_id: UUID | None = None,
    metric_version: int | None = None,
) -> ConflictResolution:
    """Record one human decision and apply the transition the contract allows.

    An extraction error rejects the named facts (VERIFIED -> REJECTED); an
    approved fact is corrected by supersession, never rejection. A restatement
    is recorded only after the successor has been written and the prior is
    already SUPERSEDED. A basis split and a definition fix record the chosen
    outcome; the series split is the basis field itself and the metric fix is a
    published registry version. Re-running the same decision returns the same
    record.
    """
    named = tuple(dict.fromkeys(fact_ids))
    if not named:
        raise ResolutionError("a resolution must name at least one fact")
    facts: list[Fact] = []
    for fact_id in named:
        _require_case_fact(case, fact_id)
        fact = store.get(fact_id)
        if fact is None:
            raise ResolutionError(f"{fact_id}: the named fact is not stored")
        facts.append(fact)

    if kind is ResolutionKind.EXTRACTION_ERROR:
        for fact in facts:
            if fact.status is FactStatus.REJECTED:
                continue
            if fact.status is not FactStatus.VERIFIED:
                raise ResolutionError(
                    f"{fact.fact_id}: a {fact.status.value} fact is not rejected; "
                    "correct an approved fact by supersession"
                )
    elif kind is ResolutionKind.RESTATEMENT:
        if successor_fact_id is None:
            raise ResolutionError("a restatement resolution needs the successor fact")
        if successor_fact_id in case.fact_ids:
            raise ResolutionError("the successor must be a fact outside the case")
        successor = store.get(successor_fact_id)
        if successor is None:
            raise ResolutionError(f"{successor_fact_id}: the successor is not stored")
        prior = facts[0]
        if successor.supersedes_fact_id != prior.fact_id:
            raise ResolutionError(
                f"{successor_fact_id} does not supersede {prior.fact_id}; "
                "write the correction first"
            )
        if prior.status is not FactStatus.SUPERSEDED:
            raise ResolutionError(
                f"{prior.fact_id}: the prior is {prior.status.value}, not superseded"
            )
    elif kind is ResolutionKind.BASIS:
        if basis is None:
            raise ResolutionError("a basis resolution needs the corrected basis")
        for fact in facts:
            if fact.basis is basis:
                raise ResolutionError(f"{fact.fact_id} already carries basis {basis.value}")
    else:
        if metric_version is None:
            raise ResolutionError(
                "a definition resolution needs the registry version that fixes it"
            )
        for fact in facts:
            if fact.registry_version >= metric_version:
                raise ResolutionError(
                    f"{fact.fact_id} already uses registry v{fact.registry_version}; "
                    f"a definition fix needs a later version than v{metric_version}"
                )

    resolution = ConflictResolution(
        resolution_id=_resolution_id(
            case.case_id,
            kind,
            decided_by,
            decided_at,
            reason,
            named,
            basis,
            successor_fact_id,
            metric_version,
        ),
        case_id=case.case_id,
        kind=kind,
        decided_by=decided_by,
        decided_at=decided_at,
        reason=reason,
        fact_ids=named,
        basis=basis,
        successor_fact_id=successor_fact_id,
        metric_version=metric_version,
    )

    if kind is ResolutionKind.EXTRACTION_ERROR:
        for fact in facts:
            if fact.status is FactStatus.VERIFIED:
                store.mark_rejected(fact.fact_id)
    return resolution


def unresolved_cases(
    cases: Iterable[ConflictCase], resolutions: Iterable[ConflictResolution]
) -> tuple[ConflictCase, ...]:
    """Cases with no recorded decision, oldest id first."""
    decided = {resolution.case_id for resolution in resolutions}
    return tuple(
        sorted(
            (case for case in cases if case.case_id not in decided),
            key=lambda case: str(case.case_id),
        )
    )


def assert_conflicts_resolved(
    cases: Iterable[ConflictCase], resolutions: Iterable[ConflictResolution]
) -> None:
    """A case with no human decision blocks export; two decisions are a defect."""
    decisions: dict[UUID, set[UUID]] = defaultdict(set)
    for resolution in resolutions:
        decisions[resolution.case_id].add(resolution.resolution_id)
    doubled = sorted(case_id for case_id, ids in decisions.items() if len(ids) > 1)
    if doubled:
        raise ResolutionError(
            "more than one decision for case(s): " + ", ".join(str(case_id) for case_id in doubled)
        )
    open_cases = tuple(case.case_id for case in unresolved_cases(cases, resolutions))
    if open_cases:
        raise ConflictUnresolved(open_cases)

# Resolution tracking with voting quorum
RESOLUTION_QUORUM_REQUIRED = 3
