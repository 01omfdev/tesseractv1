# Build rules for coding agents

Read this before touching the repository. The target state is `docs/build/BENCHMARK.md`; the work list is `docs/build/CHECKLIST.md`. Cite the requirement ID (F-, V-, B-, T-) in the commit message for any change that implements one.

## Layout — one folder per tool

```
src/cddw/source_ledger/        T1  fact contract (active), documents, extraction, verification
src/cddw/market_pack/          T2  market model and pack assembly
src/cddw/competitor_teardown/  T3  matrix, profiles, chart pack
src/cddw/review_cockpit/       T4  claims, five flags, review actions
src/cddw/report_composer/      T5  PPTX/XLSX/DOCX assembly, export gate
src/cddw/analysis/             shared arithmetic for T2 and T3 — not a tool
src/cddw/governance/           licence gate — not a tool
migrations/<tool>/             schema, one subfolder per tool
tests/<tool>/                  tests mirror the tool folder
eval/<tool>/                   golden sets and reports per tool
```

Migration files are `migrations/<tool>/NNNN_name.sql`; `NNNN` is global order across all tools, the folder names the owner. Adding a table means adding a file, never editing a published one.

A file belongs to exactly one tool folder. If code is used by two tools, it goes in `analysis/` (arithmetic, metric registry) or `governance/` (build controls). Never create a `common/` or `utils/` dumping ground.

## Hard rules

1. **The LLM never computes and never writes a fact value.** Arithmetic lives in Python under `src/cddw/analysis/`. A prompt that contains "calculate" is a bug.
2. **No fact enters the system outside `src/cddw/source_ledger`.** Construct `Fact` via the contract models; do not bypass validation with raw SQL inserts.
3. **No new dependency without running `uv run python scripts/licence_gate.py`.** Read `LICENCE_POLICY.md`; do not install a package and check later.
4. **Never import** `fitz`, `pymupdf`, `marker`, `surya`, `docling.surya`, `minio`, `pycel`. If an example or a tutorial shows one, find another route.
5. **Do not weaken a test or a gate to make a build pass.** Fix the cause or record the decision in `BENCHMARK.md` §17.
6. **Do not edit an applied migration.** Add a new numbered file.
7. **No client data in fixtures or tests.** The golden set is public-source only.
8. **Do not invent numbers.** Thresholds marked *(calibrate)* are measured, not guessed; write "TBD" instead of a plausible-looking value.
9. **Every invariant needs a negative test.** A test that only proves the happy path does not count as evidence.

## Conventions

- Python 3.13 (pinned in `.python-version`). Type hints everywhere; `mypy --strict` must pass.
- `ruff check .` must pass. Line length 100.
- Pydantic v2 models are frozen where they represent recorded facts; change is a new record, not a mutation.
- Money and rates are `Decimal`, never `float`.
- Dates: periods are `period_start`/`period_end`; point-in-time values are `instant`. Never both.
- IDs are UUIDs. Timestamps are timezone-aware.

## Evidence standard

An item on the checklist flips to `[x]` only when a named artefact exists: a green test, a report in `eval/reports/`, or a signed document. "It works on my machine" is not evidence.
