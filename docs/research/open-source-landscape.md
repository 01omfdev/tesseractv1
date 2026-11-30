# Open-source landscape for the CDD workbench

> Surveyed 2026-11-21. Every licence below was checked against the project's own repo/PyPI page or the vendor's licensing page on that date. Licences change; re-run the check in CI (`pip-licenses`, `license-checker`) before shipping.
>
> Scope: components usable in a single-tenant, permissive-only product that must keep page + bbox + quote provenance and emit native PPTX/XLSX.

---

## 1. Verdict

The plumbing is solved. You can assemble a credible v1 from ~15 maintained permissive projects and write almost no parser, XBRL, PDF-render or Office-file code.

What is **not** solved, and is the actual product: the metric registry, the conflict-reconciliation logic, the reviewer's checks, the citation-verification harness, and the security posture. No repo gives you those. A stack list is an accelerant, not a shortcut.

Three licence changes matter this year, and two of them cut against the previous answer:

- **MinerU** moved from AGPL-3.0 to **Apache-2.0 + additional terms** (v3.1.0, Apr 2026). Commercial use is free below 100M MAU and $20M/month revenue; attribution is required if you offer it as an online service.
- **OpenBB** moved from AGPL-3.0 back to **Apache-2.0** (Open Data Platform 2.0.0, Sep 2026). Older releases are still AGPL — pin the version.
- **Zitadel** is now **AGPL-3.0**. Use Keycloak instead.

And the two bans from the last review hold: **PyMuPDF/MuPDF** is AGPL/commercial, **Marker + Surya** are GPL-3.0.

A third proposed list (14 repos, checked 2026-11-21) confirmed this stack and found one genuine gap in it: UK statutory accounts are filed as iXBRL, and section 3.1 had no parser for them. Both fixes are MIT. Per-repo table: [`third-list-verification.md`](./third-list-verification.md).

---

## 2. Starter stack — install these first

Fifteen components that cover the whole v1 happy path.

