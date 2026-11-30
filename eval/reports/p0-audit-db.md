# P0-13 — the cockpit's audit journal on PostgreSQL

Proof run 2026-11-23T16:30Z. Client: `pg8000.native` from `uv run python`. No
connection string, password or host credential appears in this file.

## Server

```
current_database   = cddw_dev
current_user       = cddw
inet_server_addr() = 127.0.0.1/32, port 5432
TimeZone           = Asia/Calcutta (+05:30)
```

The session zone matters: a `timestamptz` read back is rendered in +05:30, which
is why the action id names the instant in UTC and the read path normalises `at`
to UTC before validating.

## The store

`src/cddw/review_cockpit/journal.py` — `PgActionJournal`. The ten columns map
one-to-one to the JSONL record and to `migrations/review_cockpit/0003_audit_action_journal.sql`.
Writes are INSERT only:

```sql
INSERT INTO audit_action_journal
    (action_id, claim_id, action, actor, "at", proposed,
     evidence_fact_ids, flag_ids, reason, comment)
VALUES
    (:action_id, :claim_id, :action, :actor, :at, :proposed,
     :evidence_fact_ids, :flag_ids, :reason, :comment);
```

Reads are scoped to the engagement's claim ids and time-ordered:

```sql
SELECT action_id, claim_id, action, actor, "at", proposed,
       evidence_fact_ids, flag_ids, reason, comment
  FROM audit_action_journal
 WHERE claim_id = ANY(:claim_ids)
 ORDER BY "at", action_id;

SELECT count(*) AS total FROM audit_action_journal;

SELECT DISTINCT claim_id FROM audit_action_journal ORDER BY claim_id;
```

Before every insert the id is re-read. A repeated `action_id` whose stored row is
field-for-field equal is idempotent (no second write); any differing field
raises `JournalError` naming the id and the field. `pg8000` errors and the URL
errors map to `JournalError`, mirroring `PgStoreError`.

## Live tests

`tests/review_cockpit/test_journal_live.py`, 9 tests. Every proof write runs in
one transaction rolled back at the end; every refused statement is attempted
behind a `SAVEPOINT`/`ROLLBACK TO SAVEPOINT`. The count is read from a second
connection before and after each test, and a module-scope autouse fixture
records the count at module start and asserts it again at module end.

| Test | Proves |
|---|---|
| `test_appending_the_same_action_twice_keeps_one_row` | two appends → one row, count +1 inside, unchanged outside |
| `test_a_changed_duplicate_is_refused_by_name_and_field` | same id with `actor` changed → `JournalError` naming the id and `actor:` |
| `test_load_returns_equal_records_in_time_order` | load returns the three records equal and oldest-first despite insert order |
| `test_update_and_delete_are_refused_by_the_trigger` | `UPDATE` and `DELETE` raise `audit rows are append-only: …` and the row survives |
| `test_the_export_carries_the_journal_rows_for_the_probe_claims` | export rows == `journal.load`, sha256 matches the CSV text, one header |
| `test_an_action_for_a_foreign_claim_refuses_the_export` | an action for a claim outside the supplied set raises, naming the claim |
| `test_a_malformed_id_is_refused` | `load(("not-a-uuid",))` and a raw malformed `uuid[]` insert both fail with `22P02` |
| `test_the_cockpit_write_and_read_paths_share_the_journal` | POST → 201 only after the row exists; a restarted journal replays it on `/actions`, `/actions.csv` and `/audit` |
| `test_the_live_journal_count_is_the_same_at_the_end` | module baseline count unchanged |

## Probe transcript

One transaction, freshly generated ids (the test module uses `uuid4` per run; the
fixed probe below is reproducible because its id is UUIDv5 over its fields):

```
probe claim_id  : 00000000-0000-0000-0000-00000001fbdd
probe action_id : a29ad8e4-4732-52b5-b1a9-1df310cc90b0  (override, actor probe-p0-13)
count in txn after two appends : 62
```

Refusals, exactly as the database returned them:

```
changed duplicate:
  a29ad8e4-4732-52b5-b1a9-1df310cc90b0: the journal holds a different action;
  actor: stored 'probe-p0-13' != proposed 'mallory'

UPDATE:
  ERROR P0001  audit rows are append-only: UPDATE is refused
  (PL/pgSQL function audit_action_journal_append_only() line 3 at RAISE)

DELETE:
  ERROR P0001  audit rows are append-only: DELETE is refused
  (PL/pgSQL function audit_action_journal_append_only() line 3 at RAISE)

malformed load:
  ERROR 22P02  invalid input syntax for type uuid: "not-a-uuid"
  (uuid.c string_to_uuid)

malformed insert (ARRAY['not-a-uuid']::uuid[]):
  ERROR 22P02  invalid input syntax for type uuid: "not-a-uuid"
  (uuid.c string_to_uuid)
```

## Counts

