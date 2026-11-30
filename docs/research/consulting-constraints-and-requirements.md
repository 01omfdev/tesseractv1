# Constraints and requirements — what decides whether a tool can be sold

Companion to [consulting-workflow.md](consulting-workflow.md) and [consulting-segments-workflow.md](consulting-segments-workflow.md). Those describe the work. This one describes the walls around the work: what data each segment touches, what can never leave the client's boundary, who approves, how long approval takes, and what that forces us to build.

The pasted sample conversation says "zero hallucinations" and "human QA". Both are true and both are the easy half. The hard half is below.

## 0. The short version

1. The rule is not "no AI". It is **no client data outside the client's approved boundary**. Firms already run Microsoft 365, Azure and internal Copilot tenants. A public multi-tenant model endpoint that may train on the data is what is banned.
2. **Security review is the real sales cycle.** The demo takes a week; the review takes one to six months. Plan for it as CAC, not as an afterthought.
3. **The constraint is the moat.** Generic "AI deck" startups cannot pass a serious review. A product built for single-tenant deployment from day one can.
4. **Sequence the wedge around the boundary.** Start with work that uses only public sources (no client data, lighter review), then expand into the data room once trust and deployment are proven.
5. **The buyer's economics matter as much as their security.** Strategy firms bill by the hour; PE funds pay per deal. The same tool is a threat to one and a gift to the other.

## 1. The data problem, stated precisely

"They can't upload client data to the cloud" is directionally right and imprecise in a way that changes the product. Four boundaries are stacked on top of each other:

### 1.1 Contractual
- Engagement letters and NDAs with the client.
- Client master service agreements that require **approval of subcontractors and sub-processors**, and often prohibit offshore processing or specify where data may be stored.
- Data-room terms (Datasite, Intralinks) that may forbid download, require watermarking, and log every view.
- Expert-network contracts (GLG, AlphaSights, Third Bridge, Guidepoint) that restrict recording, transcription and onward sharing of call content.
- Licensed market-data terms (Capital IQ, FactSet, Bloomberg, PitchBook) that prohibit redistribution and sometimes prohibit ingestion into a model that could reproduce the data.

### 1.2 Regulatory
- GDPR / UK GDPR for personal data, including employee data in org work.
- Sector rules: MNPI and market-abuse rules in deals and listed-company strategy; financial-services conduct rules in risk work; HIPAA where healthcare clients are involved; public-sector data-sovereignty rules and security clearances.
- Works councils in parts of Europe for anything touching employee monitoring or org data.

### 1.3 Security
- The firm's or fund's own information-security policy: approved-tools list, DLP, CASB, egress controls, endpoint management.
- Requirements passed down from **their** clients: many enterprise clients now audit their consultants' tooling.
- Data residency, retention limits, audit logging, incident response, breach notification.

### 1.4 Commercial
- Whatever the buyer's procurement threshold is: a partner can often approve a $25–100k pilot without IT; anything larger goes through procurement and security.
- The buyer's risk appetite: a mistake in a board deck is a career event for the partner, so "we'll fix it later" is not available.

The practical consequence: **the product must be deployable inside the client's boundary** — their Azure/AWS/GCP tenant, their VPC, or on-prem — with the model call also staying inside that boundary (Azure OpenAI in-tenant, Bedrock in-account, or open weights on their hardware). "We use a public API" ends the conversation at any serious firm.

## 2. Per-segment constraints

| Segment | Data touched | Sensitivity | Regime | Where it can live | Who approves | Realistic sales gate |
|---|---|---|---|---|---|---|
| **Strategy** | Client financials, internal docs, board materials, expert-call notes, licensed market data | Very high; MNPI possible | NDA, market-abuse rules, licensed-data terms | Client tenant or private cloud; public LLM endpoints usually blocked | Partner + client IT/legal | 1–4 months |
| **Operations** | ERP extracts, plant/MES data, employee data, union agreements, safety data | High; PII and safety | GDPR, works councils, sector safety rules | Client network; some segments air-gapped | Client IT + site leadership | 2–6 months |
| **Deal advisory** | Data room (financials, customer lists, contracts), expert calls, MNPI | Extreme | NDA, MNPI, data-room terms | Inside the data-room boundary or the fund's tenant; no-download modes | Deal team + fund CISO | 2–6 months, per deal |
| **Technology** | Production systems, credentials, configs, PII | High | Client security policy, change control | Client cloud tenant, least privilege | CIO/CISO | 3–9 months |
| **Risk / regulatory** | Regulated records, PII, financial-crime data, regulator correspondence | Very high | Sector regulation, GDPR, retention rules | Client tenant or on-prem; audit logs mandatory | CRO/CCO + legal | 3–12 months |
| **People / org** | Employee data, compensation, survey responses | High; special category possible | GDPR, works councils | Client tenant; anonymisation required | CHRO + works council | 2–6 months |
| **Public sector** | Citizen data, procurement documents | High | Data sovereignty, clearance, FedRAMP/IL equivalents | Government cloud or on-prem | Procurement + security | 6–18 months |

