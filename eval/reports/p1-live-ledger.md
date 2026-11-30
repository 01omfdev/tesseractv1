# P1-20 live ledger — the 23 facts the cockpit's deck cites

Run: 2026-11-23T14:33:43.072633+00:00. Seeded instant recorded on every row: 2026-11-22T17:30:00+00:00 — a fixed constant chosen so a re-run rebuilds identical proposals, not the wall-clock time of the write. The connection URL is not recorded here.

**The database now holds 23 real facts — 13 page-evidenced PDF facts and 10 XBRL facts — and the retention drill still protects them: its scoped run reports the 23 untouched rows before and after with an equal digest and deletes only its own probes.**

## Seeding

- The 13 PDF facts are built by `scripts/intuit_pdf_slice.py` (3) and `scripts/intuit_pdf_statements.py` (10) through their `build_proposals` functions.
- The 10 XBRL facts are built by `scripts/intuit_source.load_intuit(created_at=SEEDED_AT)`, the same loader the cockpit and page scripts use; each fact is redressed as a proposal and verified through the locator branch of `write_fact`.
- This run wrote 0 and found 23 already present; the first run wrote the missing facts and a second run writes 0 (pinned by the live test).
- Every row entered through `write_fact(store=PgFactStore())` and was approved by the contract; no row was updated or deleted.
- `PgFactStore.all()` reports 23 rows.
- PDF rendition: `INTU-10K-FY2026-0000896878-26-000037.pdf`, sha256 `4472967627eca8e461bfdf03a9fed66c394035af2361beb5d07ff4a6c0ef8160`, doc_id `1a5eaa25-1b6c-5040-9262-08f193d93eb6`.
- iXBRL filing: `CIK0000896878-0000896878-26-000037-intu-20260731.htm`, sha256 `b2ec8eabfef57e376b61798ad0344a41fccc0c75597906c9ee05b94e56a28805`, doc_id `bc452cdc-fbd3-58b5-827e-dbf5c5812e03`. `build_index` indexes PDF pages only, so the XBRL write path — which checks the locator, not a page — receives a one-page empty index tied to the filing's hash, as the P5 drill's probes do.

## PDF facts (13)

| Metric | Period | Value | Page | Status | Exportable | Fact id |
|---|---|---:|---:|---|---|---|
| `capex` | 2024-08-01 to 2025-07-31 | 84000000 (84 USD m) | p60 | approved | True | `1da68791-b311-58ca-be0a-66383803bde9` |
| `capex` | 2023-08-01 to 2024-07-31 | 191000000 (191 USD m) | p60 | approved | True | `2660184a-53e4-5b5d-8b15-972d2e203aa7` |
| `headcount` | 2026-07-31 | 18600 | p12 | approved | True | `d5c88d38-2cff-5466-82d3-d5a459761bcb` |
| `revenue` | 2025-08-01 to 2026-07-31 | 21448000000 (21,448 USD m) | p56 | approved | True | `b3f2084b-9b0b-5770-bc3c-b7963ecfd3e7` |
| `ebit` | 2025-08-01 to 2026-07-31 | 5884000000 (5,884 USD m) | p56 | approved | True | `5f584027-0550-5077-81c3-e3ede5411afd` |
| `net_income` | 2025-08-01 to 2026-07-31 | 4566000000 (4,566 USD m) | p56 | approved | True | `b5f0a8b6-3ba0-5dce-a414-a69c3f722cb2` |
| `revenue` | 2024-08-01 to 2025-07-31 | 18831000000 (18,831 USD m) | p56 | approved | True | `db6c84e2-5fbe-54d5-8689-d6d0d83e644f` |
| `ebit` | 2024-08-01 to 2025-07-31 | 4923000000 (4,923 USD m) | p56 | approved | True | `597d6f2a-52cd-59f0-81f2-2f9572940990` |
| `net_income` | 2024-08-01 to 2025-07-31 | 3869000000 (3,869 USD m) | p56 | approved | True | `a7b18cc1-6690-57f0-a61e-f1f96314433c` |
| `revenue` | 2023-08-01 to 2024-07-31 | 16285000000 (16,285 USD m) | p56 | approved | True | `ecf289b4-d939-5e6b-b0f8-b979d1eb5748` |
| `ebit` | 2023-08-01 to 2024-07-31 | 3630000000 (3,630 USD m) | p56 | approved | True | `e8c88691-5f19-527c-ba77-c0a38eda06ac` |
| `net_income` | 2023-08-01 to 2024-07-31 | 2963000000 (2,963 USD m) | p56 | approved | True | `a8ce3eb6-6591-5560-8c9d-80e90dca8d39` |
| `capex` | 2025-08-01 to 2026-07-31 | 175000000 (175 USD m) | p60 | approved | True | `b2409f3c-8c2c-5655-9d95-d5b9f6c62958` |

## XBRL facts (10)

