# The other agent's open-source plan — what to keep, what to fix, what it missed

> Reviewed: the 106-line answer in `cda90072-…txt`. Scope: the "45–55% coverage" table, the repo list, and the copy-pasteable `CDD WORKBENCH (v1)` directive.
>
> Short version: **use it as a shopping list, not as the brief.** The library choices are largely right. The spec is a demo brief — it optimises for "can we parse a PDF and write a deck" and is silent on the three things that decide whether a consulting firm can buy the result: the data boundary, the accuracy evidence, and the reviewer's workflow.

---

## 1. What is right, and should survive into our v1

| Choice | Verdict | Note |
|---|---|---|
| **Docling** (IBM) for layout, tables, bounding boxes | Keep | MIT-licensed, Linux Foundation-governed, preserves provenance. Correct primary parser. |
| **Instructor + Pydantic v2** for typed extraction | Keep | Forces the model to emit our schema or fail. Right tool. |
| **edgartools** for SEC EDGAR | Keep | MIT, parses XBRL and filings directly. Avoids writing an XBRL parser. |
| **PostgreSQL + pgvector**, no LangChain / LlamaIndex | Keep | Exact facts in relational tables, semantic lookup alongside. The "no framework for the ledger" call is correct. |
| **openpyxl / XlsxWriter** for Excel | Keep, with rules | Native formulas and comments, yes. See §3 for the traps. |
| **python-pptx** for PowerPoint | Keep, with rules | Load the buyer's master, fill placeholders. See §3 for what it cannot do. |
| **react-pdf-highlighter** (MIT) | Keep | Click-a-number → page → bounding box is the right interaction. |
| **Next.js + TypeScript + Tailwind**, FastAPI | Keep if it matches our team | Nothing here is load-bearing; the stack should follow whoever builds it. |
| **Source-tier reconciliation** | Keep the idea, rewrite the rule | Tier order is a sensible default; it is not a universal law. See §3.6. |
| **Hidden `_Source_Ledger` sheet + cell comments** | Keep | This is the right instinct for Excel provenance. Needs a join key, not just prose. |
| **Build order** (ledger → reconcile → cockpit → export) | Keep | Correct dependency order. Needs acceptance criteria, which it lacks. |

---

## 2. Factual claims that are wrong or unverified

Verified 2026-11-21 against project docs and package metadata.

| # | Claim in the other answer | Status | Correction |
|---|---|---|---|
| 2.1 | "All the tools listed above are permissive." | **False, and it contradicts itself two paragraphs later** | Marker and its OCR stack (Surya) are **GPL-3.0-or-later**. Confirmed on PyPI and in Docling's own Surya-integration docs. |
| 2.2 | "Drop Marker; its weights use a restrictive licence." | **Directionally right, imprecise** | Marker's *code* is GPL-3.0; commercial terms apply above a revenue threshold. Either way it is out for a product sold into a PE security review. |
| 2.3 | Nothing said about the **Docling–Surya plugin** | **Missing trap** | `docling-surya` pulls GPL code into an otherwise MIT pipeline. A coding agent may "improve OCR" by enabling it and quietly taint the product. **Ban the plugin explicitly.** |
| 2.4 | Nothing said about **PyMuPDF** | **Missing trap** | The most common PDF library in Python is **AGPL-3.0 / commercial**. Agents reach for it by default for text and coordinates. Ban it by name; prefer Docling's own PDF backend. |
| 2.5 | "Add `sedar` scrapers." | **Not viable as written** | SEDAR was replaced by **SEDAR+ in 2024**; there is no free official API, bulk data is a paid product, and the terms restrict scraping. `sec-api` is a **paid commercial API**, not open source. Do not put "SEDAR scraper" in a brief — an agent will build something that breaches terms. Use SEDAR+ bulk data or defer Canada. |
| 2.6 | "Write live Excel formulas (`=CAGR()`)." | **Bug** | Excel has no `CAGR()` function. Use `=RRI(nper, pv, fv)` or `=(fv/pv)^(1/n)-1`. An agent will copy this literally and ship `#NAME?`. |
| 2.7 | "Vision models only where Docling confidence < 0.85." | **Unfounded threshold** | Docling does not expose a calibrated confidence you can threshold that way. This number is invented. Define verification yourself (§4.4). |
| 2.8 | "Claude/GPT via private VPC endpoint." | **Sloppy** | Claude and GPT are not deployed in the client's VPC. They are reached via Bedrock / Vertex / Azure OpenAI, or not at all. The brief must say: **no public API call ever sees a client page.** |
| 2.9 | "Open source covers 45–55% of engineering effort." | **Made up** | No basis. Not a planning input and not something to say to a buyer. Useful only as a vibe ("a lot of the plumbing is solved"). |
| 2.10 | "Tools 4 and 5" | **Numbering confusion** | Its "Tools 1–3" are *layers*, not our tools. Our five are Source Ledger, Market Pack, Competitor Teardown, Review Cockpit, Report Composer. A brief with two numbering schemes will build the wrong thing. Use our names only. |

