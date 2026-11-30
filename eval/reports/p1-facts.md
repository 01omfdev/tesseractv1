# P1-20 - fifty verified facts across the three D2 filings

Run 2026-11-24T05:32:10.878865+00:00. The live ledger holds **50 approved, exportable facts**: 50 listed below. This run wrote 18 and found 0 already present. Seeded instant `2026-11-24T06:00:00+00:00`; the connection URL is not recorded.

Every row entered through `write_fact`: page-derived facts carry a page, quote, character offsets and a bbox built from the quote's word boxes; XBRL facts carry a locator the write path resolved against the parsed filing. The evidence sha256 is the hash of the source document the row cites; the row's `source_doc_id` is the UUIDv5 over that hash.

| Company and document | Page facts | XBRL facts |
|---|---:|---:|
| Intuit - 10-K PDF | 13 | 0 |
| Intuit - 10-K iXBRL | 0 | 10 |
| Workday - 10-K iXBRL | 0 | 9 |
| Workday - 10-K PDF | 9 | 0 |
| Sage - Annual Report FY25 | 9 | 0 |

## The fifty facts

| # | Company | Metric | Period | Value | Unit | Currency | Basis | Method | Page / locator | Evidence sha256 | Status | Fact id |
|---:|---|---|---|---:|---|---|---|---|---|---|---|---|
| 1 | Intuit - 10-K PDF | `capex` | 2023-08-01 to 2024-07-31 | 191,000,000 | currency | USD | reported | table | p60 | `4472967627eca8e4...` | approved | `2660184a-53e4-5b5d-8b15-972d2e203aa7` |
| 2 | Intuit - 10-K PDF | `capex` | 2024-08-01 to 2025-07-31 | 84,000,000 | currency | USD | reported | table | p60 | `4472967627eca8e4...` | approved | `1da68791-b311-58ca-be0a-66383803bde9` |
| 3 | Intuit - 10-K PDF | `capex` | 2025-08-01 to 2026-07-31 | 175,000,000 | currency | USD | reported | table | p60 | `4472967627eca8e4...` | approved | `b2409f3c-8c2c-5655-9d95-d5b9f6c62958` |
| 4 | Intuit - 10-K PDF | `ebit` | 2023-08-01 to 2024-07-31 | 3,630,000,000 | currency | USD | reported | table | p56 | `4472967627eca8e4...` | approved | `e8c88691-5f19-527c-ba77-c0a38eda06ac` |
| 5 | Intuit - 10-K PDF | `ebit` | 2024-08-01 to 2025-07-31 | 4,923,000,000 | currency | USD | reported | table | p56 | `4472967627eca8e4...` | approved | `597d6f2a-52cd-59f0-81f2-2f9572940990` |
| 6 | Intuit - 10-K PDF | `ebit` | 2025-08-01 to 2026-07-31 | 5,884,000,000 | currency | USD | reported | table | p56 | `4472967627eca8e4...` | approved | `5f584027-0550-5077-81c3-e3ede5411afd` |
| 7 | Intuit - 10-K PDF | `headcount` | 2026-07-31 | 18,600 | count | - | reported | text | p12 | `4472967627eca8e4...` | approved | `d5c88d38-2cff-5466-82d3-d5a459761bcb` |
| 8 | Intuit - 10-K PDF | `net_income` | 2023-08-01 to 2024-07-31 | 2,963,000,000 | currency | USD | reported | table | p56 | `4472967627eca8e4...` | approved | `a8ce3eb6-6591-5560-8c9d-80e90dca8d39` |
| 9 | Intuit - 10-K PDF | `net_income` | 2024-08-01 to 2025-07-31 | 3,869,000,000 | currency | USD | reported | table | p56 | `4472967627eca8e4...` | approved | `a7b18cc1-6690-57f0-a61e-f1f96314433c` |
| 10 | Intuit - 10-K PDF | `net_income` | 2025-08-01 to 2026-07-31 | 4,566,000,000 | currency | USD | reported | table | p56 | `4472967627eca8e4...` | approved | `b5f0a8b6-3ba0-5dce-a414-a69c3f722cb2` |
| 11 | Intuit - 10-K PDF | `revenue` | 2023-08-01 to 2024-07-31 | 16,285,000,000 | currency | USD | reported | table | p56 | `4472967627eca8e4...` | approved | `ecf289b4-d939-5e6b-b0f8-b979d1eb5748` |
| 12 | Intuit - 10-K PDF | `revenue` | 2024-08-01 to 2025-07-31 | 18,831,000,000 | currency | USD | reported | table | p56 | `4472967627eca8e4...` | approved | `db6c84e2-5fbe-54d5-8689-d6d0d83e644f` |
| 13 | Intuit - 10-K PDF | `revenue` | 2025-08-01 to 2026-07-31 | 21,448,000,000 | currency | USD | reported | table | p56 | `4472967627eca8e4...` | approved | `b3f2084b-9b0b-5770-bc3c-b7963ecfd3e7` |
| 14 | Intuit - 10-K iXBRL | `capex` | 2025-08-01 to 2026-07-31 | 175,000,000 | currency | USD | reported | xbrl | `ixbrl:us-gaap:PaymentsToAcquirePropertyPlantAndEquipment|d-2025-08-01-2026-07-31|USD|1` | `b2ec8eabfef57e37...` | approved | `d799632a-fe22-5f3f-961e-3d374381d567` |
| 15 | Intuit - 10-K iXBRL | `ebit` | 2023-08-01 to 2024-07-31 | 3,630,000,000 | currency | USD | reported | xbrl | `ixbrl:us-gaap:OperatingIncomeLoss|d-2023-08-01-2024-07-31|USD|1` | `b2ec8eabfef57e37...` | approved | `58bfdb53-3327-53d8-818e-7d012f454492` |
| 16 | Intuit - 10-K iXBRL | `ebit` | 2024-08-01 to 2025-07-31 | 4,923,000,000 | currency | USD | reported | xbrl | `ixbrl:us-gaap:OperatingIncomeLoss|d-2024-08-01-2025-07-31|USD|1` | `b2ec8eabfef57e37...` | approved | `96fc1b59-15d2-53d5-b5b8-e795193b6a77` |
| 17 | Intuit - 10-K iXBRL | `ebit` | 2025-08-01 to 2026-07-31 | 5,884,000,000 | currency | USD | reported | xbrl | `ixbrl:us-gaap:OperatingIncomeLoss|d-2025-08-01-2026-07-31|USD|1` | `b2ec8eabfef57e37...` | approved | `779a9377-83fb-51f1-ba8e-08aba3a2b1d0` |
| 18 | Intuit - 10-K iXBRL | `net_income` | 2023-08-01 to 2024-07-31 | 2,963,000,000 | currency | USD | reported | xbrl | `ixbrl:us-gaap:NetIncomeLoss|d-2023-08-01-2024-07-31|USD|1` | `b2ec8eabfef57e37...` | approved | `47e74928-d1ad-5758-a328-5b5c1f4538ca` |
| 19 | Intuit - 10-K iXBRL | `net_income` | 2024-08-01 to 2025-07-31 | 3,869,000,000 | currency | USD | reported | xbrl | `ixbrl:us-gaap:NetIncomeLoss|d-2024-08-01-2025-07-31|USD|1` | `b2ec8eabfef57e37...` | approved | `cd2f6e72-a8f4-5983-b5b8-edfc6aaa7e02` |
| 20 | Intuit - 10-K iXBRL | `net_income` | 2025-08-01 to 2026-07-31 | 4,566,000,000 | currency | USD | reported | xbrl | `ixbrl:us-gaap:NetIncomeLoss|d-2025-08-01-2026-07-31|USD|1` | `b2ec8eabfef57e37...` | approved | `ea0e0824-b52e-5c15-9bf6-9e20e5e36ae5` |
| 21 | Intuit - 10-K iXBRL | `revenue` | 2023-08-01 to 2024-07-31 | 16,285,000,000 | currency | USD | reported | xbrl | `ixbrl:us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax|d-2023-08-01-2024-07-31|USD|1` | `b2ec8eabfef57e37...` | approved | `37f467a8-22e6-54e3-9fb7-9f69967413d5` |
| 22 | Intuit - 10-K iXBRL | `revenue` | 2024-08-01 to 2025-07-31 | 18,831,000,000 | currency | USD | reported | xbrl | `ixbrl:us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax|d-2024-08-01-2025-07-31|USD|1` | `b2ec8eabfef57e37...` | approved | `ded445f0-fdb6-5951-b4c8-cfaf3784cba4` |
| 23 | Intuit - 10-K iXBRL | `revenue` | 2025-08-01 to 2026-07-31 | 21,448,000,000 | currency | USD | reported | xbrl | `ixbrl:us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax|d-2025-08-01-2026-07-31|USD|1` | `b2ec8eabfef57e37...` | approved | `b65f6df4-e033-53d6-ab2b-16ef19c38ef6` |
| 24 | Workday - 10-K iXBRL | `ebit` | 2023-02-01 to 2024-01-31 | 183,000,000 | currency | USD | reported | xbrl | `ixbrl:us-gaap:OperatingIncomeLoss|d-2023-02-01-2024-01-31|USD|1` | `3b401c482239dcca...` | approved | `b10ad7ae-4e5c-5ccf-967b-4515bbca1ca8` |
| 25 | Workday - 10-K iXBRL | `ebit` | 2024-02-01 to 2025-01-31 | 415,000,000 | currency | USD | reported | xbrl | `ixbrl:us-gaap:OperatingIncomeLoss|d-2024-02-01-2025-01-31|USD|1` | `3b401c482239dcca...` | approved | `46218f6d-700b-5265-9e8f-d81438ae3992` |
| 26 | Workday - 10-K iXBRL | `ebit` | 2025-02-01 to 2026-01-31 | 721,000,000 | currency | USD | reported | xbrl | `ixbrl:us-gaap:OperatingIncomeLoss|d-2025-02-01-2026-01-31|USD|1` | `3b401c482239dcca...` | approved | `82ca9a83-6e28-552d-81af-3d0d810150bd` |
| 27 | Workday - 10-K iXBRL | `net_income` | 2023-02-01 to 2024-01-31 | 1,381,000,000 | currency | USD | reported | xbrl | `ixbrl:us-gaap:NetIncomeLoss|d-2023-02-01-2024-01-31|USD|1` | `3b401c482239dcca...` | approved | `d580bd0d-c998-50b1-8df7-329ca93a2058` |
| 28 | Workday - 10-K iXBRL | `net_income` | 2024-02-01 to 2025-01-31 | 526,000,000 | currency | USD | reported | xbrl | `ixbrl:us-gaap:NetIncomeLoss|d-2024-02-01-2025-01-31|USD|1` | `3b401c482239dcca...` | approved | `9c7a64a6-4187-5be1-bf91-034749845988` |
| 29 | Workday - 10-K iXBRL | `net_income` | 2025-02-01 to 2026-01-31 | 693,000,000 | currency | USD | reported | xbrl | `ixbrl:us-gaap:NetIncomeLoss|d-2025-02-01-2026-01-31|USD|1` | `3b401c482239dcca...` | approved | `774b961c-0b21-5d33-890e-49ee0fea2541` |
| 30 | Workday - 10-K iXBRL | `revenue` | 2023-02-01 to 2024-01-31 | 7,259,000,000 | currency | USD | reported | xbrl | `ixbrl:us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax|d-2023-02-01-2024-01-31|USD|1` | `3b401c482239dcca...` | approved | `3e68f1e8-68a4-543b-8c59-ca87b62f020a` |
| 31 | Workday - 10-K iXBRL | `revenue` | 2024-02-01 to 2025-01-31 | 8,446,000,000 | currency | USD | reported | xbrl | `ixbrl:us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax|d-2024-02-01-2025-01-31|USD|1` | `3b401c482239dcca...` | approved | `ceedefda-86cb-5cd4-979a-8c1230548cc0` |
| 32 | Workday - 10-K iXBRL | `revenue` | 2025-02-01 to 2026-01-31 | 9,552,000,000 | currency | USD | reported | xbrl | `ixbrl:us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax|d-2025-02-01-2026-01-31|USD|1` | `3b401c482239dcca...` | approved | `274d4813-bc39-57dc-923c-6598c535c1a7` |
| 33 | Workday - 10-K PDF | `ebit` | 2023-02-01 to 2024-01-31 | 183,000,000 | currency | USD | reported | table | p60 | `457cb4e2ba5d0106...` | approved | `7b5a5f27-bc2d-5959-a41e-06fcd712529e` |
| 34 | Workday - 10-K PDF | `ebit` | 2024-02-01 to 2025-01-31 | 415,000,000 | currency | USD | reported | table | p60 | `457cb4e2ba5d0106...` | approved | `e0ea8a8f-ec93-576a-b4e3-7dbd5804f0cb` |
| 35 | Workday - 10-K PDF | `ebit` | 2025-02-01 to 2026-01-31 | 721,000,000 | currency | USD | reported | table | p60 | `457cb4e2ba5d0106...` | approved | `fd0657b3-704d-5b44-b589-033b7a487ad7` |
| 36 | Workday - 10-K PDF | `net_income` | 2023-02-01 to 2024-01-31 | 1,381,000,000 | currency | USD | reported | table | p60 | `457cb4e2ba5d0106...` | approved | `c8cb2b67-225c-5c8d-acfb-721fd4e971e0` |
| 37 | Workday - 10-K PDF | `net_income` | 2024-02-01 to 2025-01-31 | 526,000,000 | currency | USD | reported | table | p60 | `457cb4e2ba5d0106...` | approved | `a34d2f88-d7fe-5c16-b255-a6f3365a43ae` |
| 38 | Workday - 10-K PDF | `net_income` | 2025-02-01 to 2026-01-31 | 693,000,000 | currency | USD | reported | table | p60 | `457cb4e2ba5d0106...` | approved | `cc8af11e-8138-54c2-99bc-33aadc4a9aec` |
| 39 | Workday - 10-K PDF | `revenue` | 2023-02-01 to 2024-01-31 | 7,259,000,000 | currency | USD | reported | table | p60 | `457cb4e2ba5d0106...` | approved | `337edc9c-e796-5f03-a5fe-382b3aab6544` |
| 40 | Workday - 10-K PDF | `revenue` | 2024-02-01 to 2025-01-31 | 8,446,000,000 | currency | USD | reported | table | p60 | `457cb4e2ba5d0106...` | approved | `55d27dc4-6131-5e94-b320-78fe90f57e21` |
| 41 | Workday - 10-K PDF | `revenue` | 2025-02-01 to 2026-01-31 | 9,552,000,000 | currency | USD | reported | table | p60 | `457cb4e2ba5d0106...` | approved | `77942932-0899-5f57-9f66-3abe4ebceec8` |
| 42 | Sage - Annual Report FY25 | `capex` | 2023-10-01 to 2024-09-30 | 19,000,000 | currency | GBP | reported | table | p181 | `21ffd95fa8b4419d...` | approved | `e5f0f774-4995-5ee2-bbeb-4dbc43ecdbc2` |
| 43 | Sage - Annual Report FY25 | `capex` | 2024-10-01 to 2025-09-30 | 41,000,000 | currency | GBP | reported | table | p181 | `21ffd95fa8b4419d...` | approved | `c23b9f90-e898-5c4e-a1e8-efef63014ac6` |
| 44 | Sage - Annual Report FY25 | `ebit` | 2023-10-01 to 2024-09-30 | 452,000,000 | currency | GBP | reported | table | p176 | `21ffd95fa8b4419d...` | approved | `6d5af754-4588-5b71-b98a-db6d1d6c3109` |
| 45 | Sage - Annual Report FY25 | `ebit` | 2024-10-01 to 2025-09-30 | 530,000,000 | currency | GBP | reported | table | p176 | `21ffd95fa8b4419d...` | approved | `5d8a5657-7c87-5c5f-8f8c-786b104318be` |
| 46 | Sage - Annual Report FY25 | `gross_profit` | 2023-10-01 to 2024-09-30 | 2,164,000,000 | currency | GBP | reported | table | p176 | `21ffd95fa8b4419d...` | approved | `05322f82-db63-572e-ac38-bf5212476b53` |
| 47 | Sage - Annual Report FY25 | `gross_profit` | 2024-10-01 to 2025-09-30 | 2,330,000,000 | currency | GBP | reported | table | p176 | `21ffd95fa8b4419d...` | approved | `2c91ac8e-5cf7-5a05-b6fd-a65528c4b0d4` |
| 48 | Sage - Annual Report FY25 | `net_debt` | 2025-09-30 | 1,189,000,000 | currency | GBP | reported | text | p55 | `21ffd95fa8b4419d...` | approved | `301701b2-11ec-51f5-acbc-079c59527e4e` |
| 49 | Sage - Annual Report FY25 | `net_income` | 2023-10-01 to 2024-09-30 | 323,000,000 | currency | GBP | reported | table | p176 | `21ffd95fa8b4419d...` | approved | `6ab5bb61-ac8c-54b0-814c-ba23e187b5cb` |
| 50 | Sage - Annual Report FY25 | `net_income` | 2024-10-01 to 2025-09-30 | 369,000,000 | currency | GBP | reported | table | p176 | `21ffd95fa8b4419d...` | approved | `04455728-4bc1-552d-8e09-93fab30d1dab` |

