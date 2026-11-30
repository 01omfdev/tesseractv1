# P4-19 — the one-page pack built from the live ledger

**Run 2026-11-25T07:28:14.239641+00:00** — the ledger holds 23 rows for engagement `8a0b1c12-b0b5-53f1-a585-74217bc7d56a`; 10 are from the filing's document (`bc452cdc-fbd3-58b5-827e-dbf5c5812e03`) and only those are assembled. The filing is not parsed to obtain a number.

## Cell-bearing facts (10)

| metric | label | period start | period end | value (USD) | fact id |
| --- | --- | --- | --- | --- | --- |
| revenue | Revenue | 2023-08-01 | 2024-07-31 | 16,285,000,000 | `37f467a8-22e6-54e3-9fb7-9f69967413d5` |
| revenue | Revenue | 2024-08-01 | 2025-07-31 | 18,831,000,000 | `ded445f0-fdb6-5951-b4c8-cfaf3784cba4` |
| revenue | Revenue | 2025-08-01 | 2026-07-31 | 21,448,000,000 | `b65f6df4-e033-53d6-ab2b-16ef19c38ef6` |
| ebit | Operating income | 2023-08-01 | 2024-07-31 | 3,630,000,000 | `58bfdb53-3327-53d8-818e-7d012f454492` |
| ebit | Operating income | 2024-08-01 | 2025-07-31 | 4,923,000,000 | `96fc1b59-15d2-53d5-b5b8-e795193b6a77` |
| ebit | Operating income | 2025-08-01 | 2026-07-31 | 5,884,000,000 | `779a9377-83fb-51f1-ba8e-08aba3a2b1d0` |
| net_income | Net income | 2023-08-01 | 2024-07-31 | 2,963,000,000 | `47e74928-d1ad-5758-a328-5b5c1f4538ca` |
| net_income | Net income | 2024-08-01 | 2025-07-31 | 3,869,000,000 | `cd2f6e72-a8f4-5983-b5b8-edfc6aaa7e02` |
| net_income | Net income | 2025-08-01 | 2026-07-31 | 4,566,000,000 | `ea0e0824-b52e-5c15-9bf6-9e20e5e36ae5` |
| capex | Capital expenditure | 2025-08-01 | 2026-07-31 | 175,000,000 | `d799632a-fe22-5f3f-961e-3d374381d567` |

## Metric groups in the ledger (5)

| metric | label | ledger rows | on this page |
| --- | --- | --- | --- |
| capex | Capital expenditure | 4 | 1 |
| ebit | Operating income | 6 | 3 |
| headcount | Headcount | 1 | 0 |
| net_income | Net income | 6 | 3 |
| revenue | Revenue | 6 | 3 |

`headcount` is a page-evidenced fact from the PDF rendition — a different document, and `SelectedFact` accepts XBRL only — so this XBRL page does not carry it. It stays in the ledger and in the P1 provenance report.

## Package-part comparison

- Workbook `eval\reports\intuit-one-page.xlsx`: 21 members, **identical**; `docProps/core.xml` is compared with its `dcterms:created`/`dcterms:modified` stripped, and every member is then byte-identical (zip entry write times are headers, not members).
- Annex `eval\reports\intuit-one-page-annex.docx`: 5 members, **identical**.
- Committed artefacts rewritten by the ledger path: yes.

Result: passed.
