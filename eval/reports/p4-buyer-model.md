# P4-02 copy write — buyer-model-demo.xlsx

Run: 2026-11-24T13:35:20+00:00.

Template: `Synthetic_Operating_Model.xlsx`, sha256 `41dfc61fa7e8ba413e2285c890edc7f7d988741d41815d03c9d2e38ef22e3fe5` (unchanged after the run).

Output: `buyer-model-demo.xlsx` (temporary directory, deleted after the run), sha256 `51215c6ef6206a848d41dcdf892503c888ae980bb768213d4a5f3b74ca69791c`.

## Counts

| Cells written | Cells read back | Fidelity differences | Template hash moved |
|---:|---:|---:|---|
| 2 | 2 | 0 | no |

## Targets

| Target | Value | Format |
|---|---|---|
| Read Me!A3 | label sentinel | General |
| Read Me!B3 | `0.1` (Decimal) | General |

Both targets were empty cells inside the populated used range of `Read Me`; no template cell value is reproduced here. After the write the copy still carried its 2 charts and 8 defined names, and it differed from the template in no property that `compare_workbooks` checks outside the two written cells.

## Limit

The run proves the copy-write mechanism on a temporary copy with sentinel values. No engagement-to-template cell map exists yet, so no pack figure has been written into the buyer model; P0-04 and D3 stay open.
