# P1-04 — quote grounding on a real page (partial)

**Run 2026-11-27T06:17:50.948741+00:00.** Intuit FY2026 10-K rendition `INTU-10K-FY2026-0000896878-26-000037.pdf`, physical page 12. Document sha256 `4472967627eca8e461bfdf03a9fed66c394035af2361beb5d07ff4a6c0ef8160`.

**The model call is a stand-in.** No local-vLLM weights exist on this machine and no socket was opened. This run proves the wiring, the exact offsets and bbox, and the refusals; it does **not** measure extraction quality and P1-04 stays `[~]`.

## Grounded span

- Quote: As of July 31, 2026, we had approximately 18,600 employees in seven countries.
- Character offsets: 5461..5539 (occurrence 0)
- Bbox: x0 75.16, y0 704.55, x1 306.0, y1 724.35
- Line bands: 2
- Model proposals: metric `headcount`, entity `Intuit Inc.`, period `2026-07-31`

The value is not in the span: the model proposed no number. The verifier check below uses the existing narrative parser to read 18,600 from the quote, exactly as P1-20 does.

## Checks

| Check | Result |
| --- | --- |
| quote_at_offsets | True |
| bbox_contains_first_and_last_token | True |
| verifier_passed | True |
| idempotent | True |
| saved_index_agrees | True |

## Refused cases

| Expected | Returned | Probe | Detail |
| --- | --- | --- | --- |
| quote_not_found | quote_not_found | a sentence absent from the page | the quote is not on page 12 |
| model_proposed_value | model_proposed_value | the model also returned a value | the model proposed a value; values come from the parser, not the model |
| quote_ambiguous | quote_ambiguous | the quote occurs more than once | the quote occurs 3 times on page 12; an occurrence index is required |

## What this does not prove

- Extraction quality: the quote was supplied by a stand-in, not found by a model.
- A real local-vLLM round trip: no weights or server are configured on this machine.
- Catalogue coverage: one quote on one page is not the 200-page reference set.
- Anything was written: the run wrote no fact, action or journal row and did not open the database.
