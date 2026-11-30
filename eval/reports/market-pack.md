# P4-19 — the three Market Pack workbooks, built from the live ledger

**Run 2026-11-27T06:47:19.657298+00:00.** Three engagements were read from the fact table; 50 rows in total. Every figure in every workbook is read from those rows. The run wrote no fact, action or journal row. The connection URL is not recorded.

**Input fingerprint** (sha256 over the sorted `fact_id|value` lines): `41b4473fe42e7a64488639fc863415fe6c52407904f5c057331b2eadd10c74ea`

## Workbooks

| Company | Workbook | Kind | Ledger rows | Facts cited | Sections | Statements | Result |
| --- | --- | --- | ---: | ---: | ---: | ---: | --- |
| Intuit Inc. | `eval\reports\market-pack-intuit.xlsx` | full | 23 | 10 | 3 | 3 | passed |
| Workday, Inc. | `eval\reports\market-pack-workday.xlsx` | full | 18 | 9 | 2 | 2 | passed |
| The Sage Group plc | `eval\reports\market-pack-sage.xlsx` | partial | 9 | 9 | 5 | 5 | passed |

## Intuit Inc.

- Kind: full.
- Sections built: Revenue trend, Profitability, Capital expenditure.
- Facts cited: 10 of 23 ledger rows for the engagement.
- Statements: 3.
- Charts: Revenue, FY2024-FY2026; EBIT & Net income / Revenue, FY2024-FY2026.
- Gate: 0 defect(s).
- Read-back verifier: 0 discrepancy(ies).

## Workday, Inc.

- Kind: full.
- Sections built: Revenue trend, Profitability.
- Facts cited: 9 of 18 ledger rows for the engagement.
- Statements: 2.
- Charts: Revenue, FY2024-FY2026; EBIT & Net income / Revenue, FY2024-FY2026.
- Gate: 0 defect(s).
- Read-back verifier: 0 discrepancy(ies).

## The Sage Group plc

- Kind: partial.
- Sections built: Gross profit, Operating profit, Profit for the year, Capital expenditure, Net debt.
- Facts cited: 9 of 9 ledger rows for the engagement.
- Statements: 5.
- no revenue section: the ledger stores no revenue fact for this engagement.
- No growth, margin or CAGR is shown: none of those ratios has both operands stored for this engagement.
- Gate: 0 defect(s).
- Read-back verifier: 0 discrepancy(ies).

## Gate codes

The export gate applied all 27 codes: workbook_unreadable, workbook_shape, source_sheet_visible, statement_unsourced, statement_unresolved, statement_row_mismatch, footnote_mismatch, source_header_missing, source_row_unreadable, source_row_mismatch, unexpected_source_row, duplicate_source_row, missing_source_row, comment_missing, comment_malformed, comment_fact_mismatch, cell_value_mismatch, unexpected_citation, fact_missing, fact_not_approved, ledger_duplicate, document_missing, document_duplicate, document_hash_mismatch, locator_missing, locator_unsupported, locator_unresolved.

For the two full packs each input cell's fact id is checked against the ledger, the comment's id against the cell, the cell against the fact in millions, every _Source_Ledger row against the fact and its manifest, the document hash against the file, and every `ixbrl:` locator against the parsed filing. For the Sage partial pack the same checks apply, and a page fact is verified by its quote and bbox on the saved page index instead of an XBRL locator.

## Boundaries

- The workbooks carry filed figures only; the derived rows on the full packs are live formulas, so Excel has not recalculated them for this run.
- The Sage pack is partial by construction: it states on its face that no revenue fact is stored, and it owns no revenue row.
- A green gate proves the citations match the stored facts and the hashed documents. It does not prove a filing is correct.
