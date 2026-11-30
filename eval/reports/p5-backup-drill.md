# P5-13 — backup and restore drill

**Date:** 2026-11-22. **Requirement:** P5-13 first drill; also evidence for P7-08, which stays open until the release run.

**Result: passed.** A custom-format dump of the live `cddw_dev` database was restored into a throwaway PostgreSQL 18.3 cluster on the same machine. Both public tables matched the source by row count and by a deterministic row digest.

## Route used

**Route B — throwaway cluster.** The live login's privilege was read back from the catalog twice:

```sql
SELECT rolname, rolcreatedb FROM pg_roles WHERE rolname = 'cddw';
-- cddw|f
```

`rolcreatedb` is false, so route A (a scratch database on the live server) was not available. The drill created `D:\Temp\cddw-pgdrill` with `initdb -U drill --auth=trust --encoding=UTF8 --no-locale`, started it on loopback port 5544, and deleted it after the comparison. Trust authentication was used only inside that temporary cluster. The live server on port 5432 was not restarted, reloaded or reconfigured, and `pg_hba.conf` was not edited.

## Environment

| Item | Value |
|---|---|
| Source | `cddw_dev` on 127.0.0.1:5432, role `cddw`, PostgreSQL 18.3 |
| Connection URL | read from `%USERPROFILE%\.cddw\pg.url`; never printed or copied into the repository |
| Restore target | throwaway cluster at `D:\Temp\cddw-pgdrill`, loopback 127.0.0.1:5544 |
| Binaries | `C:\Program Files\PostgreSQL\18\bin` |
| pg_dump | 18.3 |
| pg_restore | 18.3 |
| Dump format | custom (`pg_dump -Fc`) |

## Measured values

Read back from the drill run (`uv run python scripts/pg_backup_drill.py`, exit 0):

| Item | Value |
|---|---|
| Dump bytes | 14,210 |
| Restore wall clock | 0.111 s |
| Public tables | `audit_action_journal`, `fact` |
| `fact` rows, source / restored | 0 / 0 |
| `fact` digest, source / restored | `d41d8cd98f00b204e9800998ecf8427e` / `d41d8cd98f00b204e9800998ecf8427e` |
| `audit_action_journal` rows, source / restored | 13 / 13 |
| `audit_action_journal` digest, source / restored | `0616f77401a303929be483555199d22b` / `0616f77401a303929be483555199d22b` |
| Digest match | yes, both tables |
| Cleanup | cluster stopped (`pg_ctl -m fast -w stop`); drill directory deleted |

The digest is the MD5 of the ordered `row_to_json` texts, newline-joined, with the session time zone fixed to UTC and rows ordered by primary key. An empty table digests to `md5('')`, which is the `fact` value above. The comparison therefore proves the dump restored the 13 audit rows exactly; the empty fact table proves the schema, indexes, function and triggers restored, not row fidelity.

The full test suite ran after the drill, and its live contract tests inserted three more audit rows, so the live table held 16 rows afterwards. The drill evidence remains the 13 rows captured in the dump at drill time.

## What the drill did

1. `pg_dump --format=custom` of the live database to a temporary file outside the repository.
2. `initdb`, `pg_ctl start` on loopback port 5544, creation of the owner role `cddw`, and `createdb drill_restore` in the throwaway cluster.
3. `pg_restore --exit-on-error` into `drill_restore`, timed with a monotonic clock.
4. Comparison of the public table set, then row count and row digest per table.
5. On success only: stop the cluster and delete the temporary directory.

A mismatch would exit 2 and leave the scratch database or cluster in place. The in-memory digest and mismatch refusals are pinned by `tests/governance/test_backup_drill.py` (6 tests).

## Limits

- **Same machine.** The restore ran on a throwaway instance on the same host and disk as the source. It does not prove a restore on another machine, another PostgreSQL minor version, or after host loss.
- **No off-site copy.** The dump existed only under `%TEMP%` and was deleted after the drill. No backup is retained off the host.
- **No encryption at rest.** The dump was a plain custom-format file on the local disk. No encryption, key management or access control beyond the temporary directory was exercised.
- **No schedule.** No cron, service or job takes backups. This was a manual drill.
- **No WAL archiving or point-in-time recovery.** The dump is a single logical snapshot.
- **No RTO or RPO.** Restore time was measured (0.111 s for this data volume) but neither objective is set; both remain founder decisions.
- **No failover or restore over live traffic.** The live database stayed in place and read-only for the dump.
- **Trust authentication** was used only inside the throwaway cluster. The live server's authentication was not changed.
- **P7-08 stays open.** The release run still needs a drill from the release artefact, with the retention and off-site decisions in place.
