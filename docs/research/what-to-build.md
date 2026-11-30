# What to build

Synthesis of the three research files. The buyer is a PE deal team or a boutique commercial-due-diligence firm. The product is one platform with five surfaces, built in a fixed order. Phase 2 adds the data-room analyzer. Everything else is later or not at all.

## The decision

Build a **source-linked CDD workbench** that turns public sources into a market pack, a competitor teardown, and a review-ready report — deployed inside the buyer's boundary, producing native PowerPoint and Excel. Then extend it into the private data room once a customer trusts the output.

Not a deck generator. Not a chatbot over documents. Not a consulting firm replacement. The deck is the last mile; the evidence ledger and the reviewer's cockpit are the product.

## The five tools in v1

### Tool 1 — Source Ledger (the foundation)

**Job:** every fact in the product carries its origin.

- Ingest public filings (SEC EDGAR, Companies House, SEDAR), press releases, news, industry reports, PDFs, spreadsheets.
- Extract facts into a typed store: company, metric, period, value, unit, source document, page, quote, confidence.
- Handle tables, charts, and scanned documents (vision model, not OCR-only).
- Expose one API the other tools write against: `claim → evidence`.

**Input:** documents. **Output:** a queryable evidence graph and a citation for every number.

**Why it matters:** this is the only way to pass a boardroom accuracy bar, and the only way to answer "where did this come from?" in a review. It is also the hardest thing for a competitor to retrofit.

**Constraint it respects:** accuracy, provenance, audit trail, no training on client data.

**Done when:** a 200-page filing set produces a ledger where every extracted number resolves to a page and a quote, and a reviewer can spot-check in under a minute.

**Difficulty:** medium-high. The extraction is commodity; the schema, the table handling, and the reconciliation of conflicting sources are not.

### Tool 2 — Market Pack

**Job:** produce the first week of a CDD from public sources.

- Market size, growth, segmentation, drivers.
- Competitive landscape and share estimates.
- Customer dynamics, pricing, channel structure.
- Regulatory and macro scan.
- Output: an Excel model with every cell linked to the ledger, plus a PowerPoint draft in the firm's template.

**Input:** a company or sector name. **Output:** a native XLSX model and a PPTX section, source-linked.

**Why it matters:** it is the land. No client data, no data room, lighter security review, and it is immediately useful in a live deal. This is what makes the first sale possible in weeks rather than quarters.

**Constraint it respects:** public-source only; licensed databases are marked and not ingested unless the buyer's licence allows it.

**Done when:** a design partner says the pack is 70%+ of what an analyst would produce in week one, and every figure is traceable.

**Difficulty:** medium. The model logic and templating are the work; the research is retrieval plus synthesis.

### Tool 3 — Competitor Teardown

**Job:** compare 5–15 competitors on the dimensions that matter in a deal.

- Positioning, product, pricing, customers, go-to-market, financials where public.
- Strengths, weaknesses, recent moves, vulnerabilities.
- Output: a comparison matrix (Excel), one-page profiles, a chart pack.

**Input:** a competitor list (user-supplied or derived). **Output:** matrix, profiles, charts, all source-linked.

**Why it matters:** it is the second-most-time-consuming part of a CDD and the most reusable across deals — which is the seed of the benchmark flywheel.

**Done when:** the matrix can be filtered and every cell opens its source.

**Difficulty:** low-medium. Mostly the same pipeline as Tool 2 with a different schema.

### Tool 4 — Review Cockpit

**Job:** make the partner's or EM's review fast and complete.

- One screen per claim: assertion, evidence, confidence, contradictions.
- Flags: unsupported claim, number with no source, math that does not reconcile, inconsistent figures across sections, stale data.
- Side-by-side against the firm's template and house style.
- Approve / flag / reject, with comments that flow back into the draft.

**Input:** the draft, the ledger, the model. **Output:** a review queue, a cleaned draft, an audit log.

**Why it matters:** every study of this workflow says the bottleneck is review, not production. Everything else in the market produces more drafts faster and makes the reviewer's night worse. This is the actual wedge, and it is the feature that gets a partner to renew.

**Done when:** a reviewer can clear a 40-page section in under an hour, and the tool catches every unsupported number.

**Difficulty:** medium-high, mostly product design. This is where the company's judgment lives.

### Tool 5 — Report Composer

**Job:** assemble the deliverable.

- Storyline from the analysis, one "so what" per page.
- Sections, exhibits, appendix, source list.
- Native PPTX and XLSX, editable, in the firm's template, with charts linked to the model.
- Compliance footer, confidentiality marking, version history.

**Input:** the modules' outputs. **Output:** a native deck and workbook.

**Why it matters:** the deliverable must be an Office file the firm can edit, not a PDF and not an image. Format fidelity is table stakes, but without it nothing else is usable.

