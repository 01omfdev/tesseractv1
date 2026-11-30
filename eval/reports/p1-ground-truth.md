# P1-21 — ground truth check (draft, not hand-checked)

Generated 2026-11-24T06:23:59.971871+00:00 by `scripts/p1_ground_truth.py`. Compared `eval/golden/facts.csv` with every row in the live `cddw_dev` fact table.
The connection URL is not recorded. This run wrote no fact, action or journal row.

> **Status: not hand-checked.** P1-21 stays open until the founder reads the 50 rows against the filings. This script proves the ledger agrees with the draft CSV; it does not replace the hand-check.

## Checks

| Check | Result |
|---|---|
| CSV rows | 50 |
| Ledger facts | 50 |
| Rows compared | 50 |
| Field mismatches | 0 |
| Ledger rows missing from the CSV | 0 |
| CSV rows missing from the ledger | 0 |
| Repeated CSV ids | 0 |
| Exit | 0 |

Compared fields: metric, value, unit, currency, period shape, method, page or locator, document (source sha256 → doc id), and the quote for page facts. The XBRL `quote` is the tag's displayed text, kept for review and not compared.

## Mismatches

None.

## Rows on one side only

None.

## The 50 rows

Expected values are in base units, transcribed from the printed statement line or the tagged display text named by the evidence reference — not copied from the fact table. Source sha256 is shortened for the table; the CSV has the full value.

