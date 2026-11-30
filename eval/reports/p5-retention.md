# P5-09 retention drill — 2026-11-22

**Verdict: passed on the live `cddw_dev` server.** A policy-selected set of two
synthetic probe facts was deleted by one transacted retention job while a decoy
fact older than the cutoff sat outside the plan: its row was byte-identical
before and after, and the untouched-row count and digest were equal on both
readings. The decoy was then removed by a second scoped job, returning `fact`
to its prior count. The published-fact guard refused a direct DELETE outside the
job, and the audit journal was not touched. Production stays strict (see
Strict mode below).

## Drill beside the 23 live P1-20 facts — 2026-11-23

After the ten XBRL facts the cockpit's deck cites were seeded beside the 13 page
facts (`eval/reports/p1-live-ledger.md`), the drill ran again. The drill-only
policy file (`D:\Temp\cddw-retention-policy.json`) had been cleaned up since the
previous run and was recreated with the same one-day value.

| Reading | Value |
|---|---|
| mode | `scoped` |
| planned ids | `2` (the drill's own probes) |
| `fact` rows, before → after | `25 → 23` |
| untouched rows, before → after | `23 → 23` |
| untouched digest, before → after | `31eb48e7779887fac9b5657ae588282c` → `31eb48e7779887fac9b5657ae588282c` |
| planned ids surviving | `0` |
| `fact_protect_published.tgenabled` | `O` |
| `audit_action_journal` rows, before → after | `61 → 61` |
| `fact` rows, pre-drill → post-drill | `23 → 23` |
| result | `passed` |

The drill deleted only its two probes; the 23 real facts were byte-identical
before and after.

## Drill beside the 13 live P1-20 facts — 2026-11-22

After the page-evidenced facts were seeded into the live ledger
(`eval/reports/p1-live-ledger.md`), the same drill ran again:

| Reading | Value |
|---|---|
| mode | `scoped` |
| planned ids | `2` (the drill's own probes) |
| `fact` rows, before → after | `15 → 13` |
| untouched rows, before → after | `13 → 13` |
| untouched digest, before → after | `f36992eea7c3cf0ad39704efde821ad3` → `f36992eea7c3cf0ad39704efde821ad3` |
| planned ids surviving | `0` |
| `fact_protect_published.tgenabled` | `O` |
| `audit_action_journal` rows, before → after | `61 → 61` |
| `fact` rows, pre-drill → post-drill | `13 → 13` |
| result | `passed` |

The drill deleted only its two probes and left the 13 real facts byte-identical.

## Scope

- Database: live `cddw_dev`, PostgreSQL 18. The connection URL was read from
  `%USERPROFILE%\.cddw\pg.url` and is not recorded here.
- On the empty-table run, `fact` held 0 rows before the decoy. The decoy added 1, the drill added its 2
  probes (3 while it ran), the drill deleted only its probes (back to 1), and a
  scoped job deleted the decoy (back to 0). The drill deleted nothing it did not
  create; every row entered through `write_fact(store=PgFactStore())`. (The
  seeded-table run is the section above.)
- `audit_action_journal` was read only. It held 61 rows before and after the
  drill and after the decoy delete, and its 2 append-only triggers were enabled
  before and after. It is not a retention class and the job refuses any policy
  that names it.

## Policy — drill only

The policy file sat outside the repository at `D:\Temp\cddw-retention-policy.json`:

```json
{"classes": {"fact": 1}}
```

| Field | Value |
|---|---|
| data class | `fact` |
| retention period | **1 day — drill only** |
| as-of | `2026-11-22T16:03:48+00:00` |
| cutoff | `2026-11-21T16:03:48+00:00` |

The 1 day is a drill value, not a founder decision. There is no default period
in code: an absent, empty, unknown-class, duplicate-class or audit-journal
policy is a refusal. The production period remains TBD.

## Mechanism

`src/cddw/governance/retention.py` builds a frozen policy, a frozen plan and one
SQL transaction (`render_sql`). The transaction:

1. reads the before count and MD5 digest of the whole `fact` table;
2. reads the count and digest of the rows **not in** the plan
   (`__untouched_before__`) and stores them in `cddw.retention_untouched`;
3. `ALTER TABLE fact DISABLE TRIGGER fact_protect_published`;
4. deletes only the planned fact ids;
5. reads the after count and digest and the untouched rows again
   (`__untouched_after__`);
6. `ALTER TABLE fact ENABLE TRIGGER fact_protect_published`;
7. raises inside the transaction unless no planned id survives and
   `pg_trigger.tgenabled = 'O'`; strict mode additionally raises if any fact
   older than the cutoff survives, scoped mode instead raises if the untouched
   count/digest changed;
8. commits only if all checks pass. A raise aborts the transaction, and the
   delete is rolled back with the trigger state.

`apply` returns before/after and untouched counts and digests parsed from the
database output, not values computed from the plan. The drill executes the
transaction through `psql` with `ON_ERROR_STOP=1`. The probes are written by
`write_fact(store=PgFactStore())` (`src/cddw/source_ledger/pgstore.py`); the
drill contains no INSERT.

Strict mode is the default for `render_sql`, `apply` and `verify`, and is what
`scripts/retention_apply.py` uses in production. Scoped mode exists so this
drill can run beside real facts: it gives up only the "no old row anywhere"
rule, and replaces it with "every row outside the plan is unchanged".

## Live drill values

Command (from the repository root):

```
uv run python scripts/p5_retention.py \
  --policy D:/Temp/cddw-retention-policy.json \
  --as-of 2026-11-22T16:03:48Z
```

| Probe | fact_id | created_at |
|---|---|---|
| unapproved (`proposed` proposal, verified by the writer) | `96a2225f-9cc8-5eb1-9405-225ab9cb780c` | `2026-11-12T16:03:48+00:00` |
| approved | `113489ba-d1fc-59b8-81c3-5a584f201dfc` | `2026-11-12T21:33:48+05:30` |
| decoy (not planned; `created_by=p5-retention-decoy`) | `d6687dc1-e4a5-563a-a10e-9155630d8b83` | `2026-11-02T16:03:48+00:00` |

The probes are built by `build_probe_facts` as PROPOSED proposals and go through
`write_fact`, which checks the registry, resolves the XBRL locator (the only
shape approvable without a page quote and bbox) and stores them VERIFIED; the
drill then approves the second with `store.mark_approved`. Their `created_by`
and `extractor_version` are `p5-retention-drill`, which is exactly the filter
the drill's own plan uses.

Read back from the catalog during the run:

| Reading | Value |
|---|---|
| `fact` rows, before decoy → with decoy | `0 → 1` |
| `fact` rows, before drill → after drill | `3 → 1` |
| before rows / digest | `3` / `039d77f3cd57376579018f871fe0edbb` |
| after rows / digest | `1` / `62690b56248a37ec62e28ab5b6fb5687` |
| untouched rows, before → after | `1 → 1` |
| untouched digest, before → after | `62690b56248a37ec62e28ab5b6fb5687` → `62690b56248a37ec62e28ab5b6fb5687` |
| decoy digest, before drill → after drill | `62690b56248a37ec62e28ab5b6fb5687` → `62690b56248a37ec62e28ab5b6fb5687` |
| planned ids | `2` |
| planned ids surviving | `0` |
| facts older than the cutoff surviving | `1` (the decoy, by design in scoped mode) |
| `fact_protect_published.tgenabled` | `O` |
| `audit_action_journal` rows, before → after | `61 → 61` |
| audit triggers / disabled | `2 / 0` |
| scoped decoy delete, rows before → after | `1 → 0` |
| decoy delete untouched before → after | equal |
| `fact` rows, final | `0` (prior state restored) |
| audit rows, final | `61` |

The drill exits 0 with `result=passed` only after it re-reads the post-drill
count, the decoy's untouched digest, the audit row count and the trigger state.

## Strict mode still refuses an old row outside the plan

`test_a_decoy_older_than_the_cutoff_makes_strict_mode_refuse` (live) writes the
same decoy shape and both probes, then applies the *strict* plan over the
probes. The transaction raises
`retention verification failed: a fact older than the cutoff survived`, the
decoy digest is unchanged afterwards, the row count is unchanged (rollback), the
trigger still reads `O`, and the audit count is unchanged. A scoped cleanup then
removes probes and decoy and the count returns to baseline. Strict mode is
untouched, so the production job's rule — no fact older than the cutoff
anywhere — still holds.

## Guard probe

Before the retention job ran, the drill issued a direct
`DELETE FROM fact WHERE fact_id = '<approved probe>'` outside any job. It was
refused with `ERROR: published facts cannot be deleted`, and the approved probe
still counted 1 afterwards. The guard is therefore intact and the only path
that can delete a published fact is the retention transaction.

The live test `test_a_direct_delete_of_an_approved_probe_is_refused` repeats
this check with the scoped job and confirms untouched rows are unchanged.

## Rollback proofs

- `test_a_verification_mismatch_rolls_back_the_delete` (live) plans only the
  unapproved probe with the strict default. The transaction deletes the draft,
  finds the approved probe still older than the cutoff, and raises
  `retention verification failed: a fact older than the cutoff survived`. Both
  probes remain, the trigger reads `O`, and a scoped two-id plan then deletes
  both.
- `test_scoped_mode_still_refuses_when_a_planned_id_survives` (live) builds a
  three-id scoped plan and tampers with its DELETE so the decoy survives. The
  transaction raises `retention verification failed: a planned fact survived`;
  all three rows are still present afterwards, the decoy is byte-identical, the
  trigger reads `O`, and the audit count is unchanged. The rollback is
  PostgreSQL's, not a Python simulation.

## Refusals covered by tests

`tests/governance/test_retention.py` (36 tests) covers:

| Refusal | Test |
|---|---|
| policy missing / unreadable | `test_a_missing_policy_is_refused` |
| policy empty | `test_an_empty_policy_file_is_refused` |
| policy has no classes | `test_an_incomplete_policy_is_refused` |
| no default period | `test_the_policy_has_no_default_period` |
| zero days | `test_zero_days_is_refused` |
| negative days | `test_negative_days_is_refused` |
| unknown data class | `test_an_unknown_class_is_refused` |
| duplicate class | `test_a_duplicate_class_is_refused` |
| audit journal requested | `test_the_audit_journal_cannot_be_a_retention_class` |
| naive as-of / fact age | `test_a_naive_as_of_is_refused`, `test_a_naive_fact_age_is_refused` |
| empty plan | `test_an_empty_plan_is_refused_not_treated_as_success` |
| forged cutoff | `test_a_forged_cutoff_is_refused` |
| plan changed after review | `test_execution_is_refused_when_the_plan_changed_after_review` |
| survivors, old survivors, disabled trigger, count mismatch | `test_a_surviving_planned_fact_is_refused`, `test_an_old_fact_surviving_is_refused`, `test_a_disabled_trigger_is_refused`, `test_an_after_count_that_does_not_match_is_refused` |
| scoped: old row outside the plan allowed | `test_scoped_verification_accepts_an_old_row_outside_the_plan` |
| scoped: changed row outside the plan | `test_scoped_verification_refuses_a_changed_row_outside_the_plan` |
| scoped: planned survivor | `test_scoped_verification_still_refuses_a_surviving_planned_fact` |
| scoped SQL drops the old-row abort, checks untouched rows, never names the audit journal | `test_scoped_sql_drops_the_old_row_abort_and_checks_untouched_rows`, `test_the_generated_sql_reports_untouched_rows_before_and_after` |
| transaction abort | `test_a_failed_transaction_is_reported_and_not_verified` |
| malformed database output | `test_a_missing_outcome_row_is_refused` |

## Production command

`scripts/retention_apply.py` is the operator path. It plans first and prints
`plan_id` (a SHA-256 of the cutoff and ids); `--execute` is refused unless the
same fingerprint is passed back and the table still produces the same plan. It
runs in strict mode. See `docs/runbooks/retention.md`.

## Limits — not covered

- **Audit journal:** append-only and deliberately out of scope. Nothing in this
  job deletes or disables its triggers; it is refused as a policy class.
- **Off-site copies:** deletion here does not erase backups, replicas or dumps
  made under P5-13. Retention of those copies is still a decision.
- **Real period:** not set. The 1 day is drill only.
- **Scheduling:** no scheduler or orchestrator; the command is run by hand.
- **Legal holds:** no hold flag exists; a fact under hold would be planned if it
  is older than the cutoff.
- **Write path:** the probes and the decoy entered through `write_fact` and
  `PgFactStore`; the former drill-SQL exception is closed (BENCHMARK §17,
  P1-11). The store is opted into by the drill, the seed and the store tests —
  the cockpit can now read the live table with `--ledger postgres`
  (`eval/reports/p3-cockpit-ledger.md`) — while the ledger API and the other
  scripts still use `MemoryFactStore`, so this report does not prove the whole
  application writes to PostgreSQL.
- **Lock impact:** the transaction takes a table lock for the guard toggle and
  the delete. Its effect on a large concurrent workload was not measured.
- **Audit content:** only the audit row count and trigger state were read back;
  no verification that each planned deletion was journaled exists yet.
- **Scoped mode narrows the check.** It proves rows outside the plan did not
  change during this transaction; it does not prove they should be retained.
  Production keeps the strict rule.