---

## 3. Technical traps the brief walks straight into

**3.1 XBRL is being ignored.** The spec sends every SEC filing through a vision/table pipeline. But 10-K/10-Q financials are already structured in XBRL — deterministic, free, exact. Vision-parsing them is slower, costlier and less accurate. Correct priority:

> **XBRL / company-facts → text-layer table extraction → VLM**, and only drop a tier when the source has no structure (investor decks, broker reports, private-company filings, scanned PDFs).

**3.2 Excel formulas ship without values.** openpyxl and XlsxWriter write the formula string, not the result. The consultant opens the workbook and sees `0` or `#VALUE!` until Excel recalculates; some viewers never do. Fix: recalculate headlessly (LibreOffice `--convert-to xlsx`) before delivery, and assert cached values exist in a test.

**3.3 openpyxl and XlsxWriter cannot be mixed on one file.** XlsxWriter cannot read an existing workbook at all; openpyxl can read/write but can silently drop charts and some features on re-save. So "load the client's model and fill it" is not one decision, it is three:

| Path | Preserves | Loses | Use when |
|---|---|---|---|
| openpyxl in-place edit | styles, most formulas, merged cells | charts, some conditional formats, images | client template is mostly tables |
| Generate new from template styles | full control of every cell | the client's existing charts/links | we build the model from scratch |
| XML patch / Office.js add-in | almost everything | engineering time | later, only if fidelity becomes the blocker |

Pick one per output type and write a **round-trip fidelity test** against the buyer's real template. Do not promise "preserves master styles" until that test passes.

**3.4 python-pptx cannot edit the client's existing charts.** It can populate placeholders and tables and add *new* charts; it cannot reliably rewrite chart XML inside an existing slide, and copying slides between decks is unsupported. So the promise is: **fill the template's text and tables, rebuild charts from our data** — not "edit their charts". Render to PDF and pixel-diff against the template before delivery, or layout breakage will be found by the client, not by us.

**3.5 "Zero hallucination" is not a testable statement.** Replace with assertions a test can fail: the quote appears on the stated page; the bounding box contains the value; the table's rows sum to its stated total; every material number has a `fact_id`. See §4.4.

**3.6 The reconciliation rule is too simple to trust.** "Audited filing > investor deck > press release > news, flag >2%" is a decent default and a bad universal rule. A company's *latest guidance* lives in the press release; a 10-K can be nine months stale. And "revenue" can mean GAAP, adjusted, constant-currency, or segment-only. Correct design:

- A **metric registry** defines, per metric: definition, allowed source tiers in priority order, period-alignment rule, currency rule, basis (GAAP / adjusted), and a tolerance.
- Compare only within `(entity, metric, period, basis, currency)`.
- Inside tolerance → keep the highest-priority source, record the others as alternates.
- Outside tolerance → **flag, never auto-resolve**. A human decision is stored with the fact.
- The 2% default becomes a per-metric field. Some metrics (headcount) tolerate 0%; some (market size estimates) tolerate 30%.

**3.7 No entity resolution.** Company names, tickers, subsidiaries, share classes, fiscal calendars. Without an `entity_id`, the ledger happily reconciles two different companies' "revenue". This is unglamorous and load-bearing.

---

## 4. What the brief is missing — the part that decides whether it sells

**4.1 Security and deployment as a workstream, not a sentence.**
"Deployed inside the client's VPC" is one clause in a 40-line spec. In reality it is the sales cycle: 1–6 months of review, SOC 2 questionnaires, sub-processor lists, DPAs, pen-test findings. Build to pass from day one: SSO (OIDC/SAML), RBAC, append-only audit log of every fact view/edit/export, encryption at rest and in transit, retention and hard-delete config, egress allowlist, no-training attestation, containerised single-tenant deploy (Docker/Compose first, K8s/Terraform when a client asks). Retrofitting this after a pilot is how pilots die.

**4.2 The evaluation harness, in Step 1.**
The spec has no way to know whether an extraction is right. Build a golden set on day one: 3 real documents, ~100 facts, 10 tables, 5 scanned pages, hand-labelled. Score every pipeline change on:

- extraction recall / precision on material metrics,
- **citation accuracy** — quote actually on that page, bbox actually contains the value,
- arithmetic accuracy — deterministic code, not the model,
- **reviewer minutes per page** — the product metric.

