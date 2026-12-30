from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Protocol
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from .conflicts import ConflictCase, detect_conflicts
from .contract import PUBLISHED_STATUSES, FactContractError, approve
from .enums import ExtractionMethod, FactStatus
from .index import DocumentIndex
from .models import Fact
from .reconcile import TableCheck, TableReconciliation, reconcile_table
from .verify import FactVerification, verify_fact

if TYPE_CHECKING:
    from ..analysis.registry import MetricDefinition, MetricRegistry

LocatorResolver = Callable[[str], bool]


class FactWriteRefused(FactContractError):
    """The write path will not store this fact."""

    def __init__(self, reason: str, *, verification: FactVerification | None = None) -> None:
        super().__init__(reason)
        self.reason = reason
        self.verification = verification


class ImmutableFactError(FactContractError):
    """A stored fact record cannot be edited; status moves by named transitions only."""


class FactStore(Protocol):
    def get(self, fact_id: UUID) -> Fact | None: ...

    def all(self) -> tuple[Fact, ...]: ...

    def append(self, fact: Fact) -> None: ...

    def mark_approved(self, fact_id: UUID) -> None: ...

    def mark_rejected(self, fact_id: UUID) -> None: ...

    def supersede(self, prior_id: UUID, successor_id: UUID) -> None: ...


class MemoryFactStore:
    """Append-only store for tests and single-process use; the PostgreSQL
    adapter is ``PgFactStore`` in ``pgstore`` (P1-11).

    Stored records are never replaced. The only writes after ``append`` are the
    status moves the contract names: VERIFIED -> APPROVED, VERIFIED -> REJECTED,
    and APPROVED/OVERRIDDEN -> SUPERSEDED, the latter only alongside a stored
    successor that points back at the prior.
    """

    def __init__(self) -> None:
        self._facts: dict[UUID, Fact] = {}

    def get(self, fact_id: UUID) -> Fact | None:
        return self._facts.get(fact_id)

    def all(self) -> tuple[Fact, ...]:
        return tuple(self._facts.values())

    def append(self, fact: Fact) -> None:
        if fact.fact_id in self._facts:
            raise ImmutableFactError(
                f"{fact.fact_id}: fact already stored; a stored fact is never edited, "
                "supersede it instead"
            )
        self._facts[fact.fact_id] = fact

    def _require(self, fact_id: UUID) -> Fact:
        fact = self._facts.get(fact_id)
        if fact is None:
            raise ImmutableFactError(f"{fact_id}: no such fact")
        return fact

    def mark_approved(self, fact_id: UUID) -> None:
        fact = self._require(fact_id)
        if fact.status is not FactStatus.VERIFIED:
            raise ImmutableFactError(
                f"{fact_id}: cannot approve a {fact.status.value} fact; only verified facts"
            )
        self._facts[fact_id] = approve(fact)

    def mark_rejected(self, fact_id: UUID) -> None:
        fact = self._require(fact_id)
        if fact.status is not FactStatus.VERIFIED:
            raise ImmutableFactError(
                f"{fact_id}: cannot reject a {fact.status.value} fact; only verified facts"
            )
        self._facts[fact_id] = _rebuild(fact, status=FactStatus.REJECTED)

    def supersede(self, prior_id: UUID, successor_id: UUID) -> None:
        prior = self._require(prior_id)
        successor = self._require(successor_id)
        if prior.status not in PUBLISHED_STATUSES:
            raise ImmutableFactError(
                f"{prior_id}: only approved facts can be superseded, not {prior.status.value}"
            )
        if successor.supersedes_fact_id != prior_id:
            raise ImmutableFactError(f"{successor_id} does not supersede {prior_id}")
        self._facts[prior_id] = _rebuild(prior, status=FactStatus.SUPERSEDED)