### Notes by segment

- **Strategy:** the licensed databases are a hidden trap. Feeding Capital IQ or Bloomberg content into a model can breach the licence even when the client data is fine. The tool has to distinguish "retrieved public filing" from "licensed database extract".
- **Deal advisory:** the data room is the most controlled environment in the industry. Some rooms forbid download entirely; the work happens through a browser session with watermarks. A tool that scrapes a VDR is not a product, it is a lawsuit.
- **Operations:** much of the value is on site and in the client's network. Cloud-only products fit the diagnostic end, not the rollout.
- **Technology:** the buyer's security bar is the highest, but they also have the most mature cloud infrastructure — single-tenant deployment is normal to them.
- **Risk:** audit defensibility means every output needs a traceable evidence chain, not just an answer.
- **People/org:** employee data triggers consultation obligations that no AI tool can shortcut.
- **Public sector:** procurement is the product. A brilliant tool that is not on the framework does not get bought.

## 3. The security-review gate

What a serious buyer will ask, roughly in order:

1. Where does the data live, and can it stay in our tenant/region?
2. Do you train on our data? (The answer must be no, contractually and technically.)
3. Which sub-processors and model providers do you use? Can we approve each one?
4. SSO/SAML, SCIM, role-based access, audit logs — yes or no?
5. SOC 2 Type II, ISO 27001, pen-test report — current or roadmap with dates?
6. DPA, cyber-insurance certificate, incident-response plan, breach-notification SLA.
7. Retention: how long is data kept, and can we set it to zero?
8. Can you deploy in our cloud account, and who operates it?
9. How do you prevent hallucinations, and what is the human-review step?
10. What happens if the tool is wrong and it reaches a client?

Timeline: 1–6 months for a consulting firm or fund; longer for regulated and public-sector buyers. Cost: SOC 2 Type II alone is typically 6–12 months and tens of thousands of dollars with an auditor. This is the real barrier to entry — and the reason a compliance-first product is defensible.

## 4. The accuracy and liability gate

- The output goes into a boardroom or an investment committee. One invented number ends the relationship.
- Every figure must trace to a source document, page and cell. "The model said so" is not acceptable.
- The firm carries errors-and-omissions liability; expect to be asked for indemnities, insurance, and a human sign-off step.
- The human reviewer is not a nice-to-have: they are the accountable party. The product's job is to make their review fast and complete, not to remove them.
- Evaluation must be continuous: a golden set per firm, per segment, per artifact type, with regression tests on every change.

## 5. The commercial gate

- **Time-based billing.** A strategy firm earns by the hour. A tool that removes analyst hours removes revenue unless the firm reprices or redeploys the capacity. That is the innovator's dilemma, and it is why the first buyer should be a PE fund (pays per deal) or a boutique under margin pressure, not an MBB partner defending a pyramid.
- **Utilisation targets.** Junior staff need billable hours. A tool that makes them 3x faster can create a staffing problem before it creates a budget line.
- **Procurement thresholds.** Partners can often sign a pilot under a discretionary limit. Design the first contract to fit under it.
- **Budget owner.** In a fund, the deal team; in a firm, the practice leader; in a corporate, the strategy head. Each has a different approval path.
- **Build-vs-buy.** MBB and Big 4 are building internal tools on Azure OpenAI. A startup must be better than the internal build, or target the firms that cannot build it.

## 6. What this forces us to build

Product requirements that follow directly from the constraints:

