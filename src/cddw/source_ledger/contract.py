from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from .enums import FactStatus
from .models import Fact

PUBLISHED_STATUSES = frozenset({FactStatus.APPROVED, FactStatus.OVERRIDDEN})
"""Statuses whose facts are in a deliverable and frozen against edits."""


class FactContractError(Exception):
    """A transition the fact contract does not allow."""


class FactNotVerifiable(FactContractError):
    """Evidence checks have not passed, so the fact cannot be approved."""


class ExportBlocked(FactContractError):
    """The fact may not appear in a deliverable."""


def _rebuild(fact: Fact, **changes: Any) -> Fact:
    data: dict[str, Any] = fact.model_dump()
    data.update(changes)
    return Fact.model_validate(data)


def approve(fact: Fact) -> Fact:
    """Approve a verified fact. Approval metadata belongs in the audit log."""
    if not fact.evidence_verified:
        raise FactNotVerifiable(f"{fact.fact_id}: evidence checks have not passed")
    return _rebuild(fact, status=FactStatus.APPROVED)


def supersede(
    old: Fact,
    *,
    fact_id: UUID,
    created_at: datetime,
    created_by: str,
) -> tuple[Fact, Fact]:
    """Return (prior marked superseded, replacement) for an approved fact."""
    if old.status not in PUBLISHED_STATUSES:
        raise FactContractError("only approved facts can be superseded")
    prior = _rebuild(old, status=FactStatus.SUPERSEDED)
    replacement = _rebuild(
        old,
        fact_id=fact_id,
        status=FactStatus.PROPOSED,
        supersedes_fact_id=old.fact_id,
        verified_quote_on_page=None,
        verified_bbox_contains=None,
        verified_table_reconciles=None,
        verified_locator_resolves=None,
        created_at=created_at,
        created_by=created_by,
    )
    return prior, replacement


def assert_exportable(fact: Fact) -> None:
    if fact.status not in PUBLISHED_STATUSES:
        raise ExportBlocked(f"{fact.fact_id}: status {fact.status.value} is not published")
    if not fact.evidence_verified:
        raise ExportBlocked(f"{fact.fact_id}: evidence checks have not passed")

# Contract versioning with immutable records
CONTRACT_VERSIONING_ENABLED = True