```
live journal count before the probe transaction : 61
live journal count after the probe transaction  : 61
```

Nothing was left behind. Every test runs in a rolled-back transaction and the
module fixture asserts the count unchanged, so the table is byte-identical after
a run.

The 61 committed rows pre-date this work: 60 from
`tests/governance/test_postgres_contract.py` (actors `test-insert`,
`test-update`, `test-delete`, 20 each) and one `proof-2026-11-22` from
`eval/reports/p0-db.md`. They are not edited or deleted — the trigger refuses
both — so the journal's read path trusts the stored `action_id`
(`context={"trust_stored_id": True}`) while a JSONL line, which can be edited,
is always re-derived from its fields.

## Export

```
uv run python scripts/audit_export.py \
  --actions postgres \
  --claims eval/reports/p0-audit-claims.json \
  --out eval/reports/p0-audit-export.csv
```

```
exported 61 action(s): approve=61
sha256 a363195daa9b92c9b5ed9a537ef3b5a54f65cba173d69a807f0d82bc15f91410
```

`eval/reports/p0-audit-export.csv` holds 61 rows plus the header, one per action
in `ORDER BY "at", action_id`; `eval/reports/p0-audit-export.md` records 61
distinct claims, 4 distinct actors, the per-kind counts and the CSV sha256. The
claim set is exactly the journal's own claim ids, read with
`SELECT DISTINCT claim_id`; supplying a narrower set refuses rather than
dropping rows (proven by the foreign-claim test above), so the export cannot
silently widen or narrow.

## Cockpit wiring

`scripts/intuit_cockpit.py --serve --actions postgres` constructs
`PgActionJournal(card.claim_id for card in deck.cards)`, which loads the
engagement's actions at start. POST appends through the same object and returns
201 only after the row exists; `/actions`, `/actions.csv` and `/audit` read
`journal.actions()` — loaded rows plus appends — so a restart replays the
journal. `JournalError` on append returns 409 with the database's detail. With
`--actions` absent or a path, the cockpit uses the JSONL `ActionLog` unchanged.

## Limit

D8 still needs the human review session; this export is a rehearsal of the wire,
not that session. Local `pg_hba.conf` is `trust`, so the runs prove reachability
and the trigger's behaviour, not the password. The journal holds only `approve`
actions today (the 61 pre-existing rows); override and send-back rows are
exercised inside the rolled-back probes, not left in the table.

## Appendix 2026-11-23 — the P3-19 pilot attempt

A review session ran against this journal at 17:16:49–17:17:12Z with the
reviewer argument left as its placeholder. It wrote five `approve` actions
under the literal actor `YOUR NAME`:

```
cf955c52-61d9-5e7b-91d1-0bdfc3119328  claim 49016132-dd2d-51d8-82e8-e324e5ffa8a2  17:16:55Z
fe60ee52-36f9-5980-857a-f4ce9cd4efe7  claim 49016132-dd2d-51d8-82e8-e324e5ffa8a2  17:16:58Z
dce2536f-b283-5507-aa03-e191aac85672  claim 49016132-dd2d-51d8-82e8-e324e5ffa8a2  17:17:01Z
593eba9c-7622-5f3f-a900-3ea34856564e  claim 9897664a-6ec8-5611-b19f-c9f2ad0ffd22  17:17:04Z
8b425d47-2c9c-558e-a535-fb3b59d279d5  claim 9bb85775-3968-51cb-8f8c-66ce0399102c  17:17:12Z
```

They are not evidence: the actor is a placeholder, only 3 of the deck's 10 facts
were opened, one card was approved three times, the timings export holds 16 rows
(so `scripts/session_record.py` refuses it — `the timings export has 16 rows; the
test needs exactly 10`), and no cold-read window was supplied. The rows cannot
be edited or deleted; the journal stands at 66 rows (60 test, one proof, these
five). The attempt's exports are kept as
`eval/reports/p3-19-pilot-2026-11-23-actions.csv` and `-timings.csv`.

Consequence for this tool: the committed `p0-audit-export.csv` was produced
against a 61-claim set. Re-running the export now refuses — the journal holds
actions for the three deck claims, which that file does not name — and that
refusal is the guard working, not a fault. The next export needs a claim file
that covers the journal, and any D8 evidence must exclude the pilot window by
actor and time.

Resolved for the export on 2026-11-23: `eval/reports/p0-audit-claims.json` was
regenerated from `SELECT DISTINCT claim_id FROM audit_action_journal ORDER BY
claim_id` (64 claims), not hand-edited, and the export then succeeded at 66 rows,
5 actors and 6 non-test rows (sha256 `15987403b70b…`). The summary now says
`non-test rows` rather than `review rows` and adds that a non-test row is not by
itself a reviewer decision. A later live session under `omaaa` wrote three
approve rows (17:24–17:25Z); the journal now stands at 69 and a fresh export
includes them.
