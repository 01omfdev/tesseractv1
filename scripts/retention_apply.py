"""Apply an approved retention policy to the live workbench.

Run without ``--execute`` to print the cutoff, the planned fact ids and a plan
fingerprint. Review the plan, then run again with ``--execute --plan-id
<fingerprint>``. The table is read again and the fingerprint must match;
otherwise nothing is deleted. Execution is ``retention.apply``'s single
transaction: guard off, delete, guard on, verify, commit or abort. The URL is
read from %USERPROFILE%\\.cddw\\pg.url and is never printed. This is the
production path and runs in strict mode; the P5-09 drill script runs scoped
against its own probes and is not a production tool.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

from cddw.governance.retention import (
    FactAge,
    RetentionError,
    apply,
    load_policy,
    parse_as_of,
    plan,
    plan_fingerprint,
    require_reviewed_plan,
)

DEFAULT_BIN = Path(r"C:\Program Files\PostgreSQL\18\bin")


class ApplyError(RuntimeError):
    """The production apply could not run to completion."""


def _binary(name: str) -> Path:
    root = Path(os.environ.get("CDDW_PG_BIN", DEFAULT_BIN))
    candidate = root / f"{name}.exe"
    if candidate.is_file():
        return candidate
    found = shutil.which(name)
    if found:
        return Path(found)
    raise ApplyError(f"{name} not found; set CDDW_PG_BIN to the PostgreSQL bin directory")


def _url() -> str:
    path = Path(os.environ.get("USERPROFILE", str(Path.home()))) / ".cddw" / "pg.url"
    if not path.is_file():
        raise ApplyError(f"{path} is missing; apply needs the live connection URL")
    url = path.read_text(encoding="utf-8").strip()
    if not url:
        raise ApplyError(f"{path} is empty")
    return url


def _env() -> dict[str, str]:
    env = dict(os.environ)
    env.update({"PGTZ": "UTC", "PGCONNECT_TIMEOUT": "10", "PGCLIENTENCODING": "UTF8"})
    return env


def _run(psql: Path, url: str, sql: str, *, timeout: int = 600) -> subprocess.CompletedProcess[str]:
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
        raise ApplyError(f"psql cannot run ({exc})") from exc


def _scalar(psql: Path, url: str, sql: str) -> str:
    completed = _run(psql, url, sql)
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout).strip()
        raise ApplyError(f"psql exited {completed.returncode}: {detail}")
    return completed.stdout.strip()


def _count(psql: Path, url: str, sql: str) -> int:
    text = _scalar(psql, url, sql)
    try:
        return int(text)
    except ValueError as exc:
        raise ApplyError(f"expected an integer from the database, got {text!r}") from exc


def _ages(psql: Path, url: str) -> tuple[FactAge, ...]:
    sql = (
        "SELECT fact_id, to_char(created_at AT TIME ZONE 'UTC', "
        '\'YYYY-MM-DD"T"HH24:MI:SS.US"Z"\') FROM fact ORDER BY fact_id'
    )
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


def main() -> int:
    parser = argparse.ArgumentParser(description="Plan or apply a retention policy.")
    parser.add_argument("--policy", required=True, type=Path, help="approved policy JSON")
    parser.add_argument("--as-of", required=True, dest="as_of", help="aware ISO 8601 instant")
    parser.add_argument("--execute", action="store_true", help="delete the reviewed plan")
    parser.add_argument("--plan-id", dest="plan_id", help="fingerprint printed by the plan run")
    args = parser.parse_args()
    if args.execute and not args.plan_id:
        parser.error("--execute requires --plan-id from a prior plan run")
    if args.plan_id and not args.execute:
        parser.error("--plan-id is only meaningful with --execute")
    try:
        policy = load_policy(args.policy)
        as_of = parse_as_of(args.as_of)
        psql = _binary("psql")
        url = _url()
        selected = plan(policy, as_of, _ages(psql, url))
        fingerprint = plan_fingerprint(selected)
        lines = [
            f"policy={args.policy}",
            f"as_of={as_of.astimezone(UTC).isoformat()}",
            f"cutoff={selected.cutoff.astimezone(UTC).isoformat()}",
            f"retention_days={selected.retention_days}",
            f"table_rows={_count(psql, url, 'SELECT count(*) FROM fact')}",
            f"plan_rows={len(selected.fact_ids)}",
            f"plan_id={fingerprint}",
        ]
        lines.extend(f"fact_id={fact_id}" for fact_id in selected.fact_ids)
        if not args.execute:
            lines.append("mode=plan")
        else:
            require_reviewed_plan(selected, args.plan_id or "")
            outcome = apply(lambda sql: _run(psql, url, sql), selected)
            trigger = _scalar(
                psql,
                url,
                "SELECT tgenabled FROM pg_trigger "
                "WHERE tgrelid = 'public.fact'::regclass "
                "AND tgname = 'fact_protect_published'",
            )
            if trigger != "O":
                raise ApplyError(f"fact_protect_published reads {trigger!r}, not 'O'")
            lines.extend(
                [
                    f"before_rows={outcome.before.rows}",
                    f"before_digest={outcome.before.digest}",
                    f"after_rows={outcome.after.rows}",
                    f"after_digest={outcome.after.digest}",
                    f"survivors={outcome.survivors}",
                    f"old_survivors={outcome.old_survivors}",
                    f"trigger={trigger}",
                    "mode=executed",
                ]
            )
    except (RetentionError, ApplyError) as exc:
        print(f"FAIL {exc}")
        return 1
    for line in lines:
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
