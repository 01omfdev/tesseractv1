# P1-20 second slice — page evidence for the ten one-page facts

Run: 2026-11-22T16:38:55.185450+00:00.

## Rendition

- URL: https://investors.intuit.com/sec-filings/all-sec-filings/content/0000896878-26-000037/0000896878-26-000037.pdf
- sha256: `4472967627eca8e461bfdf03a9fed66c394035af2361beb5d07ff4a6c0ef8160` (2,678,826 bytes), 105 pages
- Manifest doc_id: `1a5eaa25-1b6c-5040-9262-08f193d93eb6`; index: `eval/source_ledger/d2/indices/4472967627eca8e461bfdf03a9fed66c394035af2361beb5d07ff4a6c0ef8160.json`
- The SEC-filed HTM remains the source of record; this PDF is the page-addressable rendition of the same accession. The XBRL facts for the same series stay in place, so each pair is corroboration across two documents, not a duplicate.

## Facts

| Metric | Period | Value (USD m) | Page | Status |
|---|---|---|---|---|
| `revenue` | 2025-08-01 to 2026-07-31 | 21,448 | p56 | approved |
| `ebit` | 2025-08-01 to 2026-07-31 | 5,884 | p56 | approved |
| `net_income` | 2025-08-01 to 2026-07-31 | 4,566 | p56 | approved |
| `revenue` | 2024-08-01 to 2025-07-31 | 18,831 | p56 | approved |
| `ebit` | 2024-08-01 to 2025-07-31 | 4,923 | p56 | approved |
| `net_income` | 2024-08-01 to 2025-07-31 | 3,869 | p56 | approved |
| `revenue` | 2023-08-01 to 2024-07-31 | 16,285 | p56 | approved |
| `ebit` | 2023-08-01 to 2024-07-31 | 3,630 | p56 | approved |
| `net_income` | 2023-08-01 to 2024-07-31 | 2,963 | p56 | approved |
| `capex` | 2025-08-01 to 2026-07-31 | 175 | p60 | approved |

## Reconciliation

| Metric | Period | Rows | Computed | Stated | Difference |
|---|---|---|---|---|---|
| `revenue` | 2025-08-01 | 18,911, 2,537 | 21,448 | 21,448 | 0 |
| `ebit` | 2025-08-01 | 21,448, -15,564 | 5,884 | 5,884 | 0 |
| `net_income` | 2025-08-01 | 6,017, -1,451 | 4,566 | 4,566 | 0 |
| `revenue` | 2024-08-01 | 16,400, 2,431 | 18,831 | 18,831 | 0 |
| `ebit` | 2024-08-01 | 18,831, -13,908 | 4,923 | 4,923 | 0 |
| `net_income` | 2024-08-01 | 4,834, -965 | 3,869 | 3,869 | 0 |
| `revenue` | 2023-08-01 | 13,861, 2,424 | 16,285 | 16,285 | 0 |
| `ebit` | 2023-08-01 | 16,285, -12,655 | 3,630 | 3,630 | 0 |
| `net_income` | 2023-08-01 | 3,550, -587 | 2,963 | 2,963 | 0 |
| `capex` | 2025-08-01 | -3,892, 547, 2,554, -175, -46, 0, -6,755, 2,210, 4,253, -108 | -1,412 | -1,412 | 0 |

## Evidence

| Metric | Quote | Offsets | bbox |
|---|---|---|---|
| `revenue` | Total net revenue 21,448 18,831 16,285 | 236..274 | (70.1, 150.8, 558.5, 159.8) |
| `ebit` | Operating income 5,884 4,923 3,630 | 705..739 | (70.1, 330.8, 558.5, 339.8) |
| `net_income` | Net income $ 4,566 $ 3,869 $ 2,963 | 898..932 | (52.1, 405.8, 558.5, 414.8) |
| `revenue` | Total net revenue 21,448 18,831 16,285 | 236..274 | (70.1, 150.8, 558.5, 159.8) |
| `ebit` | Operating income 5,884 4,923 3,630 | 705..739 | (70.1, 330.8, 558.5, 339.8) |
| `net_income` | Net income $ 4,566 $ 3,869 $ 2,963 | 898..932 | (52.1, 405.8, 558.5, 414.8) |
| `revenue` | Total net revenue 21,448 18,831 16,285 | 236..274 | (70.1, 150.8, 558.5, 159.8) |
| `ebit` | Operating income 5,884 4,923 3,630 | 705..739 | (70.1, 330.8, 558.5, 339.8) |
| `net_income` | Net income $ 4,566 $ 3,869 $ 2,963 | 898..932 | (52.1, 405.8, 558.5, 414.8) |
| `capex` | Purchases of property and equipment (175) (84) (191) | 1464..1516 | (58.9, 520.5, 560.9, 529.5) |

## Verification

Every fact is written through `write_fact`: quote-on-page, bbox containment and the table reconciliation above run before the fact is stored, and approval is refused unless all three held. `assert_exportable` then passes on each stored fact.

## Limits

- The ten facts are corroboration of the XBRL facts, not a replacement; the ledger still holds both observations.
- The same figures repeat on the MD&A page (p39) and the selected-data pages (p94-95). Only the statement page is cited, because it is the audited statement.
- Revenue reconciles from service plus product; operating income from revenue less total costs and expenses; net income from pre-tax income less tax. These are row-wise differences against stated totals, not a single column sum.
