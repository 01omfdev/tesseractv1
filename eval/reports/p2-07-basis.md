# P2-07 — reported vs adjusted: separation, not relabelling

**Run 2026-11-25.** The ledger already constrains `basis` to
`reported`, `adjusted` or `estimate` and audits a basis change. This slice
enforces the same rule where a page is selected: one page, one basis. A row on
another basis, or a metric/period the ledger holds twice on different bases, is
refused by name; nothing is dropped, relabelled or defaulted at the edge.

## Schema, as it already stands

`migrations/source_ledger/0001_fact_contract.sql:24`:

```sql
basis                    text NOT NULL CHECK (basis IN ('reported', 'adjusted', 'estimate')),
```

`migrations/source_ledger/0001_fact_contract.sql:135`, inside the trigger
created at `:152`, raises `published fact evidence is immutable; insert a
superseding fact` when an update changes `basis`. No migration was edited.

## Enforcement points

| Where | file:line | Rule |
| --- | --- | --- |
| Page model | `src/cddw/market_pack/one_page.py:119` | `PageBuild.basis` records the basis the page was built from |
| Page builder | `src/cddw/market_pack/one_page.py:377` | explicit `basis` parameter, default `REPORTED` |
| Page check | `src/cddw/market_pack/one_page.py:155` | `basis_problem`: `mixed_basis` before `unexpected_basis` |
| Page return | `src/cddw/market_pack/one_page.py:469` | the page carries the basis it was built from |
| iXBRL builder | `src/cddw/market_pack/one_page.py:359` | `build_page` records `REPORTED` |
| Pack sections | `src/cddw/market_pack/pack.py:173` | `section_basis_problem`: every citation must equal the page's basis |
| Pack assembly | `src/cddw/market_pack/pack.py:190` | every section checked before the pack exists |
| Partial model | `src/cddw/market_pack/partial.py:83` | `PartialBuild.basis` |
| Partial builder | `src/cddw/market_pack/partial.py:140` | explicit `basis`, checked at `:160` |
| Partial assembly | `src/cddw/market_pack/partial.py:275` | every partial section checked before the pack exists |
| Charts | `src/cddw/report_composer/charts.py:124` | `_check_basis`: one basis for every plotted series |
| Chart receipt | `src/cddw/report_composer/charts.py:55` | `ChartReceipt.series` names each series' basis |
| Chart attach | `src/cddw/report_composer/charts.py:205` | validation first; `attach_charts` at `:261` keeps its old tuple return |

The producing edges pass the basis explicitly rather than relying on the
default: `src/cddw/market_pack/run.py:257` and `:353`,
`scripts/intuit_one_page.py:343`, `scripts/workday_profile.py:203`,
`scripts/p4_roundtrip.py:158` and `:181`.

## Refusal codes

| Code | Meaning |
| --- | --- |
| `unexpected_basis` | a row on another basis reached a page built from `basis` |
| `mixed_basis` | the ledger holds one metric/period on more than one basis, matching or not |
| `mixed_basis_section` | a pack section cites more than one basis, or a basis other than the page's |
| `mixed_basis_chart` | the plotted series do not all sit on the page's basis |

A mixed metric/period is refused **before** the unexpected-basis check, so a
page asking for the matching basis is still refused: choosing the matching row
would be a silent choice of side.

## Other grouping sites, audited

- `PgFactStore.for_engagement` (`src/cddw/source_ledger/pgstore.py:230`) stays
  basis-agnostic: it returns rows. Separation happens where a page is selected
  (`one_page.py:396`, `partial.py:160`), so one query cannot be "fixed" while
  another drifts.
- `statement_fact_ids` (`src/cddw/market_pack/pack.py:91`) already keys its
  index by `(metric_id, period_end, instant, basis)`; references carry `basis`.
- The metric groupings in `one_page.py:415` and `partial.py:186` are now only
  reachable after the basis check.
- `growth_table` refuses a series whose facts differ in basis
  (`src/cddw/market_pack/breakdown.py:238`; `basis` is in `_SERIES_FIELDS` at
  `:32`).
