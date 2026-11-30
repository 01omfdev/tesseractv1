# Management consulting — the actual work, role by role

Purpose: understand what every person in a consulting firm does all day, before deciding what to build. The pasted sample conversation is referenced at the end and treated as a claim to test, not a brief.

## 0. First, a correction to the frame

"Management consulting" is not one job. The $300–400B pool contains at least seven different businesses:

| Segment | Examples | What the work is | Share of pool (rough) |
|---|---|---|---|
| Strategy | McKinsey, BCG, Bain, Kearney, L.E.K., OC&C | Board-level decisions, market entry, M&A support | ~10–15% |
| Operations / implementation | Accenture, AlixPartners, Roland Berger | Fix the plant, the supply chain, the org; often on-site for months | large |
| Deal advisory | Big 4, Parthenon, OC&C | Commercial due diligence for PE | large |
| Technology consulting | Accenture, Deloitte, Capgemini | ERP, cloud, data platforms | largest |
| Risk / regulatory | Big 4, Oliver Wyman | Compliance, capital, conduct | large |
| People / organisation | Mercer, Korn Ferry, BCG | Org design, comp, change | medium |
| Public sector | McKinsey, Deloitte, PwC | Policy, procurement, transformation | medium |

The MBB-style "deck factory" — the thing the sample describes — is the strategy slice plus the front end of deal advisory. It is the most prestigious, the most imitated by AI startups, and **not the largest part of the market**. If we build for it, we should do so knowingly: it is a small pool with the most demanding buyers, and the workflow below is written for it. Other segments have different work (implementation is people on site, technology is engineers, risk is compliance docs).

## 1. The roles, and what each one actually does

### Partner / Senior Partner / Director

**Mission:** sell the work, own the client, guarantee the answer.

- Week: 2–4 client meetings, internal reviews, BD pipeline, firm committees, people development. Travel is constant.
- Day in a crunch: reads drafts at 9pm, writes margin comments, calls the EM with "what's the so-what?", presents to the CEO next morning.
- Artifacts: proposal, SOW, final deck, board memo, reference calls.
- Systems: email, calendar, the deck, the firm's CRM, knowledge portal.
- Pains: review is the bottleneck; no memory of what the firm already knows; proposal assembly from scratch; fee pressure; partner time is the scarcest and most expensive resource in the firm.

### Engagement Manager / Project Leader / Principal

**Mission:** turn an ambiguous question into a workplan, a team, and a defensible answer — on time.

- Day: morning standup; reprioritise the workplan; review analyst output; client working session; expert call; evening slide review; firefighting.
- Owns: issue tree, workplan, weekly client update, storyline, quality bar.
- Pains: rework from juniors; inconsistent quality across workstreams; context switching; the partner's comments arriving late; no time to think.

### Consultant / Associate (roughly 2–5 years)

**Mission:** own one workstream end-to-end.

- Day: pull data; build the model or the benchmark; draft the section; talk to the client's mid-level managers; revise after review.
- Artifacts: analysis, chart, section draft, data request list, interview notes.
- Pains: messy client data; unclear asks; formatting; version control; having to redo work when the hypothesis changes.

### Business Analyst / Associate Consultant (0–2 years)

**Mission:** do the volume work accurately and fast.

- Day: 50+ sources to read; Excel cleaning; 2–3 expert calls; slide production; note-taking; midnight.
- Artifacts: source packs, spreadsheets, slide drafts, call notes, appendix.
- Pains: repetitive research; manual citation; copy-paste between tools; no time to understand the business; the work is judged on speed and error rate, not insight.

### Research / Knowledge Centre (shared service, not on the case)

**Mission:** answer research requests from case teams.

- Knows the databases: Capital IQ, FactSet, Bloomberg, PitchBook, Refinitiv/LSEG, Statista, IBISWorld, Euromonitor, Gartner, Forrester, CB Insights, Dealroom, AlphaSense, SEC EDGAR.
- Artifacts: source pack, market map, company profiles, precedent search.
- Pains: request volume; the same question asked by five teams; licensing restrictions on redistributing data; no record of what was answered before.

### Visual / Graphics / Document Production (shared service)

**Mission:** make the content firm-standard.

- Takes a rough slide and produces the house style: master, fonts, chart formats, print-ready PDF.
- Pains: deadline pile-up; rework when content changes; inconsistency; low status inside the firm.

