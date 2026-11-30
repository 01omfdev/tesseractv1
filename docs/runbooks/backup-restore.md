# Backup and restore

**Status:** one drill has passed on 2026-11-22 (`eval/reports/p5-backup-drill.md`). There is no backup schedule, no off-site copy and no encryption at rest yet. This runbook is the procedure to follow; it is not yet an automated service.

## Scope

- Database: `cddw_dev`, public schema, currently `fact` and `audit_action_journal`.
- Tools: PostgreSQL 18 client tools. Use `pg_dump`/`pg_restore` from the same major version as the server, or newer.
- The dump is a logical snapshot. It does not include roles, tablespaces, WAL or configuration files; the owner role `cddw` must exist on the restore instance.

## Taking a dump

Read the connection URL from the secrets source, never from a shell command that will be echoed or saved:

```bash
export CDDW_DATABASE_URL="$(cat "$USERPROFILE/.cddw/pg.url")"
```

Take a custom-format dump to a file outside the repository:

```bash
pg_dump --format=custom \
        --file "<backup-dir>/cddw_dev-$(date -u +%Y%m%dT%H%M%SZ).dump" \
        "$CDDW_DATABASE_URL"
```

Record the file's byte size and SHA-256, and keep the record with the backup. `pg_dump` opens a read transaction; it does not modify the source.

## Where the dump is kept

- Outside the repository, on an access-controlled volume that is encrypted at rest.
- No such volume is provisioned yet. The drill used a temporary file under `%TEMP%` and deleted it after the comparison. A production backup must not rely on `%TEMP%`.
- No off-site copy exists. Copying the dump to a second location is a founder decision, together with retention and encryption-key management.

## Restoring into a clean instance

Never restore over the live database. Provision an empty PostgreSQL instance of the same major version and restore there.

1. Create the owner role if it is absent:

   ```sql
   CREATE ROLE cddw NOLOGIN;
   ```

2. Create an empty target database (owned by the restore role):

   ```bash
   createdb -h <host> -p <port> -U <restore-role> drill_restore
   ```

3. Restore with errors fatal:

   ```bash
   pg_restore --exit-on-error \
              --dbname "postgresql://<restore-role>@<host>:<port>/drill_restore" \
              "<backup-dir>/cddw_dev-<timestamp>.dump"
   ```

   If the restore role cannot own objects, use `--no-owner --no-privileges` and record that ownership and grants were not restored.

4. The throwaway cluster used by the drill is created with `initdb --auth=trust` on loopback only. Never use trust authentication on a server that holds live data, and do not edit the live server's `pg_hba.conf` for a restore.

## Verification

Compare the source and the restored instance table by table. The public table set must match, then each table's row count and digest:

```sql
SET TIME ZONE 'UTC';
SELECT count(*) AS rows,
       md5(coalesce(string_agg(row_to_json(t)::text, E'\n' ORDER BY fact_id), '')) AS digest
FROM fact t;

SET TIME ZONE 'UTC';
SELECT count(*) AS rows,
       md5(coalesce(string_agg(row_to_json(t)::text, E'\n' ORDER BY action_id), '')) AS digest
FROM audit_action_journal t;
```

Run the same query on both instances with `psql -qAt`. Both the row count and the digest must match. The digest is MD5 over the ordered `row_to_json` texts joined with LF; an empty table has the digest `d41d8cd98f00b204e9800998ecf8427e`. Any difference is a failed restore.

For a repeatable end-to-end check, run the drill script, which dumps the live database, builds a temporary cluster, restores, compares and cleans up:

```bash
uv run python scripts/pg_backup_drill.py
```

It exits non-zero on a mismatch and leaves the scratch database or cluster in place for inspection. The digest and refusal logic are covered by `tests/governance/test_backup_drill.py`.

## What is not covered

- Same-machine restore only; no restore has been tested on a different host.
- No off-site copy, no encryption at rest, no key management.
- No schedule, retention policy or automated verification.
- No WAL archiving or point-in-time recovery.
- No RTO or RPO is set; both remain founder decisions.
- No failover, and no restore has been exercised while live traffic was served.
- Object storage: no object store exists yet, so nothing outside PostgreSQL is backed up.
- Roles and server configuration are not in the dump; they are rebuilt by the procedure above.
