"""P5-09 — apply a retention policy to the live workbench and verify the delete.

The policy path comes from ``--policy`` and ``--as-of`` is required. The drill
writes two synthetic probe facts through ``write_fact(store=PgFactStore())``
and approves the second, proves a direct DELETE of the approved probe is still
refused by the published-fact guard, then deletes only its own probes
(``created_by=p5-retention-drill``) through one scoped retention transaction.
Other rows — including real facts older than the cutoff — are out of scope and
must be unchanged, which the job proves by comparing the untouched count and
digest before and after. It finishes by reading the row count back and
confirming the table is at its pre-drill count; rows that existed before the
drill are never touched. The connection URL is read from
%USERPROFILE%\\.cddw\\pg.url and is never printed. The policy used here is a
drill value, not a production decision.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID

from cddw.analysis.seed import default_registry
from cddw.governance.retention import (
    DRILL_CREATED_BY,
    FACT_CLASS,
    FactAge,
    RetentionError,
    apply,
    build_probe_facts,
    build_probe_index,
    load_policy,
    parse_as_of,
    plan,
)
from cddw.source_ledger import FactContractError, PgFactStore, write_fact
from cddw.source_ledger.models import Fact

DEFAULT_BIN = Path(r"C:\Program Files\PostgreSQL\18\bin")
_PROBE_LOCATOR_PREFIX = "ixbrl:us-gaap:DrillRetentionProbe|"


class DrillError(RuntimeError):
    """The drill could not run to completion."""


def _binary(name: str) -> Path:
    root = Path(os.environ.get("CDDW_PG_BIN", DEFAULT_BIN))
    candidate = root / f"{name}.exe"
    if candidate.is_file():
        return candidate
    found = shutil.which(name)
    if found:
        return Path(found)
    raise DrillError(f"{name} not found; set CDDW_PG_BIN to the PostgreSQL bin directory")


def _url() -> str:
    path = Path(os.environ.get("USERPROFILE", str(Path.home()))) / ".cddw" / "pg.url"
    if not path.is_file():
        raise DrillError(f"{path} is missing; the drill needs the live connection URL")
    url = path.read_text(encoding="utf-8").strip()
    if not url:
        raise DrillError(f"{path} is empty")
    return url


def _env() -> dict[str, str]:
    env = dict(os.environ)
    env.update({"PGTZ": "UTC", "PGCONNECT_TIMEOUT": "10", "PGCLIENTENCODING": "UTF8"})
    return env


def _run(psql: Path, url: str, sql: str, *, timeout: int = 120) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            [
                str(psql),
                "-d",
                url,
                "-X",
                "-q",
                "-A",
                "-t",
                "-w",
                "-v",
                "ON_ERROR_STOP=1",
                "-c",
                sql,
            ],
            capture_output=True,
            text=True,
            env=_env(),
            check=False,
            timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise DrillError(f"psql cannot run ({exc})") from exc


def _detail(completed: subprocess.CompletedProcess[str]) -> str:
    return (completed.stderr or completed.stdout).strip()


def _scalar(psql: Path, url: str, sql: str) -> str:
    completed = _run(psql, url, sql)
    if completed.returncode != 0:
        raise DrillError(f"psql exited {completed.returncode}: {_detail(completed)}")
    return completed.stdout.strip()


def _count(psql: Path, url: str, sql: str) -> int:
    text = _scalar(psql, url, sql)
    try:
        return int(text)
    except ValueError as exc:
        raise DrillError(f"expected an integer from the database, got {text!r}") from exc


def _resolve_probe_locator(locator: str) -> bool:
    return locator.startswith(_PROBE_LOCATOR_PREFIX)


def _write_probes(as_of: datetime) -> tuple[Fact, Fact]:
    """Write the two probes through the only fact-writing path, then approve one."""
    proposals = build_probe_facts(as_of)
    store = PgFactStore()
    index = build_probe_index(as_of)
    registry = default_registry(published_at=as_of)
    try:
        written = [
            write_fact(
                proposal,
                index=index,
                store=store,
                registry=registry,
                resolve_locator=_resolve_probe_locator,
            ).fact
            for proposal in proposals
        ]
        store.mark_approved(written[1].fact_id)
        approved = store.get(written[1].fact_id)
    except FactContractError as exc:
        raise DrillError(f"probe write refused: {exc}") from exc
    if approved is None:
        raise DrillError("the approved probe disappeared after the write")
    return written[0], approved


def _ages(psql: Path, url: str, *, created_by: str | None = None) -> tuple[FactAge, ...]:
    sql = (
        "SELECT fact_id, to_char(created_at AT TIME ZONE 'UTC', "
        '\'YYYY-MM-DD"T"HH24:MI:SS.US"Z"\') FROM fact'
    )
    if created_by is not None:
        sql += " WHERE created_by = '" + created_by.replace("'", "''") + "'"
    sql += " ORDER BY fact_id"
    ages: list[FactAge] = []
    for line in _scalar(psql, url, sql).splitlines():
        if not line.strip():
            continue
        fact_id_text, created_text = line.split("|")
        ages.append(
            FactAge(
                UUID(fact_id_text),
                datetime.fromisoformat(created_text.replace("Z", "+00:00")),
            )
        )
    return tuple(ages)


def _drill(policy_path: Path, as_of: datetime) -> list[str]:
    policy = load_policy(policy_path)
    days = policy.days_for(FACT_CLASS)
    psql = _binary("psql")
    url = _url()

    pre_rows = _count(psql, url, "SELECT count(*) FROM fact")
    audit_before = _count(psql, url, "SELECT count(*) FROM audit_action_journal")
    audit_triggers = _count(
        psql,
        url,
        "SELECT count(*) FROM pg_trigger "
        "WHERE tgrelid = 'public.audit_action_journal'::regclass AND NOT tgisinternal",
    )
    if audit_triggers == 0:
        raise DrillError("the audit journal has no append-only triggers; refusing to drill")

    draft, approved = _write_probes(as_of)
    if _count(psql, url, "SELECT count(*) FROM fact") != pre_rows + 2:
        raise DrillError("the two probes were not written cleanly")

    guard = _run(psql, url, f"DELETE FROM fact WHERE fact_id = '{approved.fact_id}'")
    guard_detail = _detail(guard)
    if guard.returncode == 0:
        raise DrillError("the published-fact guard did not fire on a direct DELETE")
    if "published facts cannot be deleted" not in guard_detail:
        raise DrillError(f"the guard refused with an unexpected message: {guard_detail}")
    if _count(psql, url, f"SELECT count(*) FROM fact WHERE fact_id = '{approved.fact_id}'") != 1:
        raise DrillError("the approved probe did not survive the refused guard DELETE")

    retention_plan = plan(policy, as_of, _ages(psql, url, created_by=DRILL_CREATED_BY))
    if set(retention_plan.fact_ids) != {draft.fact_id, approved.fact_id}:
        raise DrillError(
            f"the drill plan holds {len(retention_plan.fact_ids)} ids, not its two probes; "
            "clean up stale probes before drilling"
        )
    outcome = apply(
        lambda sql: _run(psql, url, sql, timeout=600),
        retention_plan,
        scope_all_old=False,
    )

    remaining = _count(
        psql,
        url,
        f"SELECT count(*) FROM fact WHERE fact_id IN ('{draft.fact_id}', '{approved.fact_id}')",
    )
    post_rows = _count(psql, url, "SELECT count(*) FROM fact")
    audit_after = _count(psql, url, "SELECT count(*) FROM audit_action_journal")
    audit_disabled = _count(
        psql,
        url,
        "SELECT count(*) FROM pg_trigger "
        "WHERE tgrelid = 'public.audit_action_journal'::regclass "
        "AND NOT tgisinternal AND tgenabled <> 'O'",
    )
    trigger = _scalar(
        psql,
        url,
        "SELECT tgenabled FROM pg_trigger "
        "WHERE tgrelid = 'public.fact'::regclass AND tgname = 'fact_protect_published'",
    )
    if remaining != 0:
        raise DrillError(f"{remaining} drill probes survived the retention job")
    if post_rows != pre_rows:
        raise DrillError(f"post-drill rows {post_rows} differ from pre-drill rows {pre_rows}")
    if outcome.untouched_before != outcome.untouched_after:
        raise DrillError("rows outside the drill plan changed during the retention job")
    if audit_after != audit_before:
        raise DrillError(f"audit rows changed: before {audit_before}, after {audit_after}")
    if audit_disabled != 0:
        raise DrillError(f"{audit_disabled} audit triggers are not enabled")
    if trigger != "O":
        raise DrillError(f"fact_protect_published reads {trigger!r}, not 'O'")

    cutoff = as_of - timedelta(days=days)
    return [
        "mode=scoped",
        f"policy={policy_path}",
        f"policy_class={FACT_CLASS}",
        f"policy_days={days}",
        f"as_of={as_of.astimezone(UTC).isoformat()}",
        f"cutoff={cutoff.astimezone(UTC).isoformat()}",
        f"probe_unapproved={draft.fact_id} created_at={draft.created_at.isoformat()}",
        f"probe_approved={approved.fact_id} created_at={approved.created_at.isoformat()}",
        "guard=refused: published facts cannot be deleted",
        f"planned_rows={len(retention_plan.fact_ids)}",
        f"before_rows={outcome.before.rows}",
        f"before_digest={outcome.before.digest}",
        f"after_rows={outcome.after.rows}",
        f"after_digest={outcome.after.digest}",
        f"untouched_before_rows={outcome.untouched_before.rows}",
        f"untouched_before_digest={outcome.untouched_before.digest}",
        f"untouched_after_rows={outcome.untouched_after.rows}",
        f"untouched_after_digest={outcome.untouched_after.digest}",
        f"survivors={outcome.survivors}",
        f"old_survivors={outcome.old_survivors}",
        f"trigger={trigger}",
        f"audit_rows_before={audit_before}",
        f"audit_rows_after={audit_after}",
        f"audit_triggers={audit_triggers}",
        f"audit_triggers_disabled={audit_disabled}",
        f"pre_drill_rows={pre_rows}",
        f"post_drill_rows={post_rows}",
        "result=passed",
    ]


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the P5-09 retention drill.")
    parser.add_argument("--policy", required=True, type=Path, help="retention policy JSON")
    parser.add_argument("--as-of", required=True, dest="as_of", help="aware ISO 8601 instant")
    args = parser.parse_args()
    try:
        lines = _drill(args.policy, parse_as_of(args.as_of))
    except (RetentionError, DrillError) as exc:
        print(f"FAIL {exc}")
        return 1
    for line in lines:
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
