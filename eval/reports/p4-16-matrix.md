# P4-16 — the competitor matrix, built from the live ledger

**Run 2026-11-27T15:15:44.874594+00:00.** 5 engagements were read from the fact table; 71 rows in total. Every figure in the workbook comes from those rows, and every sourced cell links to the document its fact was read from. The run wrote no fact, action or journal row. The connection URL is not recorded.

**Reference ready: 5 competitors (5 required by D3).** Sourced cells: 17 of 40; not found: 23. The workbook is at `eval/reports/competitor-matrix.xlsx`.

## Coverage by dimension

| Dimension | Sourced | Not found |
| --- | ---: | ---: |
| revenue | 4 | 1 |
| gross_profit | 3 | 2 |
| ebitda | 0 | 5 |
| net_income | 5 | 0 |
| capex | 3 | 2 |
| net_debt | 1 | 4 |
| headcount | 1 | 4 |
| order_backlog | 0 | 5 |

## Matrix

| Competitor | Revenue | Gross profit | EBITDA | Net income | Capex | Net debt | Headcount | Order backlog |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| INTUIT INC. | 21,448.0m USD | not found | not found | 4,566.0m USD | 175.0m USD | not found | 18,600 | not found |
| Workday, Inc. | 9,552.0m USD | not found | not found | 693.0m USD | not found | not found | not found | not found |
| Veeva Systems Inc. | 3,195.3m USD | 2,413.3m USD | not found | 908.9m USD | not found | not found | not found | not found |
| Tyler Technologies, Inc. | 2,332.3m USD | 1,083.7m USD | not found | 315.6m USD | 16.0m USD | not found | not found | not found |
| The Sage Group plc | not found | 2,330.0m GBP | not found | 369.0m GBP | 41.0m GBP | 1,189.0m GBP | not found | not found |

## Every sourced cell

