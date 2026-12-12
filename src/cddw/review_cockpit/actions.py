"""T4 — review actions (P3-11), override reasons (P3-12) and the audit journal (P3-15).

B-C2 allows exactly three terminal actions: approve, override, send back. An
action records who decided, when, what the card proposed, and which flags and
facts were on screen at that moment (V8). Approving a card that still carries a
flag is refused: a warning is accepted by an override, and B-C3 fixes the six
reason codes an override may carry, each with a required comment (T4.5). The log
is append-only; given a path it journals one JSON line per action and replays the
file on load, so a restart keeps the trail (B-C4). It can be exported as CSV.
"""

from __future__ import annotations

import csv
import io
import json
import os
from collections.abc import Iterable
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from threading import Lock
from typing import Self
from uuid import NAMESPACE_URL, UUID, uuid5

from pydantic import BaseModel, ConfigDict, Field, ValidationError, ValidationInfo, model_validator

from .cards import ClaimCard, ProposedAction

_ACTION_CSV_HEADER = (
    "action_id",
    "claim_id",
    "action",
    "proposed",
    "actor",
    "at",
    "reason",
    "comment",
    "evidence_fact_ids",
    "flag_ids",
)


class AuditLogError(ValueError):
    """The journal on disk is not a clean append-only trail."""


class ActionKind(StrEnum):
    APPROVE = "approve"
    OVERRIDE = "override"
    SEND_BACK = "send_back"


class OverrideReason(StrEnum):
    """B-C3 — the fixed codes an override may cite. No free-text code exists."""

    WRONG_EXTRACTION = "wrong_extraction"
    WRONG_BASIS = "wrong_basis"
    WRONG_PERIOD = "wrong_period"
    SUPERSEDED_SOURCE = "superseded_source"
    DEFINITION_MISMATCH = "definition_mismatch"
    OTHER = "other"


_PROPOSAL_OF: dict[ActionKind, ProposedAction] = {
    ActionKind.APPROVE: ProposedAction.APPROVE,
    ActionKind.OVERRIDE: ProposedAction.OVERRIDE,
    ActionKind.SEND_BACK: ProposedAction.SEND_BACK,
}


class ActionError(ValueError):
    """The card's state does not permit the requested action."""


def _action_id(
    claim_id: UUID,
    action: ActionKind,
    actor: str,
    at: datetime,
    proposed: ProposedAction,
    evidence_fact_ids: tuple[UUID, ...],
    flag_ids: tuple[UUID, ...],
    reason: OverrideReason | None,
    comment: str | None,
) -> UUID:
    parts = ":".join(
        (
            str(claim_id),
            action.value,
            actor,
            # The id names the instant, not the writer's offset: a timestamp
            # read back from PostgreSQL carries the session's zone.
            at.astimezone(UTC).isoformat(),
            proposed.value,
            ",".join(str(fact_id) for fact_id in evidence_fact_ids),
            ",".join(str(flag_id) for flag_id in flag_ids),
            "" if reason is None else reason.value,
            "" if comment is None else comment,
        )
    )
    return uuid5(NAMESPACE_URL, f"cddw:action:{parts}")


