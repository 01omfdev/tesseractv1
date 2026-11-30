# Third list, verified — 14 repos, checked 2026-11-21

> Every claim below was checked against the GitHub API (licence, stars, last push) and, where licence mattered, against the repository's own `LICENSE` / `requirements.txt` / `pyproject.toml` on 2026-11-21. Star counts and timestamps are point-in-time.

## Verdict

All fourteen repositories exist. My earlier guess that several paths were invented was wrong.

Three are worth installing: `kanedata/ixbrl-parse`, `uktrade/stream-read-xbrl`, `google/langextract`. Three are worth reading for patterns: `financial-risk-agent`, `brand-docs`, `presenton`. Two are licence traps, one has no licence at all, and two are too new or too dormant to depend on.

The list's most valuable contribution is not any single repo. It exposed a real gap in our own landscape: **UK private-company accounts arrive as iXBRL, and the landscape had no iXBRL parser.** Two MIT tools fix that.

---

## Per-repo verdict

| Repo | Claimed role | What it actually is | Licence | Activity | Verdict |
|---|---|---|---|---|---|
| `siqiwang0712-commits/financial-risk-agent` | Provenance enforcement layer | Full research application (FastAPI + Next.js + Docker + migrations), 133 commits, v0.4.2 dated 2026-10-19. Self-declared "research prototype"; risk index explicitly UNCALIBRATED. **Runtime dependency: `PyMuPDF>=1.24`.** | Apache-2.0 | Active | **Read only.** Best available model of "prediction proposes, assurance authorises, certificate records". Do not copy code: its PDF layer is the banned library. |
| `google/langextract` | Source-grounded extraction | Real. LLM extraction that returns character offsets into the source text, with an interactive visualiser. 39.3k stars. | Apache-2.0 | Active (pushed 2026-11-10) | **Adopt (pinned).** For narrative facts inside a page: offsets → bbox → quote. Not a table parser. |
| `artefactory/LEDGER` | KPI extraction pipeline with `tags.py` waterfalls and `validate_ocr_kpis.py` | Primarily a **benchmark**: 4,999 OCR'd annual reports, 31 KPIs per company-year, 118k page-retrieval judgements, 10k needle questions. It *does* contain `KPI_analysis/kpi_fetch_and_build/tags.py` and `validate_ocr_kpis.py` — my earlier note that these did not exist was wrong. 18 stars, 0 forks. | MIT | Quiet since 2026-08-24 | **Adopt as evaluation corpus**, not as a runtime dependency. The scripts are dataset-construction tooling tied to its own directory layout. |
| `dgunning/edgartools` | SEC filings | Already in our stack. | MIT | Active | No change. |
| `kanedata/ixbrl-parse` | UK iXBRL parser | Real and mature. Python library that pulls tagged facts, contexts and units out of an iXBRL file. In use since 2018. | MIT | Active (2026-10-16) | **Adopt (pinned).** This closes the UK accounts gap. |
| `uktrade/stream-read-xbrl` | Bulk Companies House XBRL | Real, government-maintained (UK DIT). Streams iXBRL and emits a flat, analysis-ready table. | MIT | Very active (pushed 2026-11-18) | **Adopt** for bulk/portfolio ingestion. Use `ixbrl-parse` for single-document depth. |
| `docling-project/docling` | Document parsing | Already our primary parser. | MIT | Active | No change. |
| `deepdoctection/deepdoctection` | Document AI orchestration | Real, Apache-2.0, but a heavier Detectron2/docTR stack that Docling already covers. | Apache-2.0 | Moderate | **Skip for v1.** Redundant. |
| `ferdinandobons/brand-docs` | Template-fidelity document generation | Real, and better than the description suggests: MIT repo with a Python engine (`python-docx`, `python-pptx`, `openpyxl`, `lxml`, `Pillow`) that extracts a "Brand Profile" from a real template and regenerates DOCX/PPTX/XLSX from it. Deterministic QA, atomic publish, formula/extension preservation as a blocking error. 304 stars, 39 forks, alpha v0.10.1. | MIT | Active | **Read only.** The strongest pattern source we have for "fill the buyer's master, not our own theme". Do not add as a dependency: PyMuPDF is an optional raster fallback, and visual QA also shells out to Poppler `pdftoppm`. |
| `CodeHalwell/power-pptx` | python-pptx continuation | Real fork of `scanny/python-pptx`, MIT, 16 stars, pushed 2026-11-15. Upstream last released 2024. | MIT | Small but active | **Conditional.** Stay on `python-pptx` 1.0.2 until a concrete blocker appears; then vendor the fork knowingly, not by default. |
| `presenton/presenton` | Deck generation | Real and popular (12k stars), Apache-2.0. Prompt-to-deck generator with its own theme system and templates. | Apache-2.0 | Very active | **Reject for our use.** Our decks must inherit the buyer's master, not a generator's theme. Useful only as a packaging/self-hosting reference. |
| `yhay81/parapdf` | Production PDF viewer | Real engineering, and honest benchmarks, but the repo is **four weeks old**, 1 star, 0 forks, API explicitly 0.x ("may change in any minor release"). | Apache-2.0 | Created 2026-10-19 | **Do not depend.** Watch. `react-pdf-highlighter` covers v1. |
| `allenai/pdf-component-library` | PDF component library (Semantic Reader) | Real, but **no licence file is detected by GitHub** — default is all rights reserved. Last push 2024-02-15. | **None detected** | Dormant | **Reject.** Cannot legally use. UI ideas only. |
| `embedpdf/embed-pdf-viewer` | PDF viewer | Real and popular (4.7k stars), but the repository is **mixed-licence**: Apache-2.0 applies only to the parts listed in `LICENSING.md`; `cloudpdf/server` is Fair Core Licence FCL-1.0-ALv2. | Apache-2.0 + FCL | Active | **Conditional.** Import named viewer packages only, never vendor the repo. Not needed while react-pdf-highlighter works. |

