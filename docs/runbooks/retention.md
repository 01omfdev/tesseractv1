# Retention — production procedure

P5-09. Policy-selected deletion of facts, in one verified transaction. The
period is a founder decision; there is no default in code. The audit journal is
append-only and is never a retention class.

## Who may run it

| Role | Responsibility |
|---|---|
| Founder / data protection owner | Approves the policy (class, period, as-of basis) in writing. May not be inferred from a previous run. |
| Platform operator (holds the production database credential) | Prepares the policy file, runs the plan, executes the reviewed plan, and records the evidence. |
| Reviewer | Checks the plan fingerprint, cutoff, row count and policy hash before execution. Where the founder and operator are the same person, the recorded plan and a second review are still required; no unattended run. |

The `p5_retention.py` drill is a separate tool. It writes two probes through
`write_fact`, approves one, proves the published-fact guard refuses a direct
DELETE, then deletes only its own probes (`created_by=p5-retention-drill`) in
scoped mode: rows outside its plan, including real facts older than the cutoff,
are captured by count and digest before and after the delete and must be
unchanged. It does not require an empty table. Never use it for production
deletion; the production job stays strict.

## Preconditions

1. The policy has a positive whole-day period for `fact` only. It is not the
   drill's 1 day. A missing, empty, unknown, duplicate or audit-journal policy
   is refused by the job.
2. The policy file lives outside the repository. Record its SHA-256.
3. A backup has been taken and verified under `docs/runbooks/backup-restore.md`
   after the last write. Deletion is irreversible without that backup.
4. Any legal hold has been checked by hand; the job has no hold flag.
5. The run is in an agreed maintenance window. The transaction takes a table
   lock while the guard is disabled.
6. Record the approval, operator, reviewer, change reference and backup
   reference before the first command.

## Procedure

### 1. Plan (read-only)

```
uv run python scripts/retention_apply.py \
  --policy <path outside the repo> \
  --as-of <aware ISO 8601 instant> \
  > <plan file outside the repo>
```

The output contains `policy`, `as_of`, `cutoff`, `retention_days`, `table_rows`,
`plan_rows`, `plan_id`, one `fact_id` per line, and `mode=plan`. Nothing is
deleted. The command refuses an empty plan (nothing to delete is not a success).

### 2. Review the plan

- Confirm `cutoff` is exactly `as_of` minus the approved period.
- Confirm `plan_rows` is plausible for the period and the engagement.
- Spot-check fact ids against `created_at`; every planned fact must be older
  than the cutoff.
- Record `plan_id`, the policy hash and the reviewer's name.

### 3. Execute the reviewed plan

```
uv run python scripts/retention_apply.py \
  --policy <same path> \
  --as-of <same instant> \
  --execute --plan-id <plan_id>
```

The script reads the table again, rebuilds the plan and refuses if the
fingerprint differs ("the table changed since the plan was reviewed"). In that
case nothing is deleted: return to step 1 and review a new plan.

One transaction then runs:

1. read the whole-table count and MD5 digest;
2. `ALTER TABLE fact DISABLE TRIGGER fact_protect_published`;
3. `DELETE` only the planned ids;
4. read the after count and digest;
5. `ALTER TABLE fact ENABLE TRIGGER fact_protect_published`;
6. raise unless no planned id survives, no fact older than the cutoff survives,
   and the trigger reads `O`;
7. commit only if all three hold, otherwise roll back.

### 4. Record the result

Record, in the engagement file and the change record:

- policy file path and SHA-256, period, approver, as-of, cutoff;
- plan file path, `plan_id`, `table_rows`, `plan_rows`;
- `before_rows`, `before_digest`, `after_rows`, `after_digest`;
- `survivors`, `old_survivors`, `trigger` (must be `0`, `0`, `O`);
- the command output verbatim and the operator/reviewer names;
- the backup reference and its verification result;
- any deviation, refusal or re-plan.

Independently read back `SELECT tgenabled FROM pg_trigger WHERE
tgrelid = 'public.fact'::regclass AND tgname = 'fact_protect_published';` and
`SELECT count(*) FROM fact;` after the run.

## If the transaction fails

The job commits only after its in-transaction checks pass. A failed check
aborts the transaction, so the delete and the guard toggle roll back together.
Do not retry blindly: read the reported check, correct the plan or the table,
and plan again. Never disable `fact_protect_published` by hand.

If a committed deletion is later found wrong, it cannot be undone by the job.
Restore the affected table from the verified backup under
`docs/runbooks/backup-restore.md`, then record the incident. Audit rows remain
append-only throughout.

## Not covered

- audit-journal deletion (append-only, out of scope);
- off-site backups, replicas and dumps made before the run;
- a scheduler or automatic period (the founder sets the period and the run is
  manual);
- legal holds;
- deletion of documents or extracted source files, only `fact` rows.
