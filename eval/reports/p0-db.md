# P0-11 / P0-13 — fact contract and append-only audit journal on PostgreSQL

Proof run: 2026-11-22T08:59Z. Client: psql 18.3. No connection string, user
password or host credential appears in this file.

## Server

```
PostgreSQL 18.3 on x86_64-windows, compiled by msvc-19.44.35222, 64-bit
current_database = cddw_dev
current_user     = cddw
```

The server listens on 127.0.0.1:5432 and is the `postgresql-x64-18` service.

## Migrations applied

| File | Result |
|---|---|
| `migrations/source_ledger/0001_fact_contract.sql` | `CREATE TABLE`, four `CREATE INDEX`, `CREATE FUNCTION fact_protect_published`, `CREATE TRIGGER fact_protect_published` |
| `migrations/review_cockpit/0003_audit_action_journal.sql` | `CREATE TABLE`, `CREATE INDEX`, `CREATE FUNCTION audit_action_journal_append_only`, two `CREATE TRIGGER` |

Both were applied with `psql -v ON_ERROR_STOP=1 -f <file>`; no statement failed.
`migrations/analysis/0002_metric_registry.sql` was not applied: it is outside
this brief, and `0003` has no dependency on it.

The audit table has the ten columns the JSONL action journal records —
`action_id, claim_id, action, actor, "at", proposed, evidence_fact_ids,
flag_ids, reason, comment` — with the same action, proposed-action and override
reason vocabularies, and the override shape (reason and comment required only
for an override) enforced by a check constraint.

## Proof

One row is inserted, then UPDATE, DELETE and TRUNCATE are attempted. The row
carries a fixed synthetic timestamp so the statement is reproducible.

```sql
INSERT INTO audit_action_journal
    (action_id, claim_id, action, actor, "at", proposed,
     evidence_fact_ids, flag_ids, reason, comment)
VALUES
    ('00000000-0000-0000-0000-000000000001',
     '00000000-0000-0000-0000-000000000002',
     'approve', 'proof-2026-11-22', '2026-11-22T14:30:00Z', 'approve',
     '{}', '{}', NULL, NULL);
```

```
INSERT 0 1
```

```sql
UPDATE audit_action_journal
   SET actor = 'tampered'
 WHERE action_id = '00000000-0000-0000-0000-000000000001';
```

```
ERROR:  audit rows are append-only: UPDATE is refused
CONTEXT:  PL/pgSQL function audit_action_journal_append_only() line 3 at RAISE
```

```sql
DELETE FROM audit_action_journal
 WHERE action_id = '00000000-0000-0000-0000-000000000001';
```

```
ERROR:  audit rows are append-only: DELETE is refused
CONTEXT:  PL/pgSQL function audit_action_journal_append_only() line 3 at RAISE
```

```sql
TRUNCATE audit_action_journal;
```

```
ERROR:  audit rows are append-only: TRUNCATE is refused
CONTEXT:  PL/pgSQL function audit_action_journal_append_only() line 3 at RAISE
```

The three attempts exit non-zero. The inserted row survives unchanged:

```sql
SELECT count(*) FROM audit_action_journal;
SELECT count(*) FROM fact;
SELECT actor, action, proposed FROM audit_action_journal;
```

```
1
0
proof-2026-11-22|approve|approve
```

Row counts at proof time: `fact` 0, `audit_action_journal` 1. The audit count
grows with each insert; that is the point of an append-only journal.

## What this proves, and what it does not

- Proves: the fact table exists in a live PostgreSQL 18.3 database with its
  constraints, the audit table accepts INSERT, and UPDATE, DELETE and TRUNCATE
  are refused by the database itself with the trigger's message.
- Does not prove: that the database login used a password — local
  authentication in `pg_hba.conf` is currently `trust`, so the password in the
  connection file was not exercised. Restore `scram-sha-256` before this
  machine is shared.

## Tests

`tests/governance/test_postgres_contract.py` repeats the invariants against the
same server when `%USERPROFILE%\.cddw\pg.url` exists and skips otherwise. A
skipped run is not evidence; this file is the live evidence.
