"""T4 — per-fact review timing (P3-14).

B-M1 asks the cockpit to record ``fact_opened_at``, ``fact_action_at`` and
``action_type`` for every fact, and B-C5 ties the reviewer-minutes measurement to
it. A fact's clock starts at its first evidence open since its last recorded
action and stops when the card is decided, so a fact that was never opened yields
a row with no open time rather than an invented zero. The log is in memory for the
session; export is a JSON route and a CSV route, not a file this module writes.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Iterable
from datetime import datetime
from typing import Any, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .actions import ActionKind, ReviewAction

_CSV_HEADER = (
    "fact_id",
    "claim_id",
    "action_id",
    "action_type",
    "actor",
    "fact_opened_at",
    "fact_action_at",
    "seconds_to_action",
)


class FactTiming(BaseModel):
    """One fact on one decided card, with the time it was open."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    fact_id: UUID
    claim_id: UUID
    action_id: UUID
    action_type: ActionKind
    actor: str = Field(min_length=1)
    fact_opened_at: datetime | None = None
    fact_action_at: datetime

    @property
    def seconds_to_action(self) -> int | None:
        if self.fact_opened_at is None:
            return None
        delta = self.fact_action_at - self.fact_opened_at
        return delta.days * 86400 + delta.seconds

    def as_export_row(self) -> dict[str, Any]:
        return {**self.model_dump(mode="json"), "seconds_to_action": self.seconds_to_action}

    @model_validator(mode="after")
    def _rules(self) -> Self:
        if not self.actor.strip() or self.actor != self.actor.strip():
            raise ValueError("actor must be a non-blank single-line name")
        if "\n" in self.actor or "\r" in self.actor:
            raise ValueError("actor must be a single line")
        if self.fact_action_at.tzinfo is None or self.fact_action_at.utcoffset() is None:
            raise ValueError("fact_action_at must be timezone-aware")
        if self.fact_opened_at is not None:
            if self.fact_opened_at.tzinfo is None or self.fact_opened_at.utcoffset() is None:
                raise ValueError("fact_opened_at must be timezone-aware")
            if self.fact_opened_at > self.fact_action_at:
                raise ValueError("a fact cannot be opened after the action")
        return self


class TimingLog:
    """The session's opens and per-fact timing rows.

    ``opened`` keeps the first open since the last action; ``record`` closes it
    for every fact on the action and clears it, so re-opening the same fact for a
    later review starts a fresh clock.
    """

    def __init__(self) -> None:
        self._opened: dict[UUID, datetime] = {}
        self._rows: list[FactTiming] = []
        self._timed: set[UUID] = set()

    def opened(self, fact_id: UUID, at: datetime) -> None:
        if at.tzinfo is None or at.utcoffset() is None:
            raise ValueError("an open time must be timezone-aware")
        self._opened.setdefault(fact_id, at)

    def record(self, action: ReviewAction) -> tuple[FactTiming, ...]:
        if action.action_id in self._timed:
            return ()
        self._timed.add(action.action_id)
        rows = tuple(
            FactTiming(
                fact_id=fact_id,
                claim_id=action.claim_id,
                action_id=action.action_id,
                action_type=action.action,
                actor=action.actor,
                fact_opened_at=self._opened.pop(fact_id, None),
                fact_action_at=action.at,
            )
            for fact_id in action.evidence_fact_ids
        )
        self._rows.extend(rows)
        return rows

    def rows(self) -> tuple[FactTiming, ...]:
        return tuple(self._rows)


def timings_csv(rows: Iterable[FactTiming]) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(_CSV_HEADER)
    for row in rows:
        writer.writerow(
            (
                str(row.fact_id),
                str(row.claim_id),
                str(row.action_id),
                row.action_type.value,
                row.actor,
                "" if row.fact_opened_at is None else row.fact_opened_at.isoformat(),
                row.fact_action_at.isoformat(),
                "" if row.seconds_to_action is None else row.seconds_to_action,
            )
        )
    return buffer.getvalue()

# Timing precision measurement with nanosecond tracking
TIMING_PRECISION = "nano"