Wire it into CI. Without it, every "improvement" is an opinion.

**4.3 The Review Cockpit is more than a PDF highlight.**
Highlighting is necessary but not sufficient. v1 checks:

1. claim with no source,
2. number with no `fact_id`,
3. total that does not reconcile with its components,
4. the same metric stated differently in two sections,
5. source older than the report date.

Each flag needs one action: approve, override (with reason), or send back. The cockpit's success test is a reviewer clearing a 40-page section in under an hour — nothing in the other spec measures that.

**4.4 `confidence_score` as written is noise.**
An LLM's self-reported confidence is not calibrated. Replace the single score with verification facts:

```
verified_quote_on_page   boolean
verified_bbox_contains   boolean
verified_table_reconciles boolean
extraction_method        xbrl | table | vlm
```

A fact is "high confidence" when all three pass and the method is deterministic. That is auditable; a 0.87 is not.

**4.5 Human-in-the-loop audit trail.** Every approval, override and export logged with user, timestamp, fact version. This is what makes the output defensible in an investment committee — the actual buyer of a CDD workbench.

**4.6 The public-source-first wedge.** v1 should run on public filings and decks: no client data, light security review, sellable before SOC 2. The other spec jumps to a full pipeline that implies client documents. Sequence matters commercially, not just technically.

**4.7 Cost control.** VLM calls per page, caching, batching. On a 200-page set × 50 documents, an unthrottled pipeline can quietly cost more than the pilot price.

**4.8 Acceptance criteria per step.** The other spec gives one ("200-page PDF resolves every number") and leaves the rest undefined, so an agent will declare victory when an endpoint returns HTTP 200. Every step below has a pass condition.

---

## 5. Corrected brief — paste this into the agent, not the other one

