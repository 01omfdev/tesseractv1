# P0-13 — the audit journal exported

Run 2026-11-24T07:27:49.248612+00:00. Supplied claim ids: 64.

| Reading | Value |
|---|---|
| journal rows exported | 71 |
| distinct claims | 64 |
| distinct actors | 6 |
| CSV | `eval\reports\p0-audit-export.csv` |
| CSV sha256 | `cdaf6c731c5ce191657b16ba9045ce616c82444f2c0a54ecd223fa6e255ca63c` |

| Action | Rows |
|---|---:|
| approve | 71 |
| override | 0 |
| send_back | 0 |

| Actor | Rows |
|---|---:|
| YOUR NAME | 5 |
| omaaa | 5 |
| proof-2026-11-22 | 1 |
| test-delete | 20 |
| test-insert | 20 |
| test-update | 20 |

Rehearsal rows: 60 of 71 are test artefacts (actor LIKE 'test-%'); non-test rows: 11.

A non-test row is not by itself a reviewer decision; the actors table above and the runbook decide which rows count as evidence.

Rows are one per action in time order (`ORDER BY "at", action_id`), with the same ten columns the JSONL journal exports. The supplied claims must cover every claim the journal holds; an action for a claim outside the set refuses the run rather than being dropped or appended silently.

This export is not itself a review session; 60 of 71 rows are test scaffolding and must not be read as review evidence.