| Competitor | Dimension | Value | Period | Fact id | Document | Where | Source URL |
| --- | --- | ---: | --- | --- | --- | --- | --- |
| INTUIT INC. | revenue | 21,448.0m USD | FY ending 2026-07-31 | `b65f6df4-e033-53d6-ab2b-16ef19c38ef6` | CIK0000896878-0000896878-26-000037-intu-20260731.htm | ixbrl:us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax|d-2025-08-01-2026-07-31|USD|1 | https://www.sec.gov/Archives/edgar/data/896878/000089687826000037/intu-20260731.htm |
| INTUIT INC. | net_income | 4,566.0m USD | FY ending 2026-07-31 | `ea0e0824-b52e-5c15-9bf6-9e20e5e36ae5` | CIK0000896878-0000896878-26-000037-intu-20260731.htm | ixbrl:us-gaap:NetIncomeLoss|d-2025-08-01-2026-07-31|USD|1 | https://www.sec.gov/Archives/edgar/data/896878/000089687826000037/intu-20260731.htm |
| INTUIT INC. | capex | 175.0m USD | FY ending 2026-07-31 | `d799632a-fe22-5f3f-961e-3d374381d567` | CIK0000896878-0000896878-26-000037-intu-20260731.htm | ixbrl:us-gaap:PaymentsToAcquirePropertyPlantAndEquipment|d-2025-08-01-2026-07-31|USD|1 | https://www.sec.gov/Archives/edgar/data/896878/000089687826000037/intu-20260731.htm |
| INTUIT INC. | headcount | 18,600 | as of 2026-07-31 | `d5c88d38-2cff-5466-82d3-d5a459761bcb` | INTU-10K-FY2026-0000896878-26-000037.pdf | p. 12 | https://investors.intuit.com/sec-filings/all-sec-filings/content/0000896878-26-000037/0000896878-26-000037.pdf |
| Workday, Inc. | revenue | 9,552.0m USD | FY ending 2026-01-31 | `274d4813-bc39-57dc-923c-6598c535c1a7` | CIK0001327811-0001327811-26-000014-wday-20260131.htm | ixbrl:us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax|d-2025-02-01-2026-01-31|USD|1 | https://www.sec.gov/Archives/edgar/data/1327811/000132781126000014/wday-20260131.htm |
| Workday, Inc. | net_income | 693.0m USD | FY ending 2026-01-31 | `774b961c-0b21-5d33-890e-49ee0fea2541` | CIK0001327811-0001327811-26-000014-wday-20260131.htm | ixbrl:us-gaap:NetIncomeLoss|d-2025-02-01-2026-01-31|USD|1 | https://www.sec.gov/Archives/edgar/data/1327811/000132781126000014/wday-20260131.htm |
| Veeva Systems Inc. | revenue | 3,195.3m USD | FY ending 2026-01-31 | `a171d419-98c0-55fe-8a5d-ff326c6c3662` | CIK0001393052-0001393052-26-000014-veev-20260131.htm | ixbrl:us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax|d-2025-02-01-2026-01-31|USD|1 | https://www.sec.gov/Archives/edgar/data/1393052/000139305226000014/veev-20260131.htm |
| Veeva Systems Inc. | gross_profit | 2,413.3m USD | FY ending 2026-01-31 | `bd2f2fa0-8090-5f3a-814d-2decf66f1058` | CIK0001393052-0001393052-26-000014-veev-20260131.htm | ixbrl:us-gaap:GrossProfit|d-2025-02-01-2026-01-31|USD|1 | https://www.sec.gov/Archives/edgar/data/1393052/000139305226000014/veev-20260131.htm |
| Veeva Systems Inc. | net_income | 908.9m USD | FY ending 2026-01-31 | `8a67a88f-2d51-5e3d-8c33-aa7d8206a3d7` | CIK0001393052-0001393052-26-000014-veev-20260131.htm | ixbrl:us-gaap:NetIncomeLoss|d-2025-02-01-2026-01-31|USD|1 | https://www.sec.gov/Archives/edgar/data/1393052/000139305226000014/veev-20260131.htm |
| Tyler Technologies, Inc. | revenue | 2,332.3m USD | FY ending 2025-12-31 | `fc232251-6b41-5745-b5a5-ba00acde704a` | CIK0000860731-0000860731-26-000016-tyl-20251231.htm | ixbrl:us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax|d-2025-01-01-2025-12-31|USD|1 | https://www.sec.gov/Archives/edgar/data/860731/000086073126000016/tyl-20251231.htm |
| Tyler Technologies, Inc. | gross_profit | 1,083.7m USD | FY ending 2025-12-31 | `c6474868-0100-5ea7-9f57-f0f800d4796a` | CIK0000860731-0000860731-26-000016-tyl-20251231.htm | ixbrl:us-gaap:GrossProfit|d-2025-01-01-2025-12-31|USD|1 | https://www.sec.gov/Archives/edgar/data/860731/000086073126000016/tyl-20251231.htm |
| Tyler Technologies, Inc. | net_income | 315.6m USD | FY ending 2025-12-31 | `593100d3-300c-56e9-8c85-a3c11044a7e3` | CIK0000860731-0000860731-26-000016-tyl-20251231.htm | ixbrl:us-gaap:NetIncomeLoss|d-2025-01-01-2025-12-31|USD|1 | https://www.sec.gov/Archives/edgar/data/860731/000086073126000016/tyl-20251231.htm |
| Tyler Technologies, Inc. | capex | 16.0m USD | FY ending 2025-12-31 | `e3beb177-64f4-5cc4-b960-44645e685474` | CIK0000860731-0000860731-26-000016-tyl-20251231.htm | ixbrl:us-gaap:PaymentsToAcquirePropertyPlantAndEquipment|d-2025-01-01-2025-12-31|USD|1 | https://www.sec.gov/Archives/edgar/data/860731/000086073126000016/tyl-20251231.htm |
| The Sage Group plc | gross_profit | 2,330.0m GBP | FY ending 2025-09-30 | `2c91ac8e-5cf7-5a05-b6fd-a65528c4b0d4` | SAGE-AR-FY2025.pdf | p. 176 | https://www.sage.com/investors/-/media/files/investors/documents/pdf/annual%20report/sage-annual-report-2025.pdf |
| The Sage Group plc | net_income | 369.0m GBP | FY ending 2025-09-30 | `04455728-4bc1-552d-8e09-93fab30d1dab` | SAGE-AR-FY2025.pdf | p. 176 | https://www.sage.com/investors/-/media/files/investors/documents/pdf/annual%20report/sage-annual-report-2025.pdf |
| The Sage Group plc | capex | 41.0m GBP | FY ending 2025-09-30 | `c23b9f90-e898-5c4e-a1e8-efef63014ac6` | SAGE-AR-FY2025.pdf | p. 181 | https://www.sage.com/investors/-/media/files/investors/documents/pdf/annual%20report/sage-annual-report-2025.pdf |
| The Sage Group plc | net_debt | 1,189.0m GBP | as of 2025-09-30 | `301701b2-11ec-51f5-acbc-079c59527e4e` | SAGE-AR-FY2025.pdf | p. 55 | https://www.sage.com/investors/-/media/files/investors/documents/pdf/annual%20report/sage-annual-report-2025.pdf |

