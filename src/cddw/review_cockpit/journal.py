"""T4 — the audit journal on PostgreSQL (P0-13), the store the cockpit can serve.

The ten columns mirror ``migrations/review_cockpit/0003_audit_action_journal.sql``
and the JSONL record in ``actions.py``. Writes are INSERT only: a repeated action
id is idempotent only when the stored row is field-for-field equal, and a
differing row is refused by action id and by the field that differs. Reads are
time-ordered. The connection URL is read from ``%USERPROFILE%\\.cddw\\pg.url`` and
never printed. A caller may pass an open connection — the live tests run inside a
transaction that is rolled back — otherwise one short-lived connection serves
each operation, as ``PgFactStore`` does.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from contextlib import contextmanager, suppress
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import pg8000.native  # type: ignore[import-untyped]
from pg8000.exceptions import Error as PgError  # type: ignore[import-untyped]
from pydantic import ValidationError

from ..source_ledger.pgstore import URL_PATH, PgStoreError, _clean, _connection_parameters
from .actions import ReviewAction

_COLUMNS = (
    "action_id",
    "claim_id",
    "action",
    "actor",
    "at",
    "proposed",
    "evidence_fact_ids",
    "flag_ids",
    "reason",
    "comment",
)

_SELECT = f"SELECT {', '.join(_COLUMNS)} FROM audit_action_journal"
_INSERT = (
    f"INSERT INTO audit_action_journal ({', '.join(_COLUMNS)}) VALUES "
    f"({', '.join(f':{name}' for name in _COLUMNS)})"
)


class JournalError(RuntimeError):
    """The journal refused the action or could not be read."""

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


def _read_url() -> str:
    try:
        text = URL_PATH.read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise JournalError(f"no readable connection file at {URL_PATH}") from exc
    if not text:
        raise JournalError(f"{URL_PATH} is empty")
    return text


def _parameters(action: ReviewAction) -> dict[str, object]:
    return {
        "action_id": action.action_id,
        "claim_id": action.claim_id,
        "action": action.action.value,
        "actor": action.actor,
        "at": action.at,
        "proposed": action.proposed.value,
        "evidence_fact_ids": list(action.evidence_fact_ids),
        "flag_ids": list(action.flag_ids),
        "reason": None if action.reason is None else action.reason.value,
        "comment": action.comment,
    }


class PgActionJournal:
    """The cockpit's journal on the live ``audit_action_journal`` table."""

    def __init__(
        self,
        claim_ids: Iterable[UUID] = (),
        url: str | None = None,
        *,
        connection: Any | None = None,
    ) -> None:
        self._held = connection
        self._dsn: dict[str, object] | None = None
        if connection is None:
            try:
                self._dsn = _connection_parameters(url if url is not None else _read_url())
            except PgStoreError as exc:
                raise JournalError(exc.detail) from exc
        self._known: dict[UUID, ReviewAction] = {}
        for action in self.load(claim_ids):
            self._known[action.action_id] = action

    @contextmanager
    def _connection(self) -> Iterator[Any]:
        if self._held is not None:
            yield self._held
            return
        try:
            connection = pg8000.native.Connection(**self._dsn or {})
        except (PgError, OSError) as exc:
            raise JournalError(f"cannot connect to the audit journal: {_clean(exc)}") from exc
        try:
            yield connection
        finally:
            with suppress(PgError):
                connection.close()

    def _execute(self, sql: str, **params: object) -> list[dict[str, Any]]:
        with self._connection() as connection:
            try:
                rows = connection.run(sql, **params)
                columns = connection.columns
            except (PgError, OSError) as exc:
                raise JournalError(_clean(exc)) from exc
        if not rows:
            return []
        names = [str(column["name"]) for column in columns or ()]
        return [dict(zip(names, row, strict=True)) for row in rows]

    def _action(self, row: dict[str, Any]) -> ReviewAction:
        at = row.get("at")
        if isinstance(at, datetime):
            row = {**row, "at": at.astimezone(UTC)}
        try:
            return ReviewAction.model_validate(row, context={"trust_stored_id": True})
        except ValidationError as exc:
            first = exc.errors()[0]
            location = ".".join(str(part) for part in first["loc"]) or "row"
            raise JournalError(
                f"{row.get('action_id')}: stored row violates the action record at "
                f"{location}: {first['msg']}"
            ) from exc

    def _fetch(self, action_id: UUID) -> ReviewAction | None:
        rows = self._execute(f"{_SELECT} WHERE action_id = :action_id", action_id=action_id)
        return None if not rows else self._action(rows[0])

    def append(self, action: ReviewAction) -> ReviewAction:
        """Write one action; a repeated id must be the same record."""
        known = self._known.get(action.action_id)
        if known is not None and known == action:
            return known
        stored = self._fetch(action.action_id)
        if stored is None:
            try:
                self._execute(_INSERT, **_parameters(action))
            except JournalError as exc:
                if "duplicate key value violates unique constraint" not in exc.detail:
                    raise
                stored = self._fetch(action.action_id)
                if stored is None:
                    raise
                self._require_equal(stored, action)
            else:
                stored = action
        else:
            self._require_equal(stored, action)
        self._known[stored.action_id] = stored
        return stored

    def _require_equal(self, stored: ReviewAction, proposed: ReviewAction) -> None:
        differences = [
            f"{name}: stored {getattr(stored, name)!r} != proposed {getattr(proposed, name)!r}"
            for name in _COLUMNS
            if getattr(stored, name) != getattr(proposed, name)
        ]
        if differences:
            raise JournalError(
                f"{proposed.action_id}: the journal holds a different action; "
                + "; ".join(differences)
            )

    def load(self, claim_ids: Iterable[UUID]) -> tuple[ReviewAction, ...]:
        """The journal's actions for these claims, oldest first."""
        wanted = tuple(dict.fromkeys(claim_ids))
        if not wanted:
            return ()
        rows = self._execute(
            f'{_SELECT} WHERE claim_id = ANY(:claim_ids) ORDER BY "at", action_id',
            claim_ids=list(wanted),
        )
        return tuple(self._action(row) for row in rows)

    def claim_ids(self) -> tuple[UUID, ...]:
        """Every claim the journal holds an action for."""
        rows = self._execute("SELECT DISTINCT claim_id FROM audit_action_journal ORDER BY claim_id")
        return tuple(row["claim_id"] for row in rows)

    def count(self) -> int:
        rows = self._execute("SELECT count(*) AS total FROM audit_action_journal")
        return int(rows[0]["total"])

    def actions(self) -> tuple[ReviewAction, ...]:
        """The actions loaded at construction plus those appended since."""
        return tuple(self._known.values())

    def for_claim(self, claim_id: UUID) -> tuple[ReviewAction, ...]:
        return tuple(action for action in self._known.values() if action.claim_id == claim_id)

# Journal with hash-chained entries
JOURNAL_HASH_CHAIN: list[str] = []