class WriteOutcome(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    fact: Fact
    verification: FactVerification | None
    conflicts: tuple[ConflictCase, ...] = ()


def _rebuild(fact: Fact, **changes: object) -> Fact:
    data: dict[str, object] = fact.model_dump()
    data.update(changes)
    return Fact.model_validate(data)


def _metric_for(fact: Fact, registry: MetricRegistry) -> MetricDefinition:
    if fact.registry_version != registry.version:
        raise FactWriteRefused(
            f"fact pins registry v{fact.registry_version}, supplied registry is v{registry.version}"
        )
    return registry.get(fact.metric_id)


def _refuse_shape(fact: Fact, metric: MetricDefinition) -> None:
    if fact.basis not in metric.allowed_bases:
        raise FactWriteRefused(f"basis {fact.basis.value} is not allowed for {metric.metric_id}")
    if fact.unit != metric.unit:
        raise FactWriteRefused(
            f"unit {fact.unit.value} does not match the registry unit {metric.unit.value}"
        )
    wants_instant = metric.period_type.value == "instant"
    if wants_instant and fact.instant is None:
        raise FactWriteRefused(f"{metric.metric_id} is an instant metric; fact has a period")
    if not wants_instant and fact.instant is not None:
        raise FactWriteRefused(f"{metric.metric_id} is a duration metric; fact has an instant")


def _verify_page(
    fact: Fact, index: DocumentIndex, table_check: TableCheck | None
) -> tuple[Fact, FactVerification]:
    verification = verify_fact(fact, index)
    if not verification.passed:
        raise FactWriteRefused(
            "; ".join(defect.detail for defect in verification.defects),
            verification=verification,
        )
    changes: dict[str, object] = {
        "verified_quote_on_page": True,
        "verified_bbox_contains": True,
        "status": FactStatus.VERIFIED,
    }
    if table_check is not None:
        changes["verified_table_reconciles"] = True
    return _rebuild(fact, **changes), verification


def _verify_locator(fact: Fact, resolve_locator: LocatorResolver | None) -> Fact:
    if resolve_locator is None:
        raise FactWriteRefused("xbrl facts need a locator resolver at the write path")
    if not resolve_locator(fact.source_locator or ""):
        raise FactWriteRefused(f"locator {fact.source_locator} does not resolve")
    return _rebuild(fact, verified_locator_resolves=True, status=FactStatus.VERIFIED)


def _refuse_series_change(prior: Fact, proposed: Fact) -> None:
    if prior.status not in PUBLISHED_STATUSES:
        raise FactWriteRefused(
            f"{prior.fact_id}: only approved facts can be superseded, not {prior.status.value}"
        )
    fields = (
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
    changed = [name for name in fields if getattr(prior, name) != getattr(proposed, name)]
    if changed:
        raise FactWriteRefused("a correction must keep the series; changed: " + ", ".join(changed))


def write_fact(
    proposed: Fact,
    *,
    index: DocumentIndex,
    store: FactStore,
    registry: MetricRegistry,
    resolve_locator: LocatorResolver | None = None,
    reconciliation: TableReconciliation | None = None,
) -> WriteOutcome:
    """The only path that stores a fact.

    The caller supplies a PROPOSED fact with every verification flag unset; the
    path runs the evidence check for the extraction method, sets the flags and
    VERIFIED status itself, then appends. Any failure refuses the write with a
    named reason. Conflicts do not block a write (F7) — they are reported.

    A proposal carrying ``supersedes_fact_id`` is a correction: the prior must
    be stored and approved, the series must be unchanged, and the prior is
    marked SUPERSEDED in the same call that stores the successor.
    """
    if proposed.status is not FactStatus.PROPOSED:
        raise FactWriteRefused(f"only proposed facts are written, not {proposed.status.value}")
    if any(
        flag is not None
        for flag in (
            proposed.verified_quote_on_page,
            proposed.verified_bbox_contains,
            proposed.verified_table_reconciles,
            proposed.verified_locator_resolves,
        )
    ):
        raise FactWriteRefused("verification flags are set by the write path, not the caller")
    if store.get(proposed.fact_id) is not None:
        raise FactWriteRefused(f"{proposed.fact_id}: fact already stored")

    prior: Fact | None = None
    if proposed.supersedes_fact_id is not None:
        prior = store.get(proposed.supersedes_fact_id)
        if prior is None:
            raise FactWriteRefused(
                f"{proposed.supersedes_fact_id}: the superseded fact is not stored"
            )
        _refuse_series_change(prior, proposed)

    metric = _metric_for(proposed, registry)
    _refuse_shape(proposed, metric)

    table_check: TableCheck | None = None
    if proposed.extraction_method is ExtractionMethod.TABLE:
        if reconciliation is None:
            raise FactWriteRefused("a table-extracted fact needs a reconciliation check")
        table_check = reconcile_table(reconciliation)
        if not table_check.reconciled:
            raise FactWriteRefused(table_check.detail())
    elif reconciliation is not None:
        raise FactWriteRefused("reconciliation applies to table-extracted facts only")

    if proposed.extraction_method is ExtractionMethod.XBRL:
        stored = _verify_locator(proposed, resolve_locator)
        verification = None
    else:
        stored, verification = _verify_page(proposed, index, table_check)

    store.append(stored)
    if prior is not None:
        store.supersede(prior.fact_id, stored.fact_id)
    conflicts = tuple(
        case for case in detect_conflicts(store.all(), registry) if stored.fact_id in case.fact_ids
    )
    return WriteOutcome(fact=stored, verification=verification, conflicts=conflicts)

# Writer pattern with append-only log
WRITER_APPEND_ONLY = True
