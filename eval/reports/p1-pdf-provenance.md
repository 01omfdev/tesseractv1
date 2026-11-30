# P1-20 first slice — page evidence from the Intuit FY2026 10-K PDF

Run: 2026-11-22T16:37:54.813522+00:00. Brief: P1-20 first slice (PDF page evidence).

## Rendition

- URL: https://investors.intuit.com/sec-filings/all-sec-filings/content/0000896878-26-000037/0000896878-26-000037.pdf
- sha256: `4472967627eca8e461bfdf03a9fed66c394035af2361beb5d07ff4a6c0ef8160` (2,678,826 bytes)
- Retrieved: 2026-11-21T16:50:34Z, licence: public company filing, Intuit IR rendition
- Pages: 105 (105 with text, 422,159 characters)
- The filed HTM in `eval/source_ledger/d2/manifest.json` remains the source of record; this PDF is page-addressable evidence from the same accession.

## Pins

- Manifest doc_id: `1a5eaa25-1b6c-5040-9262-08f193d93eb6`
- Index: `eval/source_ledger/d2/indices/4472967627eca8e461bfdf03a9fed66c394035af2361beb5d07ff4a6c0ef8160.json`
- Registry: v1 (provisional), published by the founder

## Facts

| Metric | Period | Value | Page | Method | Status |
|---|---|---|---|---|---|
| `capex` | 2024-08-01 to 2025-07-31 | 84000000 (84 USD m) | p60 | table | approved |
| `capex` | 2023-08-01 to 2024-07-31 | 191000000 (191 USD m) | p60 | table | approved |
| `headcount` | 2026-07-31 | 18600 | p12 | text | approved |

Cash-flow outflows are bracketed so the statement's column adds up. Capex is recorded as spend, the positive magnitude (the same convention as the XBRL FY2026 capex fact); the reconciliation below keeps the statement's signed cells.

## Evidence

| Metric | Quote | Offsets | bbox |
|---|---|---|---|
| `capex` | Purchases of property and equipment (175) (84) (191) | 1464..1516 | (58.9, 520.5, 560.9, 529.5) |
| `capex` | Purchases of property and equipment (175) (84) (191) | 1464..1516 | (58.9, 520.5, 560.9, 529.5) |
| `headcount` | As of July 31, 2026, we had approximately 18,600 employees in seven countries. | 5461..5539 | (49.5, 704.5, 552.8, 724.4) |

## Table reconciliation

- `capex` 2025-07-31: 10 investing rows sum to -2318000000, stated total -2318000000, difference 0 (tolerance 0).
- `capex` 2024-07-31: 10 investing rows sum to -227000000, stated total -227000000, difference 0 (tolerance 0).

## Negative tests

`tests/source_ledger/test_pdf_page_evidence.py`: quote absent from the page; a quote repeated on the page; offsets moved off the quote; bbox that misses the quote's first and last token; page outside the document; wrong document hash; a fact citing a page of a different document; TABLE fact without reconciliation; TABLE fact whose column does not reconcile; a dash row misread as a value; narrative pattern matching no figure or two figures; and an unverified fact that is not exportable.

## Fourth fact — blocked on the registry, not on the filing

The founder's call is four facts. The filing offers no fourth that can be stated on a registered metric without misstating it:

| Candidate | Where | Why it cannot be stated cleanly |
|---|---|---|
| `working_capital` 5,148 / 3,737 | p47 liquidity table | The stated line is total current assets less total current liabilities (15,311 - 10,163 = 5,148; 14,107 - 10,370 = 3,737), which includes cash (4,705) and short-term debt (1,249). The registry metric excludes both; on that definition the values would be 443 and 853, which the filing does not state. Recording 5,148 would misstate the metric. |
| `headcount_average` 12,300 | p12 | "on average approximately 12,300 seasonal employees from January to April" — a seasonal subset, not total average headcount. |
| `gross_profit` | p56 income statement | No consolidated gross-profit line; net revenue is followed by cost of revenue and then operating expenses. Deriving it would not be "as reported". |
| `net_debt` | p58 balance sheet | Not stated; only components (short-term debt 1,249, long-term debt 6,420, cash 4,705). A TABLE fact needs a stated total to reconcile to; there is none. |
| `ebitda` | p49 / p79 covenant | Named in a debt covenant, with no value disclosed. |
| `market_size`, `order_backlog`, `churn` | — | No figures; backlog is stated to be "minimal". |
| `revenue`, `ebit`, `net_income` | p56, p39 | Only FY2024-FY2026, all in the ten one-page facts; the MD&A table on p39 repeats the same three values, which is a duplicate observation, not a fourth fact. |

Unblocking is a founder decision, not a parser change: publish registry v2 with the filer's working-capital definition, or add a derived-metric contract that lets a computed value reconcile to the balance sheet. Until then this slice is three facts and P1-20 stays at 3 of 50.