| Requirement | Why |
|---|---|
| Single-tenant deployment in the client's cloud or on-prem | The only way past the boundary |
| Model-agnostic: Azure OpenAI, Bedrock, open weights | Buyers have approved providers; public APIs are blocked |
| No training on client data; zero-retention mode | Contractual and regulatory |
| Full provenance: every number to source, page, cell | Boardroom accuracy |
| Native PPTX and XLSX output, firm templates | The deliverable is an Office file, not a PDF |
| SharePoint / OneDrive / Teams / Outlook integration inside the tenant | That is where the documents and the review live |
| Read-only data-room connectors that respect permissions and watermarks | No scraping; no download bypass |
| Human review interface with comments, approvals, audit trail | The reviewer is accountable; make them fast |
| RBAC, SSO/SCIM, audit logs, retention controls | Security review |
| SOC 2 Type II and ISO 27001 roadmap | Procurement table stakes |
| Evaluation harness with per-firm golden sets | Accuracy claims must be provable |
| Clear handling of licensed data vs public filings | Avoid licence breach |

## 7. Deployment options and trade-offs

| Option | Buyer acceptance | Our cost | Speed to sell | Notes |
|---|---|---|---|---|
| Public multi-tenant SaaS | Low for serious firms | Lowest | Fastest demo, slowest approval | Only viable for public-source work initially |
| Single-tenant in client cloud | High | Medium | 1–4 months | Best balance; the buyer operates it |
| On-prem / air-gapped | Highest for ops, risk, public sector | Highest | 3–12 months | Needed for some segments, not all |
| Hybrid: public research + private workspace | Medium | Medium | Fastest real sale | The sequencing wedge below |

## 8. What this means for the wedge

The constraint creates a natural two-step sequence:

1. **Land with a public-source deliverable.** Market and competitor packs, public filings, news, published reports — no client data, no data room. Security review is lighter, the sale is faster, and the output is immediately useful in a deal. This proves accuracy and speed without touching the boundary.
2. **Expand into the private data room** once the client trusts the output and a single-tenant deployment is in place. That is where the larger fee and the data flywheel live.

This is also why the buyer choice matters: a PE fund can approve step one in days and step two after one security review. A strategy firm may not have a budget line for either until the model is rethought.

## 9. The checklist we must answer before selling

- Where does inference run, and can it run inside the buyer's tenant?
- Which model providers are used, and can the buyer approve or replace them?
- Is client data ever used for training? (Answer: no, technically and contractually.)
- What is retained, where, and for how long?
- How does a number in the output trace back to a source?
- What is the human-review step, and who signs?
- Can the output be a native, editable PowerPoint and Excel file in the firm's template?
- What security certifications exist, and what is the dated roadmap?
- Who operates the deployment, and who is on call when it breaks?
- What does the pilot cost, and does it fit under a partner's discretionary threshold?

## 10. What would make this fail

- **Security review outlasts runway.** If each enterprise sale needs six months and a SOC 2, the company dies before the second customer.
- **The buyer can build it internally.** If the product is a thin wrapper, the firm's own Azure OpenAI team replaces it.
- **The firm's economics reject it.** If the buyer is a time-based firm with no mandate to reprice, the tool saves hours nobody wants saved.
- **Accuracy is demo-grade, not boardroom-grade.** One bad number in one deck kills the reference.
- **The data boundary is ignored.** A public-API product cannot sell into the segment at all.
- **The licensed-data trap.** Ingesting Capital IQ or expert-call content breaches terms even when client data is handled correctly.

## 11. The one-line summary

The product is not an AI that writes decks. It is a **private, source-linked, Office-native analysis workspace that lives inside the buyer's boundary and makes a partner's review fast** — and the constraint that makes it hard to build is exactly what keeps the generic competition out.

## 12. Questions to add to the first five buyer calls

Ask these alongside the workflow questions:

1. Which AI tools are approved today, and which are banned?
2. Who runs security review, and how long did the last vendor take?
3. Can a vendor deploy inside your Azure/AWS tenant, or must it be on-prem?
4. What data can never leave the boundary — client docs, expert-call notes, licensed databases?
5. What would you need to see to approve a pilot, and who signs it?
6. Has your own client ever audited your tooling?
7. What did your last internal AI build attempt do, and why did it stop?