Also noted: the dltHub Companies House source is real, but `dlt` (Apache-2.0) is a large framework for one firm's ingestion. A thin `requests` wrapper is enough.

---

## Corrections to my own earlier assessment

Three, stated plainly:

1. **"Several repo paths look invented"** — false. All fourteen exist, twelve under exactly the claimed path.
2. **LEDGER is "not a KPI-extraction pipeline, has no `tags.py`"** — false. It has both `tags.py` (ordered XBRL tag waterfall per KPI) and `validate_ocr_kpis.py` (forward + reverse OCR validation). It is still benchmark-first, but the scripts are real.
3. **brand-docs "xlsx N/A by design"** — a misread. That phrase appears once, in the row about cover synthesis for templates with no cover anchor. The xlsx skill exists and preserves formulas and worksheet extensions.

## Licence traps in this list

1. **`financial-risk-agent` hard-depends on PyMuPDF.** The architecture is exactly what we want; the dependency is exactly what we ban. Copy the design, not the module.
2. **`brand-docs` has a PyMuPDF path.** Optional fallback for rasterising PDFs when `pdftoppm` is absent, plus Poppler and LibreOffice binaries for visual QA. Fine to read; would need that path stripped if ever adopted.
3. **`embed-pdf-viewer` is not uniformly Apache-2.0.** The server package is Fair Source, which restricts competing hosted use.

## The gap this list found

UK statutory accounts are filed as iXBRL, and the majority of Companies House accounts records are tagged rather than plain PDF. Our ingestion table had XBRL via Arelle and EDGAR via `edgartools`, but nothing for the UK FRC taxonomy as filed. That is a hole in a consulting product whose reference market is the UK.

- `ixbrl-parse` → one filing, full tagged facts, contexts, units.
- `stream-read-xbrl` → many filings, flat table, bulk portfolio screens.

Arelle still validates taxonomies; these two read the practical Companies House artefacts.

## Answer to "shall I give my coding agent a clone-and-integrate prompt?"

No. Three reasons:

1. The two most tempting repos carry the exact dependency we ban (`PyMuPDF`), so an integration agent would quietly reintroduce it.
2. Each repo has its own fact model. Vendoring forces ours to bend to theirs; the fact schema is the product.
3. Vendored code cannot be upgraded or patched without re-merging.

What the coding agent should get instead, per repo: **one page of "read these three files, copy these ideas, never import these modules"**, plus a pinned version list. That is an afternoon of work and leaves the licence surface clean.

## What changed in `open-source-landscape.md`

- iXBRL layer added to ingestion and public data (both MIT parsers).
- `langextract` added as the narrative span-grounding tool.
- `brand-docs`, `financial-risk-agent`, `presenton` recorded as pattern sources, not dependencies.
- `LEDGER` recorded as the evaluation corpus.
- EmbedPDF row corrected from "check licence" to the verified mixed-licence position.
- Runtime licence gate: fail on `pymupdf`, `fitz`, `muPDF`, `marker`, `surya`.