### Knowledge Management

**Mission:** capture what the firm learned so it can be reused.

- Maintains precedent libraries, expert directories, reusable frameworks, case studies.
- Pains: capture happens after the team has moved on; low compliance; poor search; nobody trusts the archive.

### Business Development / Marketing

**Mission:** win the next engagement.

- Proposals, credentials decks, case studies, relationship tracking, events, RFP responses.
- Pains: every proposal starts nearly from scratch; CVs and case studies are stale; no reuse of past answers.

### Case Team Assistant / Executive Assistant

**Mission:** make the logistics invisible.

- Scheduling, travel, expenses, expert-call coordination, meeting rooms.
- Pains: calendar Tetris; last-minute changes; coordinating across time zones.

### Firm operations (finance, staffing, HR, IT, risk)

- Utilisation and staffing; billing and collections; conflicts checks; confidentiality and legal review; IT and data security.
- Pains: matching people to cases; conflict checks slow down selling; data security constrains everything.

## 2. The engagement lifecycle — the spine the tool must fit

| Phase | What happens | Who leads | Main artifacts | Bottleneck |
|---|---|---|---|---|
| 0. Origination | Relationship, RFP, proposal, scope, price, staffing | Partner | Proposal, SOW, credentials | Speed and reuse |
| 1. Kickoff | Hypotheses, issue tree, workplan, data requests, interviews booked | EM | Issue tree, workplan, data request list | Framing the question |
| 2. Research & data | Secondary research, expert calls, client data, surveys, benchmarks | Analyst + research centre | Source pack, call notes, cleaned data | Volume of sources; access to data |
| 3. Analysis | Market sizing, segmentation, competitor teardown, unit economics, pricing, cost, synergies | Consultant | Excel model, benchmark table, charts | Messy data; verification |
| 4. Synthesis | Insights, storyline, recommendations, risks | EM + partner | Storyline, "so-what" messages | Judgement |
| 5. Production | Deck, model, appendix, executive summary | Consultant + graphics | Native PPT, Excel | Formatting and rework |
| 6. Review | EM review, partner review, client review, 2–4 revision rounds | EM + partner | Commented drafts | Reviewer time |
| 7. Presentation | Board/management meeting, Q&A prep, follow-ups | Partner | Final deck, Q&A pack | Partner availability |
| 8. Handover | Roadmap, PMO, tracking (varies) | EM | Implementation plan | Client politics |
| 9. Close-out | Knowledge capture, case study, references, billing | EM / KM | Knowledge asset, case study | Nobody has time |

The important structural fact: **it is a relay race, not a single job.** Each role touches a different leg. A tool that helps the analyst does nothing for the partner; a tool that helps the partner may add work for the EM. The product has to be aimed at one leg.

## 3. Where the hours actually go (illustrative, to be replaced with real numbers)

| Role | Research / data | Analysis / model | Slides / format | Calls / notes | Review / rework | Thinking / judgement |
|---|---|---|---|---|---|---|
| Analyst | 30–40% | 20–25% | 20–25% | 10–15% | — | 5% |
| Consultant | 15–20% | 25–30% | 20–25% | 15% | 10% | 10% |
| EM | 5% | 10% | 10% | 20% | 30% | 25% |
| Partner | — | — | 5% | 30% | 20% | 45% (selling, judgement) |

These are estimates from how the work is structured, not measurements. The point of the first five conversations is to replace this table with real numbers. If the real table looks different, the product changes.

## 4. The artifacts — the only things a tool can actually produce

1. Issue tree / hypothesis tree
2. Workplan and staffing plan
3. Data request list
4. Source pack / research memo with citations
5. Expert call notes and synthesis
6. Excel model (market, unit economics, cost, synergies)
7. Benchmark table (client vs peers)
8. Native PowerPoint deck
9. Executive summary / board memo
10. Weekly client update
11. Proposal / SOW / credentials deck
12. Knowledge asset (case study, reusable framework)

Each artifact has a different buyer, accuracy bar, and reuse value. "The deck" is the most visible and the least defensible.

## 5. The four constraints that decide whether anything sells