| # | Company | Metric | Period | Expected value | Evidence | Quote | Source sha256 | Check |
|---:|---|---|---|---:|---|---|---|---|
| 1 | Intuit | `capex` | 2023-08-01 to 2024-07-31 | 191,000,000 | p60 | Purchases of property and equipment (175) (84) (191) | `4472967627ec...` | match |
| 2 | Intuit | `capex` | 2024-08-01 to 2025-07-31 | 84,000,000 | p60 | Purchases of property and equipment (175) (84) (191) | `4472967627ec...` | match |
| 3 | Intuit | `capex` | 2025-08-01 to 2026-07-31 | 175,000,000 | p60 | Purchases of property and equipment (175) (84) (191) | `4472967627ec...` | match |
| 4 | Intuit | `capex` | 2025-08-01 to 2026-07-31 | 175,000,000 | ixbrl:us-gaap:PaymentsToAcquirePropertyPlantAndEquipment\|d-2025-08-01-2026-07-31\|USD\|1 | 175 | `b2ec8eabfef5...` | match |
| 5 | Intuit | `ebit` | 2023-08-01 to 2024-07-31 | 3,630,000,000 | p56 | Operating income 5,884 4,923 3,630 | `4472967627ec...` | match |
| 6 | Intuit | `ebit` | 2023-08-01 to 2024-07-31 | 3,630,000,000 | ixbrl:us-gaap:OperatingIncomeLoss\|d-2023-08-01-2024-07-31\|USD\|1 | 3,630 | `b2ec8eabfef5...` | match |
| 7 | Intuit | `ebit` | 2024-08-01 to 2025-07-31 | 4,923,000,000 | p56 | Operating income 5,884 4,923 3,630 | `4472967627ec...` | match |
| 8 | Intuit | `ebit` | 2024-08-01 to 2025-07-31 | 4,923,000,000 | ixbrl:us-gaap:OperatingIncomeLoss\|d-2024-08-01-2025-07-31\|USD\|1 | 4,923 | `b2ec8eabfef5...` | match |
| 9 | Intuit | `ebit` | 2025-08-01 to 2026-07-31 | 5,884,000,000 | p56 | Operating income 5,884 4,923 3,630 | `4472967627ec...` | match |
| 10 | Intuit | `ebit` | 2025-08-01 to 2026-07-31 | 5,884,000,000 | ixbrl:us-gaap:OperatingIncomeLoss\|d-2025-08-01-2026-07-31\|USD\|1 | 5,884 | `b2ec8eabfef5...` | match |
| 11 | Intuit | `headcount` | 2026-07-31 | 18,600 | p12 | As of July 31, 2026, we had approximately 18,600 employees in seven countries. | `4472967627ec...` | match |
| 12 | Intuit | `net_income` | 2023-08-01 to 2024-07-31 | 2,963,000,000 | p56 | Net income $ 4,566 $ 3,869 $ 2,963 | `4472967627ec...` | match |
| 13 | Intuit | `net_income` | 2023-08-01 to 2024-07-31 | 2,963,000,000 | ixbrl:us-gaap:NetIncomeLoss\|d-2023-08-01-2024-07-31\|USD\|1 | 2,963 | `b2ec8eabfef5...` | match |
| 14 | Intuit | `net_income` | 2024-08-01 to 2025-07-31 | 3,869,000,000 | p56 | Net income $ 4,566 $ 3,869 $ 2,963 | `4472967627ec...` | match |
| 15 | Intuit | `net_income` | 2024-08-01 to 2025-07-31 | 3,869,000,000 | ixbrl:us-gaap:NetIncomeLoss\|d-2024-08-01-2025-07-31\|USD\|1 | 3,869 | `b2ec8eabfef5...` | match |
| 16 | Intuit | `net_income` | 2025-08-01 to 2026-07-31 | 4,566,000,000 | p56 | Net income $ 4,566 $ 3,869 $ 2,963 | `4472967627ec...` | match |
| 17 | Intuit | `net_income` | 2025-08-01 to 2026-07-31 | 4,566,000,000 | ixbrl:us-gaap:NetIncomeLoss\|d-2025-08-01-2026-07-31\|USD\|1 | 4,566 | `b2ec8eabfef5...` | match |
| 18 | Intuit | `revenue` | 2023-08-01 to 2024-07-31 | 16,285,000,000 | p56 | Total net revenue 21,448 18,831 16,285 | `4472967627ec...` | match |
| 19 | Intuit | `revenue` | 2023-08-01 to 2024-07-31 | 16,285,000,000 | ixbrl:us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax\|d-2023-08-01-2024-07-31\|USD\|1 | 16,285 | `b2ec8eabfef5...` | match |
| 20 | Intuit | `revenue` | 2024-08-01 to 2025-07-31 | 18,831,000,000 | p56 | Total net revenue 21,448 18,831 16,285 | `4472967627ec...` | match |
| 21 | Intuit | `revenue` | 2024-08-01 to 2025-07-31 | 18,831,000,000 | ixbrl:us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax\|d-2024-08-01-2025-07-31\|USD\|1 | 18,831 | `b2ec8eabfef5...` | match |
| 22 | Intuit | `revenue` | 2025-08-01 to 2026-07-31 | 21,448,000,000 | p56 | Total net revenue 21,448 18,831 16,285 | `4472967627ec...` | match |
| 23 | Intuit | `revenue` | 2025-08-01 to 2026-07-31 | 21,448,000,000 | ixbrl:us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax\|d-2025-08-01-2026-07-31\|USD\|1 | 21,448 | `b2ec8eabfef5...` | match |
| 24 | Workday | `ebit` | 2023-02-01 to 2024-01-31 | 183,000,000 | p60 | Operating income 721 415 183 | `457cb4e2ba5d...` | match |
| 25 | Workday | `ebit` | 2023-02-01 to 2024-01-31 | 183,000,000 | ixbrl:us-gaap:OperatingIncomeLoss\|d-2023-02-01-2024-01-31\|USD\|1 | 183 | `3b401c482239...` | match |
| 26 | Workday | `ebit` | 2024-02-01 to 2025-01-31 | 415,000,000 | p60 | Operating income 721 415 183 | `457cb4e2ba5d...` | match |
| 27 | Workday | `ebit` | 2024-02-01 to 2025-01-31 | 415,000,000 | ixbrl:us-gaap:OperatingIncomeLoss\|d-2024-02-01-2025-01-31\|USD\|1 | 415 | `3b401c482239...` | match |
| 28 | Workday | `ebit` | 2025-02-01 to 2026-01-31 | 721,000,000 | p60 | Operating income 721 415 183 | `457cb4e2ba5d...` | match |
| 29 | Workday | `ebit` | 2025-02-01 to 2026-01-31 | 721,000,000 | ixbrl:us-gaap:OperatingIncomeLoss\|d-2025-02-01-2026-01-31\|USD\|1 | 721 | `3b401c482239...` | match |
| 30 | Workday | `net_income` | 2023-02-01 to 2024-01-31 | 1,381,000,000 | p60 | Net income $ 693 $ 526 $ 1,381 | `457cb4e2ba5d...` | match |
| 31 | Workday | `net_income` | 2023-02-01 to 2024-01-31 | 1,381,000,000 | ixbrl:us-gaap:NetIncomeLoss\|d-2023-02-01-2024-01-31\|USD\|1 | 1,381 | `3b401c482239...` | match |
| 32 | Workday | `net_income` | 2024-02-01 to 2025-01-31 | 526,000,000 | p60 | Net income $ 693 $ 526 $ 1,381 | `457cb4e2ba5d...` | match |
| 33 | Workday | `net_income` | 2024-02-01 to 2025-01-31 | 526,000,000 | ixbrl:us-gaap:NetIncomeLoss\|d-2024-02-01-2025-01-31\|USD\|1 | 526 | `3b401c482239...` | match |
| 34 | Workday | `net_income` | 2025-02-01 to 2026-01-31 | 693,000,000 | p60 | Net income $ 693 $ 526 $ 1,381 | `457cb4e2ba5d...` | match |
| 35 | Workday | `net_income` | 2025-02-01 to 2026-01-31 | 693,000,000 | ixbrl:us-gaap:NetIncomeLoss\|d-2025-02-01-2026-01-31\|USD\|1 | 693 | `3b401c482239...` | match |
| 36 | Workday | `revenue` | 2023-02-01 to 2024-01-31 | 7,259,000,000 | p60 | Total revenues 9,552 8,446 7,259 | `457cb4e2ba5d...` | match |
| 37 | Workday | `revenue` | 2023-02-01 to 2024-01-31 | 7,259,000,000 | ixbrl:us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax\|d-2023-02-01-2024-01-31\|USD\|1 | 7,259 | `3b401c482239...` | match |
| 38 | Workday | `revenue` | 2024-02-01 to 2025-01-31 | 8,446,000,000 | p60 | Total revenues 9,552 8,446 7,259 | `457cb4e2ba5d...` | match |
| 39 | Workday | `revenue` | 2024-02-01 to 2025-01-31 | 8,446,000,000 | ixbrl:us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax\|d-2024-02-01-2025-01-31\|USD\|1 | 8,446 | `3b401c482239...` | match |
| 40 | Workday | `revenue` | 2025-02-01 to 2026-01-31 | 9,552,000,000 | p60 | Total revenues 9,552 8,446 7,259 | `457cb4e2ba5d...` | match |
| 41 | Workday | `revenue` | 2025-02-01 to 2026-01-31 | 9,552,000,000 | ixbrl:us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax\|d-2025-02-01-2026-01-31\|USD\|1 | 9,552 | `3b401c482239...` | match |
| 42 | Sage | `capex` | 2023-10-01 to 2024-09-30 | 19,000,000 | p181 | Purchases of property, plant and equipment 7 (41) (19) | `21ffd95fa8b4...` | match |
| 43 | Sage | `capex` | 2024-10-01 to 2025-09-30 | 41,000,000 | p181 | Purchases of property, plant and equipment 7 (41) (19) | `21ffd95fa8b4...` | match |
| 44 | Sage | `ebit` | 2023-10-01 to 2024-09-30 | 452,000,000 | p176 | Operating profit 2.2, 3.2 530 452 | `21ffd95fa8b4...` | match |
| 45 | Sage | `ebit` | 2024-10-01 to 2025-09-30 | 530,000,000 | p176 | Operating profit 2.2, 3.2 530 452 | `21ffd95fa8b4...` | match |
| 46 | Sage | `gross_profit` | 2023-10-01 to 2024-09-30 | 2,164,000,000 | p176 | Gross profit 2,330 2,164 | `21ffd95fa8b4...` | match |
| 47 | Sage | `gross_profit` | 2024-10-01 to 2025-09-30 | 2,330,000,000 | p176 | Gross profit 2,330 2,164 | `21ffd95fa8b4...` | match |
| 48 | Sage | `net_debt` | 2025-09-30 | 1,189,000,000 | p55 | Group net debt was £1,189m at 30 September 2025 (30 September 2024: £738m), comprising cash and cash equivalents of £390m (30 September 2024: £508m) and total debt of £1,579m (30 September 2024: £1,246m). | `21ffd95fa8b4...` | match |
| 49 | Sage | `net_income` | 2023-10-01 to 2024-09-30 | 323,000,000 | p176 | Profit for the year 369 323 | `21ffd95fa8b4...` | match |
| 50 | Sage | `net_income` | 2024-10-01 to 2025-09-30 | 369,000,000 | p176 | Profit for the year 369 323 | `21ffd95fa8b4...` | match |

## Limits

- The CSV's values are transcribed from the filing by the builder of this report; the founder's hand-check is the independent review P1-21 still needs.
- The diff checks agreement between the stored row and the CSV, not that the transcription itself is right.
- Page quotes are compared exactly against the normalised page text; XBRL quotes are the tag's displayed text and are not compared.
