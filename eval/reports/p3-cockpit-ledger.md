# P3-19 cockpit off the live ledger — 23 rows, 10 cited

Run: 2026-11-24T06:55:07.109100+00:00. Inputs are the demo values `--cutoff 2026-11-21`, `--materiality 1`, `--currency USD`; they are not an engagement policy.

| Reading | Value |
|---|---|
| engagement rows read from PostgreSQL | 23 |
| rows cited by the deck (the filing's document) | 10 |
| cards | 3 |
| evidence fact ids | 10 |
| flags | 0 |
| parity with the in-memory run | identical |

## Evidence ids

| Fact id | Metric | Value |
|---|---|---:|
| `37f467a8-22e6-54e3-9fb7-9f69967413d5` | `revenue` | 16285000000 |
| `47e74928-d1ad-5758-a328-5b5c1f4538ca` | `net_income` | 2963000000 |
| `58bfdb53-3327-53d8-818e-7d012f454492` | `ebit` | 3630000000 |
| `779a9377-83fb-51f1-ba8e-08aba3a2b1d0` | `ebit` | 5884000000 |
| `96fc1b59-15d2-53d5-b5b8-e795193b6a77` | `ebit` | 4923000000 |
| `b65f6df4-e033-53d6-ab2b-16ef19c38ef6` | `revenue` | 21448000000 |
| `cd2f6e72-a8f4-5983-b5b8-edfc6aaa7e02` | `net_income` | 3869000000 |
| `d799632a-fe22-5f3f-961e-3d374381d567` | `capex` | 175000000 |
| `ded445f0-fdb6-5951-b4c8-cfaf3784cba4` | `revenue` | 18831000000 |
| `ea0e0824-b52e-5c15-9bf6-9e20e5e36ae5` | `net_income` | 4566000000 |

## Why the deck cites 10 of the 23 rows

The draft's references name metric, period end and basis only. The 13 PDF facts and the 10 XBRL facts report the same series, so handing all 23 rows to the claim builder would make every shared reference ambiguous and it would refuse by name; that refusal was not relaxed. The deck is the filing's page, so it is built from the filing's rows (`source_doc_id = bc452cdc-fbd3-58b5-827e-dbf5c5812e03`); the 13 PDF rows stay in the ledger, untouched, and are not cited by this deck.

## Parity with the in-memory run

- Claims: 3 vs 3 — identical.
- Flags: 0 vs 0 — identical.
- Cards: 3 vs 3 — identical.
- Evidence ids: 10 vs 10 — identical.

Each cited id was read from the `fact` table through `PgFactStore.for_engagement`, re-validated as a `Fact`, and carries the same id, value, period, document and locator as the in-memory fact.