1. **Confidentiality.** Client NDAs, PE data rooms, material non-public information. A tool that sends documents to a public API is dead on arrival at a serious firm or fund. Private deployment, zero retention, audit logs, and named data residency are entry requirements, not features.
2. **Accuracy.** The output goes into a boardroom. Every number must trace to a source; a single hallucinated figure ends the relationship. "Good enough" is not a market here.
3. **Format fidelity.** Firms are obsessive about templates, taxonomy, fonts, chart styles and how arguments are structured. Native, editable PowerPoint and Excel — not images, not PDFs.
4. **Review capacity.** The EM and partner are the bottleneck. A tool that produces more drafts faster can make their night worse. The product must reduce review load, not add to it. This is the most under-designed part of every "AI deck" startup.

And the commercial constraint underneath all four: **whose budget moves.** Strategy firms bill by time; a tool that cuts hours can cut their revenue unless they reprice. PE funds pay per deal and do not have that conflict. Corporate strategy teams have neither urgency nor budget.

## 6. Where a tool can actually bite (my read, before design)

| Work | Volume | Judgement needed | Verifiable | Defensible | Verdict |
|---|---|---|---|---|---|
| Research + source pack | High | Low | Yes (citations) | Low alone | Good wedge, weak moat |
| Data cleaning + model build | High | Medium | Yes (math) | Medium | Strong wedge |
| Benchmarking | Medium | Medium | Yes | **High** (proprietary data flywheel) | Best long-term asset |
| Slide production | High | Low | Partly | Low | Table stakes, not a product |
| Synthesis / storyline | Medium | High | Hard | High (firm style) | Highest value, hardest trust |
| Expert call scheduling / notes | Medium | Low | Yes | Medium | Legal/consent risk |
| Knowledge retrieval | Medium | Low | Yes | **High** (switching costs) | Undervalued, sticky |

## 7. What the pasted sample gets right, and what it gets wrong

**Right:** the leverage pyramid; the junior-heavy cost structure; selling a deliverable rather than a seat; the data flywheel; the need for a human QA layer; speed as a weapon.

**Wrong or risky:**

1. **It treats consulting as MBB deck-making.** That is 10–15% of the pool, and the buyers with the highest standards and the longest sales cycles.
2. **"80% of cost goes to junior talent"** is too high for many firms; leverage varies from ~1:2 at boutiques to ~1:8 at MBB, and implementation/tech consulting has a different mix entirely.
3. **$15k vs $250k is a 94% price cut.** The buyer is paying for accountability and brand, not pages. Undercutting by 90% signals that you do not understand the risk you are taking on, and it starts a price war you cannot win against firms that can bundle.
4. **"AI expert interviews"** collides with expert-network contracts and consent rules (GLG, AlphaSights, Third Bridge and Guidepoint restrict recording and transcription). This is a legal question before it is a product question.
5. **Human QA as "the wedge"** is a cost line and a liability shield, not a moat. The moat is the data and the firm's style memory.
6. **It ignores the firm's time-based business model.** Selling efficiency to a firm can shrink its revenue. That is the innovator's dilemma, and it is why boutiques and PE funds are better first buyers than MBB.
7. **It ignores confidentiality and deployment**, which is the actual gate for anything touching a PE data room.
8. **"Zero-touch 80%"** is a reasonable target, but the sample never says who is accountable when the 20% is wrong. That accountability is the product.

## 8. What this means before we design anything

The unit of the product is not "a consulting firm". It is a **deliverable module for a specific buyer**:

- **Buyer A — boutique strategy / PE-focused firms (5–100 consultants).** Same work, thinner margins, no internal tech, fast decisions, no innovator's dilemma about cannibalising a pyramid. They will pay per project.
- **Buyer B — PE funds.** Commercial due diligence and market mapping; high urgency, pay per deal; confidentiality is strict, and they may prefer to keep paying firms for the brand on the final call.
- **Buyer C — corporate strategy teams.** Slow, political, budget-constrained. Avoid first.

Before any design, three numbers from real people, per module: **hours per module, fully loaded cost per module, and what they would pay per module.** Without those, every architecture decision is a guess.

## 9. The one-line summary

Consulting is a relay race whose bottleneck is review; the tool must shorten one leg and reduce the reviewer's load, inside a private deployment, producing native artifacts — and the first buyer should be the firm that feels the pain and does not have a pyramid to protect.