- Review-cockpit resolution matches `fact.basis is ref.basis`
  (`src/cddw/review_cockpit/builder.py:64` and `:91`).
- The workbook writes the basis on each ledger row
  (`src/cddw/report_composer/sheet_page.py:296` and `:363`) and the export gate
  compares it (`src/cddw/report_composer/export_gate.py:543`).
- Sizing is already basis-explicit: a market size must be `ESTIMATE`
  (`src/cddw/market_pack/sizing.py:135`).

## Tests

`tests/market_pack/test_basis_separation.py` — 16 functions, constructed
facts/pages only, no database and no Downloads folder:

1. a reported ledger builds the page as before;
2. an adjusted row on a reported build is refused (`unexpected_basis`), no workbook;
3. a metric on two bases is refused (`mixed_basis`) even when the page asks for one, no workbook;
4. a metric on two bases is refused even when the page asks for that basis;
5. an adjusted build carries `ADJUSTED` through the pack;
6. a section mixing bases is refused (`mixed_basis_section`), no workbook;
7. a page whose facts sit on another basis than its record is refused;
8. the partial path refuses an unexpected basis, no output;
9. the partial path refuses a metric held on two bases;
10. an adjusted partial build carries `ADJUSTED`;
11. a partial section mixing bases is refused;
12. a chart spanning two bases is refused (`mixed_basis_chart`) and adds no chart part;
13. the chart receipt names each series' basis;
14. the receipt names an adjusted page as adjusted;
15. the receipt path writes chart parts identical to `attach_charts`;
16. a refused chart leaves no workbook.

Counts: `tests/market_pack/` 181 passed; full suite 1969 passed (was 1953).

## Live re-run

`uv run python scripts/p4_market_pack.py`:

| Company | Facts | Sections | Gate defects | Verify discrepancies |
| --- | ---: | ---: | ---: | ---: |
| Intuit Inc. | 10 | 3 | 0 | 0 |
| Workday, Inc. | 9 | 2 | 0 | 0 |
| The Sage Group plc | 9 | 5 | 0 | 0 |

`uv run python scripts/intuit_one_page.py --ledger postgres`: ledger 23 rows,
10 from the filing; gate passed, 0 defects; the package workbook is identical
except `docProps/core.xml` and the annex is identical.

## Byte identity

Hashes recorded before the change:

| Workbook | sha256 before |
| --- | --- |
| `eval/reports/intuit-one-page.xlsx` | `8a9da883d204354bf5d856973681f69dc91bed768f29f4076b0c6cbce277d15e` |
| `eval/reports/market-pack-intuit.xlsx` | `eaa5a3f8e2c344deea7338a2e790f8c6710b4323ab455bd7d081998c560b75ea` |
| `eval/reports/market-pack-workday.xlsx` | `874dbfa2fa7eeed70ca60fa36ab60a7a8398591015e36f2fa2dc70d4821c73ac` |
| `eval/reports/market-pack-sage.xlsx` | `fb46423620beecc1ae8e7d78e19bb747653f43514632fce0302839b08fed4aec` |

After re-running both scripts, each regenerated workbook matches its pre-change
baseline on every zip entry except `docProps/core.xml`. The comparison includes
the chart parts, so the chart series, titles, units, number formats and cell
references are unchanged byte for byte. Both `market-pack-intuit.xlsx` and
`market-pack-workday.xlsx` carry charts; the Sage workbook is the partial path.

## Gates

- `uv run ruff check .` — passed.
- `uv run ruff format --check .` — 282 files already formatted.
- `uv run mypy` — no issues in 90 source files.
- `uv run pytest tests/market_pack/` — 181 passed.
- `uv run pytest` — 1969 passed.

## Limits

- No application opened the workbooks; chart appearance is unrendered (P4-14
  remains open). Byte identity proves the chart XML did not change, not that
  Excel draws it well.
- The adjusted-basis cases are constructed facts. No engagement currently holds
  adjusted rows, so the refusal paths are proven by tests, not by live data.
- Only the four named workbooks were compared; no other committed artefacts are
  covered by the identity check.
