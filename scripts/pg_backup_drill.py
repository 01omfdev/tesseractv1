"""P5-13 — dump the live workbench, restore it, and compare every table.

Route A restores into a scratch database on the live server and is used only
when the login role may create databases. Otherwise route B builds a throwaway
cluster under %TEMP% on 127.0.0.1:5544 with trust authentication, restores
there, and stops and deletes the cluster on success. The live server is only
read. The connection URL is read from %USERPROFILE%\\.cddw\\pg.url and is never
printed. A mismatch exits non-zero and leaves the scratch database or cluster in
place for inspection.
"""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from cddw.governance.backup_drill import (
    DrillMismatch,
    TableProof,
    compare_table,
    digest_rows,
)

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_BIN = Path(r"C:\Program Files\PostgreSQL\18\bin")
PORT = 5544
SCRATCH_DB = "cddw_restore_drill"
TABLES: tuple[tuple[str, str], ...] = (
    ("fact", "fact_id"),
    ("audit_action_journal", "action_id"),
)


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


def _run(command: list[str], *, timeout: int = 300) -> subprocess.CompletedProcess[str]:
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            env=_env(),
            check=False,
            timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise DrillError(f"{Path(command[0]).name}: cannot run ({exc})") from exc
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout).strip()
        raise DrillError(f"{Path(command[0]).name} exited {completed.returncode}: {detail}")
    return completed


def _run_to_file(command: list[str], log: Path, *, timeout: int = 300) -> None:
    """Run a command whose child may outlive it, so no pipe can hold it open."""
    try:
        with log.open("ab") as handle:
            completed = subprocess.run(
                command,
                stdout=handle,
                stderr=subprocess.STDOUT,
                env=_env(),
                check=False,
                timeout=timeout,
            )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise DrillError(f"{Path(command[0]).name}: cannot run ({exc})") from exc
    if completed.returncode != 0:
        raise DrillError(f"{Path(command[0]).name} exited {completed.returncode}; see {log.name}")


def _psql(psql: Path, target: list[str], sql: str) -> str:
    completed = _run(
        [
            str(psql),
            *target,
            "-X",
            "-q",
            "-A",
            "-t",
            "-w",
            "-v",
            "ON_ERROR_STOP=1",
            "-c",
            sql,
        ]
    )
    return completed.stdout


def _value(psql: Path, target: list[str], sql: str) -> str:
    return _psql(psql, target, sql).strip()


def _tables(psql: Path, target: list[str]) -> tuple[str, ...]:
    text = _psql(
        psql, target, "SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY 1"
    )
    return tuple(line.strip() for line in text.splitlines() if line.strip())


def _proof(psql: Path, target: list[str], table: str, primary_key: str) -> TableProof:
    sql = (
        "SET TIME ZONE 'UTC';\n"
        f'SELECT row_to_json(t)::text FROM "{table}" t ORDER BY "{primary_key}"'
    )
    rows = _psql(psql, target, sql).splitlines()
    return TableProof(rows=len(rows), digest=digest_rows(rows))


def _version(binary: Path) -> str:
    return _run([str(binary), "--version"]).stdout.strip().split()[-1]


def _port_is_free() -> bool:
    with socket.socket() as probe:
        probe.settimeout(0.5)
        return probe.connect_ex(("127.0.0.1", PORT)) != 0


def _restore_url(url: str, database: str) -> str:
    parts = urlsplit(url)
    return urlunsplit(parts._replace(path=f"/{database}"))