**Done when:** a design partner opens the file and edits it without touching formatting.

**Difficulty:** medium. Native generation is a known problem; template fidelity is fiddly.

## What comes after v1

### Phase 2 — Target Analyzer (the data room)

Ingest the VDR or client-uploaded financials, contracts, and customer lists inside a single-tenant deployment. Compute revenue quality: cohort retention, concentration, churn, pricing, unit economics, working capital, add-backs. Produce an analysis workbook and a red-flag list.

This is where the larger fee and the data flywheel live. It is also where the security gate is hardest. It comes second on purpose.

### Phase 3 — Interview Synthesizer

Ingest interview notes that the client already has the right to use. Code themes, extract verbatims, surface contradictions, produce a synthesis memo.

Hard constraint: no recording or transcription of expert-network calls without explicit consent and network approval. The product works on notes and transcripts the buyer supplies, not on a recorder.

### Phase 4 — Thesis and Red-Flag Builder

Turn evidence into a risk register, red flags with severity and citations, upside levers, and a draft investment thesis with the key questions for management. Human judgment stays; the tool proposes and cites.

### Phase 5 — Firm Memory

Learn the firm's templates, taxonomy, house style, and past reports (with permission). Retrieval over the precedent library. This is the switching cost, and it is the most defensible asset after the benchmark data.

### Phase 6 — Benchmark Flywheel

Anonymised, aggregated benchmarks across engagements — only with explicit consent and aggregation that cannot re-identify a client. Legally delicate; build it late, with counsel.

## What not to build

- **A generic AI slide generator.** Commoditised, and it does not solve the review problem.
- **A chatbot over documents.** No workflow, no accountability, no artifact.
- **Expert-call recording or transcription.** Legal and contractual exposure.
- **A public multi-tenant product that touches client data.** Dead at the first security review.
- **A consulting firm replacement.** You are selling a workbench, not a verdict.
- **An everything-platform before one module works.** The failure mode of every "AI for consulting" startup.

## Architecture, briefly

- **Ingestion:** connectors for EDGAR, Companies House, SEDAR, RSS, web, PDF, DOCX, XLSX; vision model for scanned pages.
- **Evidence store:** Postgres for the fact graph, object storage for documents, every fact with a source span.
- **Computation:** a Python sandbox for all arithmetic and modelling. The LLM never does the math; it orchestrates and explains.
- **Generation:** template-driven PPTX and XLSX generation (python-pptx, openpyxl/xlsxwriter, or Office JS add-in later).
- **Models:** model-agnostic; Azure OpenAI or Bedrock inside the buyer's tenant; open weights for on-prem; structured outputs; no training; zero retention.
- **Evaluation:** golden sets per module; citation coverage, math accuracy, factuality, coverage, reviewer time; regression tests in CI.
- **Deployment:** Docker/Kubernetes; Terraform for the buyer's cloud; on-prem option.
- **Security:** SSO/SCIM, RBAC, audit logs, encryption, configurable retention, sub-processor disclosure.

## Pricing

- **Pilot:** a fixed-fee pack (market + competitors) for one live deal, priced at 20–40% of the equivalent analyst cost, not 5%. A 90% discount signals that you do not understand the risk you are taking on.
- **Subscription:** per seat for the workbench after the pilot, or per engagement for funds.
- **Data room module:** priced per deal or per fund, after the security review.
- Avoid pure per-token pricing; the buyer wants a predictable cost per deliverable.

## The first 10 weeks

1. **Weeks 1–2:** pick one sector and three public companies. Build the ledger on 200 pages of filings. Manually write the market pack the tool should produce — that is the ground truth.
2. **Weeks 3–5:** build Tool 1 + Tool 2 for that sector. Output XLSX + PPTX. Test with two design partners on a live or recent deal, using public data only.
3. **Weeks 6–7:** build Tool 3. Add the Review Cockpit's first three checks: unsupported claim, number without source, math that does not reconcile.
4. **Weeks 8–9:** build Tool 5 on one firm's template. Run the full pack end to end.
5. **Week 10:** measure. Time to first draft, citation coverage, math errors, reviewer time, and whether a partner would have sent it to a client.

## How we prove it works

- Reproduce three past CDD market sections from public sources. Compare with the originals on coverage, accuracy and time.
- Instrument the review: every flag, every correction, every minute the reviewer spends.
- Track citation coverage as the primary quality metric. A claim without a source is a defect.
- Track math errors on the golden set. The target is zero, not "low".

## The one number that decides the company

**Reviewer minutes per page.** If the cockpit gets a partner through a page faster than they can read it cold, the product wins. If it does not, the product is another draft generator, and the market will treat it accordingly.
