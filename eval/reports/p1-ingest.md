# P1-19 — the three D2 filings, page-addressable

Run 2026-11-24T05:10:47.083202+00:00. Documents: 3. Pages indexed: 523 (requirement: at least 200).

| Document | Form | Filed | Pages | Pages with word boxes | Page numbers without word boxes | Bytes | sha256 |
|---|---|---|---:|---:|---|---:|---|
| Intuit Inc. (CIK 896878) | 10-K | 2026-09-09 | 105 | 105 | - | 2,678,826 | `4472967627eca8e4…` |
| Workday, Inc. (CIK 1327811) | 10-K | 2026-03-06 | 150 | 149 | 2 | 1,787,928 | `457cb4e2ba5d0106…` |
| The Sage Group plc (company number 02231246) | Annual Report and Accounts FY25 | 2026-02-17 | 268 | 268 | - | 10,922,086 | `21ffd95fa8b4419d…` |

## Sources

| Document | URL | Retrieved | Retrieved by | Filed | Bytes | sha256 |
|---|---|---|---|---|---:|---|
| INTU-10K-FY2026-0000896878-26-000037.pdf | <https://investors.intuit.com/sec-filings/all-sec-filings/content/0000896878-26-000037/0000896878-26-000037.pdf> | 2026-11-21T16:50:34Z | founder | 2026-09-09 | 2,678,826 | `4472967627eca8e461bfdf03a9fed66c394035af2361beb5d07ff4a6c0ef8160` |
| WDAY-10K-FY2026.pdf | <https://d18rn0p25nwr6d.cloudfront.net/CIK-0001327811/57152fd6-bbe2-4e5e-90c7-9ac274b55fff.pdf> | 2026-11-23T17:57:33Z | agent | 2026-03-06 | 1,787,928 | `457cb4e2ba5d010618a04a02e737adf3ca3c8054713d7238aa42b439e32d2dec` |
| SAGE-AR-FY2025.pdf | <https://www.sage.com/investors/-/media/files/investors/documents/pdf/annual%20report/sage-annual-report-2025.pdf> | 2026-11-23T17:59:18Z | agent | 2026-02-17 | 10,922,086 | `21ffd95fa8b4419df6be46eeb9454488f81a5493c972374529caa31a7b87621b` |

Workday's filed date is the EDGAR 10-K date of the HTM of record; its PDF rendition carries the same accession. Sage's is the Companies House date of the accounts for the same year, an image-only 268-page scan; the issuer's PDF of that report supplies the text layer.

## Manifests and indices

| Document | Manifest | doc_id | Index | Words |
|---|---|---|---|---:|
| INTU-10K-FY2026-0000896878-26-000037.pdf | `eval/source_ledger/d2/manifests/INTU-10K-FY2026-0000896878-26-000037.manifest.json` | `1a5eaa25-1b6c-5040-9262-08f193d93eb6` | `eval/source_ledger/d2/indices/4472967627eca8e461bfdf03a9fed66c394035af2361beb5d07ff4a6c0ef8160.json` | 64,505 |
| WDAY-10K-FY2026.pdf | `eval/source_ledger/d2/manifests/WDAY-10K-FY2026.manifest.json` | `ec33c97a-a29b-5fc4-ab52-fc451e8a9f00` | `eval/source_ledger/d2/indices/457cb4e2ba5d010618a04a02e737adf3ca3c8054713d7238aa42b439e32d2dec.json` | 73,186 |
| SAGE-AR-FY2025.pdf | `eval/source_ledger/d2/manifests/SAGE-AR-FY2025.manifest.json` | `a544e55c-c957-53c4-ad9a-8704f2e94ed1` | `eval/source_ledger/d2/indices/21ffd95fa8b4419df6be46eeb9454488f81a5493c972374529caa31a7b87621b.json` | 149,791 |

Every page carries its 1-based page number, width, height and word-box list in the index; a page whose scan has no text layer carries an empty list and is named in the table above rather than silently counted as indexed text.

## Queue

| Queue | In | Done | Unparsed |
|---|---:|---:|---|
| Page-addressable documents | 3 | 3 | 0 (none) |
| iXBRL files under `edgar/` | 2 | 2 | 0 (none) |

The iXBRL queue covers the two EDGAR HTMs in `edgar/`; both parse and yield 2,565 facts. Sage's filing of record in D2 is a PDF, so it enters the page queue only.

## Cited pages rendered

| Document | Page | Why | PNG bytes | Page size |
|---|---:|---|---:|---|
| INTU-10K-FY2026-0000896878-26-000037.pdf | 12 | ledger fact citation (p1-pdf-provenance / p1-pdf-statement-provenance) | 83,962 | 612.0 x 792.0 |
| INTU-10K-FY2026-0000896878-26-000037.pdf | 39 | ledger fact citation (p1-pdf-provenance / p1-pdf-statement-provenance) | 81,560 | 612.0 x 792.0 |
| INTU-10K-FY2026-0000896878-26-000037.pdf | 56 | ledger fact citation (p1-pdf-provenance / p1-pdf-statement-provenance) | 33,108 | 612.0 x 792.0 |
| INTU-10K-FY2026-0000896878-26-000037.pdf | 60 | ledger fact citation (p1-pdf-provenance / p1-pdf-statement-provenance) | 54,041 | 612.0 x 792.0 |
| WDAY-10K-FY2026.pdf | 60 | anchor 'CONSOLIDATED STATEMENTS OF OPERATIONS' | 33,426 | 612.0 x 792.0 |
| SAGE-AR-FY2025.pdf | 176 | consolidated income statement; repeated verbatim on p177 | 24,143 | 595.3 x 841.9 |

## Refusals proven offline

- A changed file is refused by name: `build_index` raises `IndexIntegrityError` with `<file>: sha256 does not match the manifest; the file changed` once the bytes no longer hash to the manifest digest (`tests/source_ledger/test_p1_ingest.py`).
- A page outside the box index is refused by name: the index accessor raises `page <n> is outside 1..<pages>`, and this script raises the same refusal before rendering a citation.

## Limits

- Docling and OCR stay deferred (BENCHMARK §17): the Companies House scan of Sage's accounts is kept as a manifest with 0% text and is not page-indexed; the issuer's 268-page report for the same year is used instead.
- Workday page 2 carries no text (two vector rectangles, no words); it keeps its page number and an empty box list. Every other page in all three documents has word boxes.
- Sage's consolidated income statement is laid out twice, on pages 176 and 177, so its citation is pinned to page 176 rather than found by an anchor; a phrase on one page is a phrase on both.
- The indices are artefacts on disk, not ledger facts. No fact, review action or journal row was written by this run.
