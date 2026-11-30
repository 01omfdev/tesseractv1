"""P0-13 — the audit journal on PostgreSQL, live and self-cleaning.

Every proof insert runs inside one transaction that is rolled back, and each
refused statement is attempted behind a savepoint. The count is asserted from a
second connection before and after each test, and the module records the live
count at its start and asserts it again at its end, so a run leaves the journal
byte-identical. ``eval/reports/p0-audit-db.md`` holds the SQL and the errors.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import runpy
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pg8000.native  # type: ignore[import-untyped]
import pytest
from pg8000.exceptions import DatabaseError  # type: ignore[import-untyped]

from cddw.review_cockpit import (
    ActionKind,
    ClaimCard,
    JournalError,
    OverrideReason,
    PgActionJournal,
    ProposedAction,
    ReviewAction,
)
from cddw.review_cockpit.actions import _action_id
from cddw.review_cockpit.api import Request, handle_request
from cddw.source_ledger.pgstore import PgStoreError, _connection_parameters

ROOT = Path(__file__).resolve().parents[2]
URL_FILE = Path(os.environ.get("USERPROFILE", str(Path.home()))) / ".cddw" / "pg.url"
sys.path.insert(0, str(ROOT / "scripts"))
_EXPORT = runpy.run_path(str(ROOT / "scripts" / "audit_export.py"))
export_actions = _EXPORT["export_actions"]
ExportError = _EXPORT["ExportError"]

AT = datetime(2026, 11, 23, 12, 0, tzinfo=UTC)
_PROPOSED = {
    ActionKind.APPROVE: ProposedAction.APPROVE,
    ActionKind.OVERRIDE: ProposedAction.OVERRIDE,
    ActionKind.SEND_BACK: ProposedAction.SEND_BACK,
}


@pytest.fixture(scope="module")
def connect() -> Callable[[], Any]:
    if not URL_FILE.is_file():
        pytest.skip(f"no {URL_FILE.name} at {URL_FILE.parent}; a skip is not evidence")
    try:
        url = URL_FILE.read_text(encoding="utf-8").strip()
        if not url:
            pytest.skip("the connection file is empty; a skip is not evidence")
        parameters = _connection_parameters(url)
    except (OSError, PgStoreError) as exc:
        pytest.skip(f"the live database is not available: {exc}")

    def make() -> Any:
        return pg8000.native.Connection(**parameters)

    return make


@pytest.fixture(scope="module", autouse=True)
def baseline(connect: Callable[[], Any]) -> Iterator[int]:
    before = _count(connect)
    yield before
    assert _count(connect) == before, "the live audit journal changed during the module"


@contextmanager
def _transaction(connect: Callable[[], Any]) -> Iterator[Any]:
    connection = connect()
    connection.run("BEGIN")
    try:
        yield connection
    finally:
        try:
            connection.run("ROLLBACK")
        finally:
            connection.close()


def _count(connect: Callable[[], Any]) -> int:
    connection = connect()
    try:
        rows = connection.run("SELECT count(*) FROM audit_action_journal")
    finally:
        connection.close()
    return int(rows[0][0])


def _refused(connection: Any, sql: str, **params: object) -> str:
    connection.run("SAVEPOINT probe")
    with pytest.raises(DatabaseError) as caught:
        connection.run(sql, **params)
    connection.run("ROLLBACK TO SAVEPOINT probe")
    return str(caught.value)


def make_action(
    claim_id: UUID,
    *,
    kind: ActionKind = ActionKind.APPROVE,
    actor: str = "probe",
    at: datetime = AT,
    reason: OverrideReason | None = None,
    comment: str | None = None,
) -> ReviewAction:
    proposed = _PROPOSED[kind]
    return ReviewAction(
        action_id=_action_id(claim_id, kind, actor, at, proposed, (), (), reason, comment),
        claim_id=claim_id,
        action=kind,
        actor=actor,
        at=at,
        proposed=proposed,
        evidence_fact_ids=(),
        flag_ids=(),
        reason=reason,
        comment=comment,
    )


def test_appending_the_same_action_twice_keeps_one_row(
    connect: Callable[[], Any], baseline: int
) -> None:
    action = make_action(uuid4())
    with _transaction(connect) as connection:
        journal = PgActionJournal(connection=connection)
        assert journal.count() == baseline

        assert journal.append(action) == action
        assert journal.append(action) == action

        assert journal.count() == baseline + 1
        rows = connection.run(
            "SELECT count(*) FROM audit_action_journal WHERE action_id = :action_id",
            action_id=action.action_id,
        )
        assert rows == [[1]]

    assert _count(connect) == baseline


def test_a_changed_duplicate_is_refused_by_name_and_field(
    connect: Callable[[], Any], baseline: int
) -> None:
    action = make_action(uuid4())
    with _transaction(connect) as connection:
        journal = PgActionJournal(connection=connection)
        journal.append(action)
        changed = action.model_copy(update={"actor": "mallory"})

        with pytest.raises(JournalError, match="different action") as caught:
            journal.append(changed)

        assert str(action.action_id) in str(caught.value)
        assert "actor:" in str(caught.value)
        assert "mallory" in str(caught.value)
        assert journal.count() == baseline + 1

    assert _count(connect) == baseline


def test_load_returns_equal_records_in_time_order(
    connect: Callable[[], Any], baseline: int
) -> None:
    claim = uuid4()
    oldest = make_action(claim, actor="first", at=AT)
    middle = make_action(claim, actor="second", at=AT + timedelta(minutes=1))
    newest = make_action(claim, actor="third", at=AT + timedelta(minutes=2))
    with _transaction(connect) as connection:
        journal = PgActionJournal(connection=connection)
        for action in (newest, oldest, middle):
            journal.append(action)

        loaded = PgActionJournal(claim_ids=(claim,), connection=connection).load((claim,))

        assert [action.actor for action in loaded] == ["first", "second", "third"]
        assert loaded == (oldest, middle, newest)

    assert _count(connect) == baseline


def test_update_and_delete_are_refused_by_the_trigger(
    connect: Callable[[], Any], baseline: int
) -> None:
    action = make_action(uuid4())
    with _transaction(connect) as connection:
        journal = PgActionJournal(connection=connection)
        journal.append(action)

        update = _refused(
            connection,
            "UPDATE audit_action_journal SET actor = 'tampered' WHERE action_id = :action_id",
            action_id=action.action_id,
        )
        delete = _refused(
            connection,
            "DELETE FROM audit_action_journal WHERE action_id = :action_id",
            action_id=action.action_id,
        )

        assert "audit rows are append-only: UPDATE is refused" in update
        assert "audit rows are append-only: DELETE is refused" in delete
        found = connection.run(
            "SELECT actor FROM audit_action_journal WHERE action_id = :action_id",
            action_id=action.action_id,
        )
        assert found == [["probe"]]

    assert _count(connect) == baseline


def test_the_export_carries_the_journal_rows_for_the_probe_claims(
    connect: Callable[[], Any], baseline: int
) -> None:
    first, second = uuid4(), uuid4()
    probes = (
        make_action(first, at=AT),
        make_action(
            second,
            kind=ActionKind.OVERRIDE,
            at=AT + timedelta(minutes=1),
            reason=OverrideReason.WRONG_EXTRACTION,
            comment="the extractor read the wrong column",
        ),
        make_action(second, kind=ActionKind.SEND_BACK, at=AT + timedelta(minutes=2)),
    )
    with _transaction(connect) as connection:
        journal = PgActionJournal(connection=connection)
        for action in probes:
            journal.append(action)

        result = export_actions(journal, journal.claim_ids())

        assert result.actions == journal.load(journal.claim_ids())
        assert {
            action.action_id for action in result.actions if action.claim_id in {first, second}
        } == {action.action_id for action in probes}
        assert result.sha256 == hashlib.sha256(result.csv_text.encode("utf-8")).hexdigest()
        rows = list(csv.reader(io.StringIO(result.csv_text)))
        assert len(rows) == len(result.actions) + 1

    assert _count(connect) == baseline


def test_an_action_for_a_foreign_claim_refuses_the_export(
    connect: Callable[[], Any], baseline: int
) -> None:
    inside, outside = uuid4(), uuid4()
    with _transaction(connect) as connection:
        journal = PgActionJournal(connection=connection)
        journal.append(make_action(inside))
        allowed = journal.claim_ids()
        journal.append(make_action(outside))

        with pytest.raises(ExportError, match="outside the supplied set") as caught:
            export_actions(journal, allowed)

        assert str(outside) in str(caught.value)

    assert _count(connect) == baseline


def test_a_malformed_id_is_refused(connect: Callable[[], Any], baseline: int) -> None:
    with _transaction(connect) as connection:
        journal = PgActionJournal(connection=connection)

        with pytest.raises(JournalError) as caught:
            journal.load(("not-a-uuid",))
        assert "uuid" in str(caught.value).lower()

    with _transaction(connect) as connection:
        message = _refused(
            connection,
            "INSERT INTO audit_action_journal"
            ' (action_id, claim_id, action, actor, "at", proposed, evidence_fact_ids)'
            " VALUES (:action_id, :claim_id, 'approve', 'probe', now(), 'approve',"
            " ARRAY['not-a-uuid']::uuid[])",
            action_id=uuid4(),
            claim_id=uuid4(),
        )
        assert 'invalid input syntax for type uuid: "not-a-uuid"' in message

    assert _count(connect) == baseline


def test_the_cockpit_write_and_read_paths_share_the_journal(
    connect: Callable[[], Any], baseline: int
) -> None:
    claim = uuid4()
    card = ClaimCard(
        claim_id=claim,
        section_id="probe",
        occurrence=1,
        assertion="A probe claim used to exercise the cockpit wire.",
        supported=True,
        proposed_action=ProposedAction.APPROVE,
        proposal_reason="no flags",
    )
    with _transaction(connect) as connection:
        journal = PgActionJournal((claim,), connection=connection)
        response = handle_request(
            Request(
                "POST",
                f"/cards/{claim}/actions",
                json.dumps({"action": "approve", "actor": "probe-reviewer"}).encode(),
            ),
            (card,),
            None,
            journal,
        )

        assert response.status == 201
        written = connection.run(
            "SELECT count(*) FROM audit_action_journal WHERE claim_id = :claim_id",
            claim_id=claim,
        )
        assert written == [[1]]

        restarted = PgActionJournal((claim,), connection=connection)
        listed = handle_request(Request("GET", "/actions"), (card,), None, restarted)
        assert [item["action_id"] for item in listed.body["actions"]] == [
            response.body["action"]["action_id"]
        ]
        exported = handle_request(Request("GET", "/actions.csv"), (card,), None, restarted)
        lines = exported.body.decode().splitlines()
        assert len(lines) == 2
        assert "probe-reviewer" in lines[1]
        audit = handle_request(Request("GET", "/audit"), (card,), None, restarted)
        assert "probe-reviewer" in audit.body.decode()

    assert _count(connect) == baseline


def test_the_live_journal_count_is_the_same_at_the_end(
    connect: Callable[[], Any], baseline: int
) -> None:
    assert _count(connect) == baseline