## Every not-found cell

| Competitor | Dimension | Reason |
| --- | --- | --- |
| INTUIT INC. | gross_profit | no gross_profit fact stored |
| INTUIT INC. | ebitda | no ebitda fact stored |
| INTUIT INC. | net_debt | no net_debt fact stored |
| INTUIT INC. | order_backlog | no order_backlog fact stored |
| Workday, Inc. | gross_profit | no gross_profit fact stored |
| Workday, Inc. | ebitda | no ebitda fact stored |
| Workday, Inc. | capex | no capex fact stored |
| Workday, Inc. | net_debt | no net_debt fact stored |
| Workday, Inc. | headcount | no headcount fact stored |
| Workday, Inc. | order_backlog | no order_backlog fact stored |
| Veeva Systems Inc. | ebitda | no ebitda fact stored |
| Veeva Systems Inc. | capex | no capex fact stored |
| Veeva Systems Inc. | net_debt | no net_debt fact stored |
| Veeva Systems Inc. | headcount | no headcount fact stored |
| Veeva Systems Inc. | order_backlog | no order_backlog fact stored |
| Tyler Technologies, Inc. | ebitda | no ebitda fact stored |
| Tyler Technologies, Inc. | net_debt | no net_debt fact stored |
| Tyler Technologies, Inc. | headcount | no headcount fact stored |
| Tyler Technologies, Inc. | order_backlog | no order_backlog fact stored |
| The Sage Group plc | revenue | no revenue fact stored |
| The Sage Group plc | ebitda | no ebitda fact stored |
| The Sage Group plc | headcount | no headcount fact stored |
| The Sage Group plc | order_backlog | no order_backlog fact stored |

## Filter and sort

- Sorted by revenue, highest first: INTUIT INC. > Workday, Inc. > Veeva Systems Inc. > Tyler Technologies, Inc. > The Sage Group plc. An absent value sorts last by name, never as zero.
- Rows are priced in GBP, USD. The sort is taken on revenue, whose stored cells are USD only; a column that spans currencies is refused rather than compared.
- Filtered to revenue, ebitda, headcount: `eval/reports/competitor-matrix-filtered.xlsx` holds 5 rows and 3 columns; both workbooks keep the same fact ids for the cells they share.

## Checks

- Workbook read-back: 0 discrepancies (autofilter, values, hyperlinks, fact-id comments, Sources order).
- Ledger and document audit: 0 defect(s). Every sourced cell was re-checked against the stored fact (entity, approval, metric, value, period, source evidence), the manifest (filename, URL, sha256) and the file on disk.

## Boundaries

- Revenue is sourced for 4 of 5: INTUIT INC., Workday, Inc., Veeva Systems Inc., Tyler Technologies, Inc.; the other rows name why it is absent.
- Gross profit is sourced for 3 of 5: Veeva Systems Inc., Tyler Technologies, Inc., The Sage Group plc; the other rows name why it is absent.
- EBITDA is not found for any competitor: no such fact is stored, and the matrix never infers it from another line.
- Capex is sourced for 3 of 5: INTUIT INC., Tyler Technologies, Inc., The Sage Group plc; the other rows name why it is absent.
- Net debt is sourced for 1 of 5: The Sage Group plc; the other rows name why it is absent.
- Headcount is sourced for 1 of 5: INTUIT INC.; the other rows name why it is absent.
- Order backlog is not found for any competitor: no such fact is stored, and the matrix never infers it from another line.
- A green read-back proves the cells match the facts and links. It does not prove a filing is correct.