## Evidence

- Page facts: **31 / 31** re-verified against their saved index - the quote sits at the recorded offsets and the recorded bbox contains the quote's first and last word.
- XBRL facts: **19 / 19** locators resolve in the filing they cite.
- Table facts: the 17 new ones reconcile to the statement's own stated total with difference 0 at write time; the 12 pre-existing Intuit table facts were reconciled when they were written.

## Rendered citations

Every distinct page cited by the fifty rows was rendered once from its rendition:

| Company | Document | Page | PNG bytes | Page size |
|---|---|---:|---:|---|
| Intuit | INTU-10K-FY2026-0000896878-26-000037.pdf | 12 | 83,962 | 612.0 x 792.0 |
| Intuit | INTU-10K-FY2026-0000896878-26-000037.pdf | 56 | 33,108 | 612.0 x 792.0 |
| Intuit | INTU-10K-FY2026-0000896878-26-000037.pdf | 60 | 54,041 | 612.0 x 792.0 |
| Sage | SAGE-AR-FY2025.pdf | 55 | 48,820 | 595.3 x 841.9 |
| Sage | SAGE-AR-FY2025.pdf | 176 | 24,143 | 595.3 x 841.9 |
| Sage | SAGE-AR-FY2025.pdf | 181 | 42,003 | 595.3 x 841.9 |
| Workday | WDAY-10K-FY2026.pdf | 60 | 33,426 | 612.0 x 792.0 |

## Refusals proved offline

- A fact whose page is outside the index is refused by `write_fact` with `source_page 999 is outside 1..2` (the index's own page count), and the builder refuses a page outside the plan before a fact exists (`tests/source_ledger/test_p1_facts_50.py`).
- A document whose bytes no longer hash to the manifest is refused before any fact is built: `<file>: sha256/bytes ... do not match the manifest ...` (same test file).

## Limits

- The nine Workday PDF facts corroborate the nine Workday XBRL facts for the same series; they are a second observation from a distinct document, not a replacement.
- Sage values are GBP and come from the issuer's Annual Report and Accounts, not from the image-only Companies House scan; no OCR was used.
- No journal, review action or cockpit row was written by this run; the fact table is the only system of record touched.
