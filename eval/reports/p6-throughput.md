# P6-07 — throughput: pages and tagged facts per hour

**Run 2026-11-27T14:44:10.764771+00:00.** Command: `uv run python scripts/p6_throughput.py`.
Machine: Windows-10-10.0.19045-SP0 (Python 3.13.15, 4 CPUs). D2 corpus: every PDF rendition indexed from scratch, every iXBRL filing parsed; one cold pass; no cached index; no database.

| Document | Rung | Bytes | Pages | Facts | Seconds |
| --- | --- | ---: | ---: | ---: | ---: |
| `02231246-company.html` | ixbrl_parse | 36548 | 0 | 0 | not run |
| `CIK0000896878-0000896878-26-000037-intu-20260731.htm` | ixbrl_parse | 2812664 | 0 | 1390 | 0.22 |
| `CIK0001327811-0001327811-26-000014-wday-20260131.htm` | ixbrl_parse | 2198427 | 0 | 1175 | 0.17 |
| `INTU-10K-FY2026-0000896878-26-000037.pdf` | page_index | 2678826 | 105 | 0 | 32.71 |
| `SAGE-AR-FY2025.pdf` | page_index | 10922086 | 268 | 0 | 84.66 |
| `WDAY-10K-FY2026.pdf` | page_index | 1787928 | 150 | 0 | 77.24 |

## Rates

- Page indexing: 523 pages in 194.6156 s → **9,674 pages/hour**.
- iXBRL parsing: 2565 tagged facts in 0.3912 s → **23,603,462 facts/hour**.

## Refused documents

- `02231246-company.html` (ixbrl_parse): ixbrl_format_error — excluded from the totals, not timed.

## What these numbers mean

- A page is a physical PDF page; a fact is every tagged fact the iXBRL parser produced, not only the thirteen registry metrics. The quote-driven page-fact slice is excluded because it is authored per quote, not a general parser.
- One cold pass, no cached index, single-threaded, on the D2 corpus only. A second pass would be faster because the operating system caches the files; this run does not claim a warm-cache figure.
- Tokens/page and model latency are **not measured**: no local-vLLM weights exist on this machine, so the VLM route never ran. M10 stays partly unmeasured for that reason.
- The run proves the rate at which the stated functions processed these files. It does not prove accuracy, cost, or behaviour on another corpus.

No index, fact, action or journal row was written and the database was not opened.