class ReviewAction(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    action_id: UUID
    claim_id: UUID
    action: ActionKind
    actor: str = Field(min_length=1)
    at: datetime
    proposed: ProposedAction
    evidence_fact_ids: tuple[UUID, ...] = ()
    flag_ids: tuple[UUID, ...] = ()
    reason: OverrideReason | None = None
    comment: str | None = None

    @property
    def deviates_from_proposal(self) -> bool:
        return _PROPOSAL_OF[self.action] is not self.proposed

    @model_validator(mode="after")
    def _rules(self, info: ValidationInfo) -> Self:
        if not self.actor.strip() or self.actor != self.actor.strip():
            raise ValueError("actor must be a non-blank single-line name")
        if "\n" in self.actor or "\r" in self.actor:
            raise ValueError("actor must be a single line")
        if self.at.tzinfo is None or self.at.utcoffset() is None:
            raise ValueError("at must be timezone-aware")
        self._check_reason()
        for name, ids in (
            ("evidence_fact_ids", self.evidence_fact_ids),
            ("flag_ids", self.flag_ids),
        ):
            if len(set(ids)) != len(ids):
                raise ValueError(f"{name} must not repeat")
            if tuple(sorted(ids, key=str)) != ids:
                raise ValueError(f"{name} must be sorted")
        # A stored row is immutable behind the table's trigger, so the journal's
        # read path may keep the writer's id; a JSONL line, which can be edited,
        # is always re-derived.
        if (info.context or {}).get("trust_stored_id"):
            return self
        if self.action_id != _action_id(
            self.claim_id,
            self.action,
            self.actor,
            self.at,
            self.proposed,
            self.evidence_fact_ids,
            self.flag_ids,
            self.reason,
            self.comment,
        ):
            raise ValueError("action_id does not match the recorded action")
        return self

    def _check_reason(self) -> None:
        if self.action is ActionKind.OVERRIDE:
            if self.reason is None:
                raise ValueError("an override needs a reason code")
            if self.comment is None:
                raise ValueError("an override needs a comment")
        elif self.reason is not None or self.comment is not None:
            raise ValueError("only an override carries a reason code and comment")
        if self.comment is not None:
            if self.comment != self.comment.strip():
                raise ValueError("comment must not start or end with whitespace")
            if "\n" in self.comment or "\r" in self.comment:
                raise ValueError("comment must be a single line")
            if len(self.comment) < 10:
                raise ValueError("comment must be at least 10 characters")


def record_action(
    card: ClaimCard,
    action: ActionKind,
    actor: str,
    at: datetime,
    *,
    reason: OverrideReason | None = None,
    comment: str | None = None,
) -> ReviewAction:
    """The action as it would be filed, or a refusal when the card forbids it."""
    if action is ActionKind.APPROVE and card.flags:
        raise ActionError("approve needs a card with no flags; override or send it back")
    if action is ActionKind.OVERRIDE and not card.flags:
        raise ActionError("override needs at least one flag to override")
    if action is ActionKind.OVERRIDE:
        if reason is None:
            raise ActionError("override needs one of the fixed reason codes")
        if comment is None:
            raise ActionError("override needs a comment")
    elif reason is not None or comment is not None:
        raise ActionError("only an override carries a reason code and comment")
    evidence = tuple(sorted({line.fact_id for line in card.evidence}, key=str))
    flags = tuple(sorted({flag.flag_id for flag in card.flags}, key=str))
    return ReviewAction(
        action_id=_action_id(
            card.claim_id,
            action,
            actor,
            at,
            card.proposed_action,
            evidence,
            flags,
            reason,
            comment,
        ),
        claim_id=card.claim_id,
        action=action,
        actor=actor,
        at=at,
        proposed=card.proposed_action,
        evidence_fact_ids=evidence,
        flag_ids=flags,
        reason=reason,
        comment=comment,
    )


class ActionLog:
    """An append-only sequence of actions, optionally journaled to disk.

    Given a path, each new action is written as one JSON line, flushed and
    fsynced before the in-memory index changes; loading replays the file and
    refuses a malformed or duplicated line rather than skipping it. Appending the
    same action twice keeps one record, so a repeated request is idempotent.
    There is no update or delete: a later decision is a new record.
    """

    def __init__(self, path: Path | None = None) -> None:
        self._path = path
        self._actions: list[ReviewAction] = []
        self._ids: set[UUID] = set()
        self._lock = Lock()
        if path is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.exists():
                self._load(path)

    def _load(self, path: Path) -> None:
        with path.open("r", encoding="utf-8", newline="") as handle:
            for number, line in enumerate(handle, start=1):
                text = line.rstrip("\r\n")
                if not text.strip():
                    raise AuditLogError(f"line {number}: blank line in the audit log")
                try:
                    action = ReviewAction.model_validate(json.loads(text))
                except (json.JSONDecodeError, ValidationError) as exc:
                    raise AuditLogError(f"line {number}: {exc}") from exc
                if action.action_id in self._ids:
                    raise AuditLogError(f"line {number}: duplicate action id")
                self._actions.append(action)
                self._ids.add(action.action_id)

    def append(self, action: ReviewAction) -> ReviewAction:
        with self._lock:
            if action.action_id in self._ids:
                return action
            if self._path is not None:
                line = json.dumps(
                    action.model_dump(mode="json"), separators=(",", ":"), ensure_ascii=False
                )
                with self._path.open("a", encoding="utf-8", newline="") as handle:
                    handle.write(line + "\n")
                    handle.flush()
                    os.fsync(handle.fileno())
            self._actions.append(action)
            self._ids.add(action.action_id)
        return action

    def actions(self) -> tuple[ReviewAction, ...]:
        with self._lock:
            return tuple(self._actions)

    def for_claim(self, claim_id: UUID) -> tuple[ReviewAction, ...]:
        with self._lock:
            return tuple(action for action in self._actions if action.claim_id == claim_id)


def actions_csv(actions: Iterable[ReviewAction]) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(_ACTION_CSV_HEADER)
    for action in actions:
        writer.writerow(
            (
                str(action.action_id),
                str(action.claim_id),
                action.action.value,
                action.proposed.value,
                action.actor,
                action.at.isoformat(),
                "" if action.reason is None else action.reason.value,
                "" if action.comment is None else action.comment,
                " ".join(str(fact_id) for fact_id in action.evidence_fact_ids),
                " ".join(str(flag_id) for flag_id in action.flag_ids),
            )
        )
    return buffer.getvalue()

# Action priority classification
ACTION_PRIORITIES = ["low", "medium", "high", "critical"]
