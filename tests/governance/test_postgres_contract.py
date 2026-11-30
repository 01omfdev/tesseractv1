"""Live PostgreSQL checks for P0-11 and P0-13.

The connection URL lives outside the repository (``%USERPROFILE%\\.cddw\\pg.url``)
and is never printed. When that file is missing the module skips: a skipped run
is not evidence. The live evidence is ``eval/reports/p0-db.md``.

Every proof insert runs inside a transaction that is rolled back, so the
append-only journal is byte-identical after a run. A refused statement is
attempted behind a savepoint, shows the trigger's message, and the proof row is
read back from inside the same transaction.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pg8000.native  # type: ignore[import-untyped]
import pytest
from pg8000.exceptions import DatabaseError  # type: ignore[import-untyped]

from cddw.source_ledger.pgstore import PgStoreError, _connection_parameters

URL_FILE = Path(os.environ.get("USERPROFILE", str(Path.home()))) / ".cddw" / "pg.url"

JOURNAL_COLUMNS = (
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

INSERT = """
    INSERT INTO audit_action_journal
        (action_id, claim_id, action, actor, "at", proposed,
         evidence_fact_ids, flag_ids, reason, comment)
    VALUES
        (:action_id, :claim_id, 'approve', :actor, now(), 'approve',
         ARRAY[]::uuid[], ARRAY[]::uuid[], NULL, NULL)
"""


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


@contextmanager
def _connection(connect: Callable[[], Any]) -> Iterator[Any]:
    connection = connect()
    try:
        yield connection
    finally:
        connection.close()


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


def _journal_count(connect: Callable[[], Any]) -> int:
    with _connection(connect) as connection:
        rows = connection.run("SELECT count(*) FROM audit_action_journal")
    return int(rows[0][0])


def _row_count(connect: Callable[[], Any], action_id: UUID) -> int:
    with _connection(connect) as connection:
        rows = connection.run(
            "SELECT count(*) FROM audit_action_journal WHERE action_id = :action_id",
            action_id=action_id,
        )
    return int(rows[0][0])


def insert_row(connection: Any, *, actor: str) -> tuple[UUID, UUID]:
    action_id, claim_id = uuid4(), uuid4()
    connection.run(INSERT, action_id=action_id, claim_id=claim_id, actor=actor)
    return action_id, claim_id


def refused(connection: Any, sql: str, **params: object) -> str:
    connection.run("SAVEPOINT proof")
    with pytest.raises(DatabaseError) as caught:
        connection.run(sql, **params)
    connection.run("ROLLBACK TO SAVEPOINT proof")
    return str(caught.value)


def test_the_server_holds_the_fact_and_audit_tables(connect: Callable[[], Any]) -> None:
    with _connection(connect) as connection:
        rows = connection.run(
            "SELECT current_database(),"
            " to_regclass('public.fact') IS NOT NULL,"
            " to_regclass('public.audit_action_journal') IS NOT NULL"
        )

    assert rows == [["cddw_dev", True, True]]


def test_the_journal_columns_match_the_jsonl_record(connect: Callable[[], Any]) -> None:
    with _connection(connect) as connection:
        rows = connection.run(
            "SELECT column_name FROM information_schema.columns"
            " WHERE table_schema = 'public' AND table_name = 'audit_action_journal'"
            " ORDER BY ordinal_position"
        )

    assert tuple(row[0] for row in rows) == JOURNAL_COLUMNS


def test_an_insert_is_accepted(connect: Callable[[], Any]) -> None:
    with _transaction(connect) as connection:
        action_id, _ = insert_row(connection, actor="test-insert")
        found = connection.run(
            "SELECT actor FROM audit_action_journal WHERE action_id = :action_id",
            action_id=action_id,
        )
        assert found == [["test-insert"]]

    assert _row_count(connect, action_id) == 0


def test_an_update_is_rejected_and_the_row_is_unchanged(
    connect: Callable[[], Any],
) -> None:
    with _transaction(connect) as connection:
        action_id, _ = insert_row(connection, actor="test-update")
        message = refused(
            connection,
            "UPDATE audit_action_journal SET actor = 'tampered' WHERE action_id = :action_id",
            action_id=action_id,
        )

        assert "audit rows are append-only: UPDATE is refused" in message
        found = connection.run(
            "SELECT actor FROM audit_action_journal WHERE action_id = :action_id",
            action_id=action_id,
        )
        assert found == [["test-update"]]

    assert _row_count(connect, action_id) == 0


def test_a_delete_is_rejected_and_the_row_survives(connect: Callable[[], Any]) -> None:
    with _transaction(connect) as connection:
        action_id, _ = insert_row(connection, actor="test-delete")
        message = refused(
            connection,
            "DELETE FROM audit_action_journal WHERE action_id = :action_id",
            action_id=action_id,
        )

        assert "audit rows are append-only: DELETE is refused" in message
        found = connection.run(
            "SELECT count(*) FROM audit_action_journal WHERE action_id = :action_id",
            action_id=action_id,
        )
        assert found == [[1]]

    assert _row_count(connect, action_id) == 0


def test_a_truncate_is_rejected(connect: Callable[[], Any]) -> None:
    with _transaction(connect) as connection:
        action_id, _ = insert_row(connection, actor="test-truncate")
        message = refused(connection, "TRUNCATE audit_action_journal")

        assert "audit rows are append-only: TRUNCATE is refused" in message
        found = connection.run(
            "SELECT count(*) FROM audit_action_journal WHERE action_id = :action_id",
            action_id=action_id,
        )
        assert found == [[1]]

    assert _row_count(connect, action_id) == 0


def test_two_refused_updates_leave_the_count_unchanged_from_a_second_connection(
    connect: Callable[[], Any],
) -> None:
    baseline = _journal_count(connect)
    action_ids: list[UUID] = []
    with _transaction(connect) as connection:
        for actor in ("test-repeat-1", "test-repeat-2"):
            action_id, _ = insert_row(connection, actor=actor)
            action_ids.append(action_id)
            message = refused(
                connection,
                "UPDATE audit_action_journal SET actor = 'tampered' WHERE action_id = :action_id",
                action_id=action_id,
            )

            assert "audit rows are append-only: UPDATE is refused" in message
            assert _journal_count(connect) == baseline

    assert _journal_count(connect) == baseline
    for action_id in action_ids:
        assert _row_count(connect, action_id) == 0
