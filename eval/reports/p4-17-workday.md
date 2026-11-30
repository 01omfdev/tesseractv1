# P4-17 — the Workday one-page competitor profile, from the live ledger

**Run 2026-11-24T09:51:27.099493+00:00** — `WORKDAY` engagement `160e84a0-7a5f-5866-82db-0731707edbd8`; the ledger holds 18 rows for it and the filing's document `157fdc1f-fcc1-5c21-a080-9cded34b7029` carries all 9. Every cell value is read from those rows; the filing provides the manifest and evidence, not a number.

- Entity: Workday, Inc.
- Source: `CIK0001327811-0001327811-26-000014-wday-20260131.htm`, sha256 `3b401c482239dcca76d68e1920883dd4cec197931ec71152c68e2f7f6734438d`
- Registry version: 1
- Workbook: `eval\reports\workday-profile.xlsx`

## Fiscal periods

| Fiscal year | Period start | Period end |
| --- | --- | --- |
| FY2024 | 2023-02-01 | 2024-01-31 |
| FY2025 | 2024-02-01 | 2025-01-31 |
| FY2026 | 2025-02-01 | 2026-01-31 |

## Cell-bearing facts (9)

| metric | label | Period start | Period end | Value (USD) | Fact id |
| --- | --- | --- | --- | ---: | --- |
| revenue | Revenue | 2023-02-01 | 2024-01-31 | 7,259 | `3e68f1e8-68a4-543b-8c59-ca87b62f020a` |
| revenue | Revenue | 2024-02-01 | 2025-01-31 | 8,446 | `ceedefda-86cb-5cd4-979a-8c1230548cc0` |
| revenue | Revenue | 2025-02-01 | 2026-01-31 | 9,552 | `274d4813-bc39-57dc-923c-6598c535c1a7` |
| ebit | Operating income | 2023-02-01 | 2024-01-31 | 183 | `b10ad7ae-4e5c-5ccf-967b-4515bbca1ca8` |
| ebit | Operating income | 2024-02-01 | 2025-01-31 | 415 | `46218f6d-700b-5265-9e8f-d81438ae3992` |
| ebit | Operating income | 2025-02-01 | 2026-01-31 | 721 | `82ca9a83-6e28-552d-81af-3d0d810150bd` |
| net_income | Net income | 2023-02-01 | 2024-01-31 | 1,381 | `d580bd0d-c998-50b1-8df7-329ca93a2058` |
| net_income | Net income | 2024-02-01 | 2025-01-31 | 526 | `9c7a64a6-4187-5be1-bf91-034749845988` |
| net_income | Net income | 2025-02-01 | 2026-01-31 | 693 | `774b961c-0b21-5d33-890e-49ee0fea2541` |

## Render

- Charts: Revenue, FY2024-FY2026; EBIT & Net income / Revenue, FY2024-FY2026.
- Export gate: 0 defect(s).
- Per-cell comment resolution: 9 / 9 fact ids resolve to a stored, approved row.

Result: passed.