| Layer | Project | Licence | Why this one |
|---|---|---|---|
| PDF/DOCX/PPTX/XLSX parsing | [Docling](https://github.com/docling-project/docling) | MIT | Layout, reading order, tables, bbox provenance. The primary parser. |
| Text + word coordinates | [pdfplumber](https://github.com/jsvine/pdfplumber) | MIT | Cheap, exact word boxes for quote verification. Use alongside Docling, not instead of it. |
| PDF manipulation | [pypdf](https://github.com/py-pdf/pypdf) | BSD-3 | Merge, split, annotations. Permissive replacement for PyMuPDF. |
| OCR fallback | [PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR) | Apache-2.0 | Scanned pages and PP-StructureV3 tables. Runs local. |
| XBRL | [Arelle](https://github.com/Arelle/Arelle) | Apache-2.0 | Validate and extract XBRL. Deterministic, exact. |
| SEC filings | [edgartools](https://github.com/dgunning/edgartools) | MIT | 10-K/10-Q/8-K, XBRL financials, company facts. |
| Identity / dedup | [Splink](https://github.com/moj-analytical-services/splink) | MIT | Probabilistic entity resolution on names, addresses, identifiers. |
| Schema enforcement | [Instructor](https://github.com/567-labs/instructor) + Pydantic v2 | MIT | Typed extraction; fail closed on schema violation. |
| Fact store | PostgreSQL + [pgvector](https://github.com/pgvector/pgvector) | PostgreSQL | Exact facts in relational tables, embeddings alongside. |
| Excel output | [openpyxl](https://github.com/themech/openpyxl) | MIT | In-place template edits, comments, formulas. |
| Excel generation | [XlsxWriter](https://github.com/jmcnamara/XlsxWriter) | BSD-2 | From-scratch workbooks with charts. Never on the same file as openpyxl. |
| Formula checking | [formulas](https://github.com/vinci1it2000/formulas) | MIT | Evaluate the workbook in Python and assert cached values match. |
| PowerPoint output | [python-pptx](https://github.com/scanny/python-pptx) | MIT | Fill the buyer's master, placeholders, tables, new charts. |
| PDF highlight UI | [react-pdf-highlighter](https://github.com/agentcooper/react-pdf-highlighter) | MIT | Click a fact → page → bbox. |
| Eval harness | [DeepEval](https://github.com/confident-ai/deepeval) | Apache-2.0 | Assertions for extraction and citation metrics in CI. |

Supporting, not optional: **LibreOffice headless** (MPL-2.0) for formula recalculation and PPTX→PDF rendering; **Keycloak** (Apache-2.0) for SSO; **OpenLineage + Marquez** (Apache-2.0) for provenance events; **Presidio** (MIT) for PII detection before anything leaves the boundary.

For UK deals, add three: **ixbrl-parse** (MIT) reads one Companies House iXBRL filing into tagged facts, contexts and units; **stream-read-xbrl** (MIT, UK government) streams bulk accounts filings into a flat table; **langextract** (Apache-2.0) returns character offsets for narrative facts, which map to page + bbox through Docling. The first two close a catalogue gap; the third adds span-level grounding to Docling's layout-level grounding.

---

## 3. Full catalogue by layer

### 3.1 Ingestion and parsing

| Project | Licence | Verdict | Notes |
|---|---|---|---|
| Docling | MIT | **Use** | Best permissive all-round parser with bbox provenance. |
| pdfplumber | MIT | **Use** | Word-level boxes; verification of quotes. |
| pypdf | BSD-3 | **Use** | Manipulation, annotations, redaction. |
| iXBRL (UK, single filing) | ixbrl-parse | MIT | **Use** | Tagged facts, contexts, units from a Companies House iXBRL file. |
| iXBRL (UK, bulk) | stream-read-xbrl | MIT | **Use** | Government-maintained; many accounts filings streamed into a flat table. |
| Span grounding (narrative) | langextract | Apache-2.0 | **Use** | LLM extraction with character offsets; map offsets to page + bbox. |
| pdfminer.six | MIT | Use if needed | Lower-level text extraction. |
| Camelot | MIT | **Use as fallback** | Good on ruled/lattice tables; weaker on borderless. |
| img2table | MIT | Use as fallback | Image/scan table detection. |
| Table Transformer (TATR) | MIT | Optional | Table detection model; useful when Docling's table model fails. |
| LayoutParser | Apache-2.0 | Optional | Layout models; mostly superseded by Docling. |
| deepdoctection | Apache-2.0 | Optional | Orchestration around Detectron2/docTR. |
| PaddleOCR / PP-StructureV3 | Apache-2.0 | **Use for scans** | OCR + table structure; strong multilingual. |
| Tesseract | Apache-2.0 | Fallback | Boring, reliable, no GPU. |
| EasyOCR | Apache-2.0 | Fallback | Docling's default OCR route. |
| docTR | Apache-2.0 | Fallback | Clean OCR pipeline. |
| Kreuzberg | MIT | Evaluate | 88+ formats, single API, Rust core. Good if you need breadth fast. |
| Unstructured | Apache-2.0 (core) | Evaluate | Broad format support; enterprise features are commercial. |
| MinerU | Apache-2.0 + terms | Evaluate | Excellent tables/formulas; attribution + $20M/month threshold. |
| olmOCR | Apache-2.0 | Watch | VLM OCR; strong on degraded scans; GPU cost. |
| Granite-Docling | Apache-2.0 | Watch | Small VLM doc parser from IBM; check model card. |
| python-calamine | MIT | Use for XLSX input | Fast Rust reader. |
| LibreOffice headless | MPL-2.0 | **Use** | DOCX/PPTX/XLSX conversion and recalculation. |
| Marker | GPL-3.0 | **Ban** | Copyleft; commercial terms above threshold. |
| Surya | GPL-3.0 | **Ban** | Also taints the `docling-surya` plugin. |
| PyMuPDF / MuPDF / PyMuPDF4LLM | AGPL-3.0 / commercial | **Ban** | The default choice of coding agents; forbid by name. |
| iText | AGPL-3.0 / commercial | **Ban** | Same trap. |
| Ghostscript | AGPL-3.0 / commercial | **Ban** | Sometimes pulled in by PDF pipelines. |

### 3.2 Financial, registry and public data

| Source / project | Licence / terms | Verdict | Notes |
|---|---|---|---|
| edgartools | MIT | **Use** | SEC filings + XBRL financials. |
| Arelle | Apache-2.0 | **Use** | XBRL validation/extraction. |
| SEC `companyfacts` / `submissions` API | US public domain | **Use** | Deterministic company facts; no key. |
| SEC full-text search API | US public domain | **Use** | Find filings mentioning a term. |
| Companies House API (UK) | Free, Open Government Licence | **Use** | Company profile, officers, filings, accounts. Rate-limited. |
| Companies House iXBRL accounts | Open Government Licence | **Use** | Most accounts are tagged, not plain PDF. Parse with `stream-read-xbrl` (bulk) or `ixbrl-parse` (single filing). |
| GLEIF LEI data | Open | Use | Legal entity identifiers and parent relationships. |
| OpenCorporates | ODbL data / commercial API | Caution | API is paid; check redistribution terms. |
| SEDAR+ (Canada) | Paid bulk data; no free API | **Defer** | Scraping breaches terms. |
| CourtListener / RECAP | Free API; data licences vary | Evaluate | US litigation; useful for risk sections. |
| USPTO PatentsView | Open | Evaluate | Patent activity for competitor teardowns. |
| World Bank Indicators API | CC BY 4.0 | **Use** | Macro and market sizing; attribution. |
| OECD Data Explorer API | Free, terms | **Use** | Sector statistics. |
| IMF Data API | Free, terms | Use | Macro. |
| FRED API | Free, terms | Use | US series. |
| Eurostat API | Free, terms | Use | EU statistics. |
| UN Comtrade | Free tier | Evaluate | Trade flows. |
| GDELT | Open | Evaluate | News event stream. |
| Wikidata | CC0 | Use | Entity seeds, aliases. |
| OpenBB Platform | Apache-2.0 (v5/ODP 2.0.0+) | Evaluate | Aggregation layer only; provider terms still bind. Older releases are AGPL. |
| OpenSanctions | CC BY-NC 4.0; commercial licence required | **Do not embed** | Use OFAC/EU/UN official lists (public domain) for v1. |
| yfinance | Apache-2.0 code, Yahoo terms | Avoid | ToS and rate-limit fragility. |

### 3.3 Fact store, entity resolution, lineage

| Project | Licence | Verdict | Notes |
|---|---|---|---|
| PostgreSQL + pgvector | PostgreSQL | **Use** | Relational facts + vector search. |
| Splink | MIT | **Use** | Probabilistic record linkage; runs on DuckDB/Spark. |
| dedupe | MIT | Optional | Interactive dedup for smaller sets. |
| Zingg | Apache-2.0 | Optional | Spark-scale ER. |
| OpenLineage | Apache-2.0 | **Use** | Standard events for every fact's lineage. |
| Marquez | Apache-2.0 | **Use** | Store and visualise lineage events. |
| DataHub / OpenMetadata | Apache-2.0 | Later | Full catalogues; too heavy for v1. |
| Apache AGE | Apache-2.0 | Optional | Graph queries inside Postgres if the claim graph grows. |
| Great Expectations / Pandera | Apache-2.0 / MIT | **Use** | Validate facts (nulls, ranges, units) before they enter the ledger. |
| W3C PROV / `prov` | MIT (library) | Optional | Formal provenance export. |

### 3.4 Output generation

| Project | Licence | Verdict | Notes |
|---|---|---|---|
| openpyxl | MIT | **Use** | In-place template edit; comments; formulas. |
| XlsxWriter | BSD-2 | **Use** | New workbooks, charts. Cannot read existing files. |
| formulas | MIT | **Use** | Evaluate formulas headlessly; assert values. |
| xlcalculator | MIT | Alternative | Excel formula → Python. |
| python-pptx | MIT | **Use** | Template fill, placeholders, tables, new charts. |
| PptxGenJS | MIT | Alternative (Node) | If the deck pipeline lives in TypeScript. |
| python-docx | MIT | Use if needed | Memos and report annexes. |
| SheetJS (community) | Apache-2.0 | Use for JS parsing | Reading XLSX in the browser/Node. |
| ExcelJS | MIT | Alternative (Node) | Read/write XLSX. |
| pycel | GPL-3.0 | **Ban** | Copyleft. |
| HyperFormula | GPL-3.0 / commercial | **Ban** | Copyleft unless paid. |
| Aspose / Spire | Commercial | Not now | Only if fidelity becomes the blocker. |

### 3.5 Reviewer cockpit

| Project | Licence | Verdict | Notes |
|---|---|---|---|
| react-pdf-highlighter | MIT | **Use** | bbox highlighting on PDF.js. |
| PDF.js / pdfjs-dist | Apache-2.0 | **Use** | Renderer underneath. |
| TanStack Table | MIT | **Use** | Fact table, sorting, filtering. |
| AG Grid Community | MIT | Alternative | Heavier, richer grid. |
| shadcn/ui + Radix | MIT | **Use** | UI primitives. |
| TipTap | MIT (core) | Later | If reviewers edit narrative in-app. |
| EmbedPDF | Apache-2.0 except `cloudpdf/server` (FCL-1.0-ALv2) | Watch | Mixed-licence repo. Import named viewer packages only; never vendor the repo. Not needed while react-pdf-highlighter works. |
| Nutrient / PSPDFKit | Commercial | Not now | Only if annotation fidelity becomes essential. |

### 3.6 Evaluation, observability, security, orchestration

| Project | Licence | Verdict | Notes |
|---|---|---|---|
| DeepEval | Apache-2.0 | **Use** | Pytest-style LLM assertions. |
| RAGAS | Apache-2.0 | **Use** | Faithfulness/context metrics. |
| promptfoo | MIT | **Use** | Prompt/model regression suites. |
| Inspect AI | MIT | Evaluate | Rigorous eval framework from UK AISI. |
| Phoenix (Arize) | Apache-2.0 | Optional | Tracing + evals UI. |
| Langfuse | MIT (core) | Optional | LLM tracing; enterprise features separate. |
| Opik | Apache-2.0 | Optional | Tracing + eval. |
| MLflow | Apache-2.0 | Optional | Experiment tracking. |
| Playwright | Apache-2.0 | **Use** | Cockpit end-to-end tests. |
| Keycloak | Apache-2.0 | **Use** | SSO (OIDC/SAML), RBAC. |
| Ory | Apache-2.0 | Alternative | API-first identity. |
| Zitadel | AGPL-3.0 | **Avoid** | Licence changed. |
| Casbin / OPA | Apache-2.0 | Use if needed | Fine-grained authorisation. |
| Presidio | MIT | **Use** | PII detection/redaction. |
| OpenTelemetry | Apache-2.0 | **Use** | Traces, metrics, audit events. |
| SOPS | MPL-2.0 | Use | Secrets in Git with KMS. |
| Trivy / Syft / Grype | Apache-2.0 | **Use** | Image and dependency scanning, licence scan. |
| Prefect / Dagster | Apache-2.0 | Optional | Pipeline orchestration when ingestion grows. |
| Temporal | MIT | Optional | Durable workflows. |
| MinIO | AGPL-3.0 | **Avoid** | Use S3-compatible storage or plain filesystem. |
| Typesense | GPL-3.0 | **Avoid** | Use Postgres FTS or OpenSearch (Apache-2.0). |

---

## 4. Ban list — with the reason, so the agent cannot argue

| Package | Licence | Why it is banned |
|---|---|---|
| PyMuPDF / fitz / MuPDF / PyMuPDF4LLM | AGPL-3.0 or commercial | Network copyleft; a PE security review will reject it. Also a very common transitive dependency. |
| Marker | GPL-3.0 + commercial terms | Copyleft; commercial threshold. |
| Surya / `docling-surya` | GPL-3.0 | Taints an otherwise MIT pipeline. |
| HyperFormula | GPL-3.0 or commercial | Copyleft. |
| pycel | GPL-3.0 | Copyleft. |
| Zitadel | AGPL-3.0 | Licence changed; avoid in a proprietary product. |
| MinIO | AGPL-3.0 | Same. |
| Typesense | GPL-3.0 | Same. |
| iText | AGPL-3.0 or commercial | Same. |
| Ghostscript | AGPL-3.0 or commercial | Same; often pulled in silently. |
| OpenSanctions data | CC BY-NC 4.0 | Non-commercial only without a paid licence. |
| Qwen2.5-VL 72B (and some other open weights) | Qwen licence, not Apache | Check each model card; the 7B is Apache-2.0, the 72B is not. |

CI rule: fail the build if `pip-licenses --fail-on "GPL;AGPL"` (or equivalent) reports anything in the runtime tree. Keep the ban list in the repo, not in a prompt.

Transitive-risk notes from the third-list check: `financial-risk-agent` (Apache-2.0) hard-requires `PyMuPDF>=1.24`; `brand-docs` (MIT) has an optional PyMuPDF raster path plus Poppler `pdftoppm`; `pdf-component-library` ships **no licence file at all** (all rights reserved). Read the first two for design; use none of them as dependencies.

---

## 5. Watch list — not v1

| Project | Why wait |
|---|---|
| MinerU | Better tables than Docling on some benchmarks, but attribution + revenue threshold; add as a second parser only if Docling's recall is short. |
| olmOCR / Granite-Docling / dots.ocr | VLM OCR is strong on bad scans but adds GPU cost and a second failure mode. |
| DePlot / ChartGemma | Chart data extraction is a genuine gap, but accuracy is not yet citation-grade; use for internal estimates, never as a sourced fact. |
| Univer / Luckysheet | In-app spreadsheet editing; not needed while we emit XLSX. |
| DataHub / OpenMetadata | Real catalogues, too heavy for one firm. |
| OpenBB | Useful aggregation, but every provider has its own terms; only after the public-source wedge works. |

---

## 6. Which repo serves which of our five tools

| Our tool | Components |
|---|---|
| **1. Source Ledger** | Docling, pdfplumber, pypdf, PaddleOCR, Arelle, edgartools, Companies House API, Instructor/Pydantic, Postgres/pgvector, Splink, OpenLineage/Marquez, Great Expectations/Pandera |
| **2. Market Pack** | World Bank, OECD, IMF, FRED, Eurostat, GDELT, Wikidata, openpyxl, XlsxWriter, formulas, python-pptx |
| **3. Competitor Teardown** | edgartools, Companies House, CourtListener, PatentsView, Docling, python-pptx, (later) ChartGemma |
| **4. Review Cockpit** | react-pdf-highlighter, PDF.js, TanStack Table, shadcn/ui, DeepEval, RAGAS, Presidio, Playwright |
| **5. Report Composer** | python-pptx, openpyxl, XlsxWriter, formulas, LibreOffice headless, PptxGenJS (if Node) |
| **Platform** | Keycloak, OpenTelemetry, OpenLineage, Trivy/Syft/Grype, Docker/Compose, K8s/Terraform, SOPS |

---

## 7. Adoption order (four weeks, one increment at a time)

**Week 1 — prove provenance.**
Docling + pdfplumber + pypdf → Instructor/Pydantic → Postgres. One 10-K, 50 facts, every fact resolves to page + bbox + quote. No UI, no Office output.

**Week 2 — prove determinism.**
Arelle + edgartools for XBRL; Camelot/img2table only for non-XBRL tables; Splink for entity names; Great Expectations for fact validation; DeepEval golden set in CI. This is the week that decides whether the product is real.

**Week 3 — prove the reviewer's minute.**
react-pdf-highlighter + TanStack Table + the five flags. Time a reviewer on 10 facts. If it is over 10 minutes, stop and fix the cockpit before touching exports.

**Week 4 — prove the artefact.**
openpyxl/XlsxWriter + python-pptx + formulas + LibreOffice recalc/render. Round-trip the buyer's real template; visual-diff the PDF.

Only after week 4: Keycloak, Presidio, OpenLineage, packaging. Security is not a week-1 feature, but it is a week-5 gate.

---

## 8. What this saves, and what it does not

**Saves:** writing PDF layout models, OCR, XBRL parsers, PDF renderers, Office file writers, auth, eval scaffolding, lineage plumbing. That is months of work and most of the undifferentiated risk.

**Does not save:** the metric registry; the conflict rules; the difference between GAAP and adjusted; the five cockpit checks; quote-on-page verification; the security questionnaire; the buyer's trust. Those are the product, and they are all custom.

The honest framing for the team: this stack gets you to a working demo in weeks. It does not get you to a sellable workbench. The distance between those two is the reconciliation logic and the reviewer's minute — the same two things the market analysis said would decide the company.

---

## 9. Third-list verification (2026-11-21)

Fourteen repositories proposed by a third agent were checked individually — existence, licence, stars, last push, and the `LICENSE` / requirements files wherever licence was in doubt. All exist. Three are adoptable, three are pattern sources, one has no licence.

| Outcome | Repos |
|---|---|
| Adopt (pinned) | `ixbrl-parse`, `stream-read-xbrl`, `langextract` |
| Read for patterns only | `financial-risk-agent` (proposal vs assurance split; decision certificate), `brand-docs` (buyer-template fidelity), `presenton` (self-hosting) |
| Evaluation corpus | `LEDGER` (4,999 reports, 31 KPIs per company-year) |
| Conditional | `power-pptx` (fork, 16 stars), `embed-pdf-viewer` (mixed licence) |
| Reject | `pdf-component-library` (no licence), `parapdf` (4 weeks old, 0.x) |

Structural correction recorded there: the UK ingestion path is `Companies House API → iXBRL → fact store`, not PDF-first. Full per-repo table and the two licence traps: [`third-list-verification.md`](./third-list-verification.md).

---

## 10. Sources

- [Docling — MIT](https://github.com/docling-project/docling) · [Docling paper (MIT)](https://arxiv.org/html/2501.17887v1)
- [Docling Surya plugin — GPL note](https://docling-project.github.io/docling/_generated/examples/suryaocr_with_custom_models/)
- [Surya — GPL-3.0-or-later](https://pypi.org/project/surya-ocr/0.14.7/)
- [MinerU licence — Apache-2.0 + additional terms](https://github.com/opendatalab/MinerU/blob/master/LICENSE.md)
- [Kreuzberg — MIT](https://news.ycombinator.com/item?id=43057375)
- [Unstructured — Apache-2.0 core](https://unstructured.io/blog/when-open-source-isnt-good-enough)
- [olmOCR — Apache-2.0](https://github.com/allenai/olmocr)
- [PaddleOCR — Apache-2.0](https://github.com/PaddlePaddle/PaddleOCR)
- [Arelle — Apache-2.0](https://arelle.org/about/)
- [edgartools — MIT](https://github.com/dgunning/edgartools)
- [Companies House API](https://developer.company-information.service.gov.uk/)
- [PyMuPDF — AGPL-3.0/commercial](https://www.file2markdown.ai/blog/is-pymupdf-free-for-commercial-use)
- [HyperFormula — GPL-3.0/commercial](https://handsontable.com/docs/hyperformula/guide/licensing.html)
- [OpenBB — Apache-2.0 from ODP 2.0.0](https://openbb.co/blog/license-change-openbb-platform-goes-agpl/) · [current licence FAQ](https://docs.openbb.co/odp/python/faqs/license)
- [OpenSanctions — CC BY-NC, commercial licence required](https://www.opensanctions.org/licensing/)
- [World Bank data — CC BY 4.0](https://casrai.org/guides/world-bank-data)
- [DeepEval Apache-2.0, RAGAS Apache-2.0, promptfoo MIT](https://agentscamp.com/guides/evaluation/best-llm-eval-tools-2026)
- [Splink](https://moj-analytical-services.github.io/splink/index.html) · [dedupe / Zingg comparison](https://tilores.io/content/best-open-source-entity-resolution-and-record-linkage-libraries-splink-zingg-dedupe-and-when-to-move-beyond-them/)
- [OpenLineage](https://openlineage.io/) · [Marquez](https://marquezproject.ai/)
- [Keycloak / Zitadel / Ory comparison](https://skycloak.io/blog/open-source-authentication-comparison-2026/)
- [Presidio](https://github.com/data-privacy-stack/presidio)
- [PptxGenJS](https://www.npmjs.com/package/pptxgenjs) · [python-pptx](https://python-pptx.readthedocs.io/)
- [ixbrl-parse — MIT](https://github.com/kanedata/ixbrl-parse) · [stream-read-xbrl — MIT](https://github.com/uktrade/stream-read-xbrl)
- [langextract — Apache-2.0](https://github.com/google/langextract)
- [LEDGER benchmark — MIT](https://github.com/artefactory/LEDGER)
- [brand-docs — MIT](https://github.com/ferdinandobons/brand-docs)
- [financial-risk-agent — Apache-2.0, requires PyMuPDF](https://github.com/siqiwang0712-commits/financial-risk-agent)
- [EmbedPDF licensing notice — Apache-2.0 + FCL for cloudpdf/server](https://github.com/embedpdf/embed-pdf-viewer/blob/main/LICENSE)
- [pdf-component-library — no licence detected](https://github.com/allenai/pdf-component-library)