def _drill() -> list[str]:
    initdb = _binary("initdb")
    pg_ctl = _binary("pg_ctl")
    pg_dump = _binary("pg_dump")
    pg_restore = _binary("pg_restore")
    createdb = _binary("createdb")
    psql = _binary("psql")

    url = _url()
    source = ["-d", url]
    server_version = _value(psql, source, "SHOW server_version")
    createdb_privilege = _value(
        psql, source, "SELECT rolcreatedb FROM pg_roles WHERE rolname = current_user"
    )
    if createdb_privilege not in {"t", "f"}:
        raise DrillError(f"unexpected rolcreatedb value for the live login: {createdb_privilege!r}")
    route = "A" if createdb_privilege == "t" else "B"

    drill_dir = Path(tempfile.gettempdir()) / "cddw-pgdrill"
    data_dir = drill_dir / "data"
    if drill_dir.exists():
        raise DrillError(f"{drill_dir} already exists; move it aside before a new drill")
    if drill_dir.resolve().is_relative_to(ROOT):
        raise DrillError("the drill directory must sit outside the repository")
    if route == "B" and not _port_is_free():
        raise DrillError(f"port {PORT} is already in use; the drill needs a free loopback port")
    drill_dir.mkdir(parents=True)

    dump = drill_dir / "cddw_dev.dump"
    _run(
        [str(pg_dump), "--format=custom", "--no-password", "--file", str(dump), url],
        timeout=600,
    )
    dump_bytes = dump.stat().st_size
    if dump_bytes <= 0:
        raise DrillError("pg_dump wrote an empty archive")

    if route == "B":
        _run(
            [
                str(initdb),
                "-D",
                str(data_dir),
                "-U",
                "drill",
                "--auth=trust",
                "--encoding=UTF8",
                "--no-locale",
            ]
        )
        _run_to_file(
            [
                str(pg_ctl),
                "-D",
                str(data_dir),
                "-o",
                f"-p {PORT}",
                "-l",
                str(drill_dir / "server.log"),
                "-w",
                "start",
            ],
            drill_dir / "pg_ctl.log",
        )
        local = ["-h", "127.0.0.1", "-p", str(PORT), "-U", "drill"]
        _run(
            [
                str(psql),
                *local,
                "-d",
                "postgres",
                "-X",
                "-q",
                "-w",
                "-v",
                "ON_ERROR_STOP=1",
                "-c",
                "CREATE ROLE cddw NOLOGIN",
            ]
        )
        _run([str(createdb), *local, "-w", "drill_restore"])
        restored = [*local, "-d", "drill_restore"]
        restore_command = [
            str(pg_restore),
            *local,
            "-d",
            "drill_restore",
            "-w",
            "--exit-on-error",
            str(dump),
        ]
        cleanup = "cluster stopped and directory deleted"
    else:
        existing = _value(
            psql, source, f"SELECT count(*) FROM pg_database WHERE datname = '{SCRATCH_DB}'"
        )
        if existing != "0":
            raise DrillError(f"database {SCRATCH_DB} already exists; drop it before a new drill")
        _run(
            [
                str(psql),
                *source,
                "-X",
                "-q",
                "-w",
                "-v",
                "ON_ERROR_STOP=1",
                "-c",
                f'CREATE DATABASE "{SCRATCH_DB}"',
            ]
        )
        restored = ["-d", _restore_url(url, SCRATCH_DB)]
        restore_command = [
            str(pg_restore),
            "-d",
            _restore_url(url, SCRATCH_DB),
            "-w",
            "--exit-on-error",
            str(dump),
        ]
        cleanup = "scratch database dropped and directory deleted"

    started = time.perf_counter()
    _run(restore_command, timeout=600)
    restore_seconds = time.perf_counter() - started

    source_tables = _tables(psql, source)
    restored_tables = _tables(psql, restored)
    if source_tables != restored_tables:
        raise DrillMismatch(
            f"public tables differ: source {', '.join(source_tables)}, "
            f"restored {', '.join(restored_tables)}"
        )

    lines = [
        f"route={route}",
        f"server_version={server_version}",
        f"pg_dump_version={_version(pg_dump)}",
        f"pg_restore_version={_version(pg_restore)}",
        f"dump_bytes={dump_bytes}",
        f"restore_seconds={restore_seconds:.3f}",
        f"public_tables={','.join(restored_tables)}",
    ]
    for table, primary_key in TABLES:
        sourced = _proof(psql, source, table, primary_key)
        copied = _proof(psql, restored, table, primary_key)
        compare_table(table, sourced, copied)
        lines.append(
            f"table={table} source_rows={sourced.rows} restored_rows={copied.rows} "
            f"source_digest={sourced.digest} restored_digest={copied.digest} match=yes"
        )

    if route == "B":
        _run(
            [str(pg_ctl), "-D", str(data_dir), "-m", "fast", "-w", "stop"],
            timeout=120,
        )
    else:
        _run(
            [
                str(psql),
                *source,
                "-X",
                "-q",
                "-w",
                "-v",
                "ON_ERROR_STOP=1",
                "-c",
                f'DROP DATABASE "{SCRATCH_DB}"',
            ]
        )
    shutil.rmtree(drill_dir)
    lines.append(f"cleanup={cleanup}")
    return lines


def main() -> int:
    try:
        lines = _drill()
    except DrillMismatch as exc:
        print(f"FAIL {exc}")
        return 2
    except DrillError as exc:
        print(f"FAIL {exc}")
        return 1
    for line in lines:
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