| Metric | Period | Value | Status | Exportable | Fact id |
|---|---|---:|---|---|---|
| `revenue` | 2023-08-01 to 2024-07-31 | 16285000000 (16,285 USD m) | approved | True | `37f467a8-22e6-54e3-9fb7-9f69967413d5` |
| `revenue` | 2024-08-01 to 2025-07-31 | 18831000000 (18,831 USD m) | approved | True | `ded445f0-fdb6-5951-b4c8-cfaf3784cba4` |
| `revenue` | 2025-08-01 to 2026-07-31 | 21448000000 (21,448 USD m) | approved | True | `b65f6df4-e033-53d6-ab2b-16ef19c38ef6` |
| `ebit` | 2023-08-01 to 2024-07-31 | 3630000000 (3,630 USD m) | approved | True | `58bfdb53-3327-53d8-818e-7d012f454492` |
| `ebit` | 2024-08-01 to 2025-07-31 | 4923000000 (4,923 USD m) | approved | True | `96fc1b59-15d2-53d5-b5b8-e795193b6a77` |
| `ebit` | 2025-08-01 to 2026-07-31 | 5884000000 (5,884 USD m) | approved | True | `779a9377-83fb-51f1-ba8e-08aba3a2b1d0` |
| `net_income` | 2023-08-01 to 2024-07-31 | 2963000000 (2,963 USD m) | approved | True | `47e74928-d1ad-5758-a328-5b5c1f4538ca` |
| `net_income` | 2024-08-01 to 2025-07-31 | 3869000000 (3,869 USD m) | approved | True | `cd2f6e72-a8f4-5983-b5b8-edfc6aaa7e02` |
| `net_income` | 2025-08-01 to 2026-07-31 | 4566000000 (4,566 USD m) | approved | True | `ea0e0824-b52e-5c15-9bf6-9e20e5e36ae5` |
| `capex` | 2025-08-01 to 2026-07-31 | 175000000 (175 USD m) | approved | True | `d799632a-fe22-5f3f-961e-3d374381d567` |

## Round-trip

`PgFactStore.get` re-validates every row as a `Fact`; each stored row was then compared field by field with the proposal rebuilt by the builders and the write path: 23 of 23 equal, status `approved`, exportable.

## Evidence for the PDF facts (T4 over the database) — 13 / 13

Each stored PDF fact was passed to `evidence_pane` with the rendition's manifest and its path on disk.

| Metric | Page | Quote lines | Pane |
|---|---:|---:|---|
| `capex` | 60 | 1 | shown — page 60: 1 quote line(s) and the recorded bbox |
| `capex` | 60 | 1 | shown — page 60: 1 quote line(s) and the recorded bbox |
| `headcount` | 12 | 2 | shown — page 12: 2 quote line(s) and the recorded bbox |
| `revenue` | 56 | 1 | shown — page 56: 1 quote line(s) and the recorded bbox |
| `ebit` | 56 | 1 | shown — page 56: 1 quote line(s) and the recorded bbox |
| `net_income` | 56 | 1 | shown — page 56: 1 quote line(s) and the recorded bbox |
| `revenue` | 56 | 1 | shown — page 56: 1 quote line(s) and the recorded bbox |
| `ebit` | 56 | 1 | shown — page 56: 1 quote line(s) and the recorded bbox |
| `net_income` | 56 | 1 | shown — page 56: 1 quote line(s) and the recorded bbox |
| `revenue` | 56 | 1 | shown — page 56: 1 quote line(s) and the recorded bbox |
| `ebit` | 56 | 1 | shown — page 56: 1 quote line(s) and the recorded bbox |
| `net_income` | 56 | 1 | shown — page 56: 1 quote line(s) and the recorded bbox |
| `capex` | 60 | 1 | shown — page 60: 1 quote line(s) and the recorded bbox |

Panes shown: **13 / 13**.

## Evidence for the XBRL facts — 10 / 10

Each stored locator was resolved against the iXBRL filing parsed in this run (the same check the write path applied).

| Metric | Locator | Resolved |
|---|---|---|
| `revenue` | `ixbrl:us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax|d-2023-08-01-2024-07-31|USD|1` | True |
| `revenue` | `ixbrl:us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax|d-2024-08-01-2025-07-31|USD|1` | True |
| `revenue` | `ixbrl:us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax|d-2025-08-01-2026-07-31|USD|1` | True |
| `ebit` | `ixbrl:us-gaap:OperatingIncomeLoss|d-2023-08-01-2024-07-31|USD|1` | True |
| `ebit` | `ixbrl:us-gaap:OperatingIncomeLoss|d-2024-08-01-2025-07-31|USD|1` | True |
| `ebit` | `ixbrl:us-gaap:OperatingIncomeLoss|d-2025-08-01-2026-07-31|USD|1` | True |
| `net_income` | `ixbrl:us-gaap:NetIncomeLoss|d-2023-08-01-2024-07-31|USD|1` | True |
| `net_income` | `ixbrl:us-gaap:NetIncomeLoss|d-2024-08-01-2025-07-31|USD|1` | True |
| `net_income` | `ixbrl:us-gaap:NetIncomeLoss|d-2025-08-01-2026-07-31|USD|1` | True |
| `capex` | `ixbrl:us-gaap:PaymentsToAcquirePropertyPlantAndEquipment|d-2025-08-01-2026-07-31|USD|1` | True |

Locators resolved: **10 / 10**.

## Limits

- Seeding is idempotent only for these 23 proposals: a changed value or quote mints a new id and would be added beside the old row, not replace it.
- The evidence pane draws the page; it does not judge whether the number is the metric the registry defines.
- The XBRL facts cite the locator, not a page; the empty index the writer requires is not evidence and is never read for an XBRL fact.