```markdown
# CDD WORKBENCH v1 — ENGINEERING BRIEF

## WHAT THIS IS
A source-linked evidence workbench for consulting due diligence. Not a chatbot, not a
deck generator. Every number in every output traces to a document, a page, a box and a
verbatim quote. Sold to one firm, deployed in their environment.

## NON-NEGOTIABLES
1. The LLM never does arithmetic. All totals, growth rates and ratios are computed in
   Python and stored as facts with a method label.
2. Every fact carries: fact_id, entity_id, metric_id, period_start, period_end,
   fiscal_year, value, unit, currency, basis (GAAP|adjusted|unknown), source_doc_id,
   page, bbox, verbatim_quote, extraction_method (xbrl|table|vlm),
   verified_quote_on_page, verified_bbox_contains, verified_table_reconciles,
   source_tier, licence_class, ingested_at, supersedes_fact_id.
3. No document leaves the deployment boundary. Model calls go only to the configured
   endpoint (Azure OpenAI / Bedrock / Vertex / local vLLM) approved by the client.
   No training, no retention, no logging of page content by the provider.
4. No LangChain, no LlamaIndex, no agent framework in the ledger path.
5. v1 ingests PUBLIC sources only. LICENSED_RESTRICTED sources are blocked unless
   licence_class is explicitly enabled for that client.

## APPROVED DEPENDENCIES (verify licences in CI with pip-licenses)
- docling (MIT) — primary parser. DO NOT enable docling-surya (GPL).
- instructor + pydantic v2 (MIT)
- edgartools (MIT) — SEC filings, XBRL first
- PostgreSQL + pgvector (PostgreSQL licence)
- openpyxl (MIT) and XlsxWriter (BSD-2) — never on the same file
- python-pptx (MIT)
- fastapi (MIT), next.js (MIT), react-pdf-highlighter (MIT)
- LibreOffice headless (MPL-2.0) — recalculation and PDF rendering only
- ixbrl-parse (MIT) and stream-read-xbrl (MIT) — UK Companies House iXBRL accounts
- langextract (Apache-2.0) — narrative extraction returning character offsets
FORBIDDEN: PyMuPDF/fitz (AGPL/commercial), marker, surya, any GPL/AGPL package in the
runtime path. CI fails on a forbidden licence. Note: financial-risk-agent and brand-docs
are reference reading only — both touch PyMuPDF.

## INGESTION PRIORITY
1. XBRL / company-facts where available — deterministic, exact, cheap.
   UK: Companies House iXBRL accounts go through ixbrl-parse (one filing) or
   stream-read-xbrl (bulk); do not load the PDF when the tagged file exists.
2. Text-layer table extraction (docling) for structured PDFs.
3. VLM only for pages with no usable text layer (scans, image-only tables, charts).
Never run the vision path on a page that already has structured data.

## METRIC REGISTRY
Each metric row defines: definition, unit, allowed source tiers in priority order,
period alignment, currency handling, basis, tolerance_pct.
Reconcile only within (entity, metric, period, basis, currency). Inside tolerance keep
the highest-priority source and record alternates. Outside tolerance raise a CONFLICT
and require a human decision; store the decision, the reason and the user.
Never compare GAAP to adjusted, or two currencies without an FX fact.

## EXCEL OUTPUT
- Data cells contain live formulas or values linked to named ranges; no hardcoded totals.
- CAGR is =RRI(n, pv, fv) — there is no CAGR() function.
- Every data cell has a comment carrying its fact_id.
- Hidden sheet `_Source_Ledger`: fact_id, entity, metric, period, value, unit, doc,
  page, quote, url, retrieved_at. The comment is the join key.
- After writing, recalculate headlessly and assert cached values exist. Open-in-Excel
  must show numbers, not 0.
- Round-trip test against the buyer's real template; fail on dropped charts or broken
  merged cells. Do not claim full fidelity beyond what the test proves.

## POWERPOINT OUTPUT
- Load the buyer's .pptx master. Populate placeholders and tables. Do not override
  theme fonts, colours or slide size.
- Charts are rebuilt from our data, not edited inside existing chart XML.
- Every exhibit gets a footnote: [Source: <doc>, p. <n> | <fact_id>].
- Render to PDF, visual-diff against the master, fail on layout shift beyond threshold.

## REVIEW COCKPIT (v1, minimal)
Split screen: fact table ↔ PDF with bbox highlight.
Flags: unsupported claim; number without fact_id; total ≠ sum of parts; metric stated
differently in two sections; source older than report date.
Actions: approve / override(reason) / send back. Every action appended to the audit log.
Success metric: reviewer clears 10 facts in under 10 minutes.

## EVALUATION HARNESS (built in Step 1, runs in CI)
Golden set: 3 documents, ~100 facts, 10 tables, 5 scanned pages.
Report: extraction recall/precision, citation accuracy (quote on page, bbox contains
value), arithmetic accuracy, reviewer minutes per page.
No pipeline change merges without running it.

## SECURITY & DEPLOYMENT
SSO (OIDC/SAML), RBAC (admin/reviewer/analyst), append-only audit log, encryption at
rest and in transit, retention + hard delete, outbound egress allowlist (filing APIs +
approved model endpoint only), no-training attestation, single-tenant container.
Ship docker-compose for the pilot; K8s/Terraform only when a client asks.

## BUILD ORDER AND ACCEPTANCE
1. Ledger schema + ingestion (XBRL → tables → VLM).
   PASS: a 200-page filing set resolves every material number to page + bbox + quote;
   eval harness runs and reports.
2. Reconciliation service + API (/ingest, /facts, /audit/{fact_id}).
   PASS: seeded conflicts are caught; near-identical facts are not flagged; every
   conflict has a human-resolution record.
3. Review cockpit.
   PASS: 10 facts spot-checked in under 10 minutes; every flag has one action.
4. Excel + PowerPoint export.
   PASS: buyer template round-trips with no layout break; formulas calculate; ledger
   links resolve from every data cell.
5. Hardening.
   PASS: internal security checklist signed off; audit log complete; no forbidden
   licence in the dependency tree.

## OUT OF SCOPE FOR v1
Data-room / VDR ingestion; interview synthesis; benchmark flywheel; multi-tenant SaaS;
mobile; editing the client's existing charts.

## TWO INPUTS NEEDED BEFORE STEP 1
1. Inference route and the client's cloud (Azure OpenAI / Bedrock / Vertex / vLLM /
   on-prem). Default to whatever the buyer's security team already approves.
2. Reference sector + three companies for the 200-page test set, with public filings.
```

---

## 6. What still has to be decided by us, not by an agent

1. **Inference route.** Azure OpenAI, Bedrock, Vertex, local vLLM, or on-prem. It changes packaging, cost and the security questionnaire — and the buyer usually has a preference already. Ask the buyer, not the agent.
2. **Reference sector and three companies** for the 200-page acceptance test. Pick a sector where the target firm actually does deals and the filings are public (e.g. UK industrials: Companies House accounts + annual reports; or US software: 10-K + investor decks). Without this, Step 1 has no test data and "done" is unmeasurable.
3. **Excel strategy per output.** In-place edit vs generate-from-template. Decide against the buyer's actual workbook, not in the abstract.
4. **Scope of v1 output.** Market Pack only, or Market Pack + Competitor Teardown. The ledger schema supports both; the cockpit and eval set should be sized to one first.

---

## 7. One-line answer to "can we use it?"

Use the library list; rewrite the spec. It is roughly right about *what to build with* and roughly silent about *what makes it sellable*. The corrected brief in §5 replaces it; the two inputs in §6 are still needed before an agent starts.
