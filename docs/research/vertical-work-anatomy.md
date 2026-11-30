# Vertical work anatomy — what the job actually is

Purpose: decide which vertical is *workable* for a small team starting cold, by looking at the real work — steps, documents, systems, people, and the one step that resists automation.

Scope: the four verticals from the original thesis. The other twelve on the AI's list are pools, not workflows; the most digital of them (customer support, IT managed services) are crowded and unregulated, and the largest (logistics, consulting, staffing) are physical or relationship businesses with no cold-start entry. If you want one of those, say so and it gets its own page.

A note on provenance: the workflow descriptions below are standard industry processes, not quotes from the transcript. Verify them with practitioners — that is what the five conversations are for.

---

## 1. Medical billing / revenue cycle

### The work, step by step

1. **Registration and eligibility.** Patient demographics entered; insurance verified through an eligibility check (270/271 EDI transaction or payer portal); benefits, copay and deductible confirmed; prior authorisation obtained for codes that require it.
2. **Coding.** A certified coder assigns CPT/HCPCS procedure codes and ICD-10 diagnosis codes from the clinical note, plus modifiers. Coding accuracy determines whether the claim pays.
3. **Charge capture and scrubbing.** Charges entered into the practice-management (PM) system; the claim is scrubbed against payer rules (NCCI edits, bundling rules, timely-filing windows); corrected; submitted electronically (837P professional / 837I institutional) via a clearinghouse.
4. **Adjudication.** The payer processes the claim and returns an 835 remittance advice: paid, denied, or adjusted.
5. **Posting.** Payments and adjustments posted to patient accounts; denials and underpayments flagged.
6. **Denial management.** Each denial is categorised (eligibility, coding, medical necessity, timely filing, coordination of benefits, missing documentation). The worker either corrects and resubmits, appeals with supporting records, or writes it off. Every payer has its own deadline, form and portal.
7. **Patient responsibility and AR follow-up.** Statements, payment plans, collections; aged AR worked by phone and portal.

### Who does it, and in what systems

Billers, coders, AR specialists and denial specialists — at a provider, or (more often for small practices) at an independent billing company serving 5–50 provider clients. Each client brings its own PM system (Epic, athenahealth, eClinicalWorks, NextGen, AdvancedMD, Kareo/Tebra), its own clearinghouse (Availity, Waystar, Optum), and its own set of payer portals (every major payer plus regional BCBS plans and Medicare contractors).

**The heaviness fact:** there is no single integration. A billing company works across many PM systems and dozens of payer portals, often with MFA and no API. That is the real technical moat — and the real grind.

### Where the time goes

Eligibility and registration errors (the transcript claims 30–40% of denials originate here), coding, denial appeals, and phone calls to payers. The work is high-volume, repetitive and already measured: clean-claim rate, days in AR, denial rate, first-pass yield. That measurement is a gift — the customer already knows what "good" looks like.

### What AI can take today

Read remits and EOBs; classify denial reasons; draft appeal letters with supporting documentation; check claim status through portals; suggest coding corrections; run eligibility checks; chase AR.

### What resists

Payer portal access (no APIs, MFA, CAPTCHAs, frequent UI changes); payer-specific rules that live in PDFs and tribal knowledge; HIPAA and PHI handling; coding liability — systematic upcoding is fraud, so a wrong suggestion is not just an error, it is a compliance event; appeals that need clinical judgement or a provider signature.

### The single hardest step

Sustaining portal and PM access across many payers and many client systems, while keeping a clean audit trail. The model is not the hard part.

### A bounded v1

Denial appeals only, for one specialty and a defined payer set, working inside the billing company's existing PM system. You receive the denial list and the clinical documents; you produce a corrected claim or a ready-to-submit appeal. Price as a share of recovered dollars. No new system of record required.

### Heaviness: medium

Digital data, measurable dollars, reachable buyer, contingency pricing. Offset by integration sprawl, HIPAA, and coding liability. The lightest of the four for a cold start.

---

## 2. Insurance broking (commercial property & casualty)

### The work, step by step

1. **Prospecting and fact-finding.** Gather the client's exposures, schedules, loss runs, prior policies, financials.
2. **Submission.** Assemble the submission package (ACORD forms, loss runs, narratives) and send it to multiple carriers whose appetite matches the risk; track which markets have it.
3. **Quoting.** Receive quotes; compare premium, coverage, terms, exclusions; build a client-facing comparison; negotiate.
4. **Binding.** Bind coverage with the carrier, issue certificates of insurance, invoice, collect premium, pay the carrier.
5. **Servicing.** Mid-term endorsements, certificates, audits, claims advocacy, renewal preparation 60–90 days before expiry.

### Who does it, and in what systems

Producers (sales), account managers and account executives, assistants. Broker management systems (Applied Epic, Vertafore AMS360/Sagitta, EZLynx, HawkSoft), carrier portals, and — in practice — email. Submission platforms exist (Ivans in the US, PPL in London) but much of the market still runs on email and portals.

Revenue is commission, roughly 10–15% of premium (or fees). The transcript's figure: personnel is ~53% of revenue, operating expenses ~72%, leaving ~28% margin. Most of that labour is document handling.

### What AI can take today

Read submissions and loss runs; populate ACORD forms; match a risk against carrier appetite; summarise and compare quotes; draft client correspondence; chase renewals and missing documents.

### What resists

Carrier appetite is tacit and changes; binding requires a licence and carrier appointments; errors and omissions (E&O) liability is personal to the broker; the workflow is relationship-driven and the trust is in the person, not the tool; small-commercial business is moving onto direct digital platforms (Hiscox, Next and similar), which removes the low-value work — the remaining work is precisely the part that needs judgement.

### The single hardest step

Getting a broker to let you touch a live account. The technology fit is good; the distribution is the wall. An outsider cannot cold-call their way in, and a licence is needed before you can bind anything.

### A bounded v1

Submission intake and quote comparison for one line (e.g. small-commercial cyber or workers' comp), sold to brokers as an assistant that never binds. Sit behind the broker, not in front of the client.

### Heaviness: high for a cold-start team

Genuinely document-heavy and a good AI fit, but the buyer is relationship-gated and the licence/liability structure is serious. Workable only with an industry way-in.

---

## 3. Accounting — two different businesses

Do not treat "accounting and audit" as one vertical. They have different buyers, economics and automation ceilings.

### 3a. Bookkeeping, AP/AR and month-end close

**The work:** invoice capture and coding; bill approval and payment; bank and credit-card reconciliation; journal entries; accruals and prepayments; month-end close checklist; management reporting; sales-tax filings (in some firms).

**Systems:** QuickBooks Online, Xero, NetSuite, Sage Intacct; Bill.com, Ramp, Brex; plus email and spreadsheets. Buyers: SMB owners, or accounting firms and outsourced-accounting providers serving them.

**What AI can take:** document extraction, coding suggestions, reconciliation matching, variance commentary, close-task orchestration.

**What resists:** messy source documents, edge-case treatment decisions, client-specific conventions, and the fact that incumbents bundle the workflow into software the client already pays for.

**The single hardest step:** pricing. This is a crowded, price-sensitive market with low ACV; the work is easy to demo and hard to defend.

**Bounded v1:** month-end close for one vertical (e-commerce sellers, agencies, nonprofits) sold to accounting firms, not end clients.

**Heaviness: low technically, brutal commercially.** Easy to build, hard to make defensible.

### 3b. Audit and assurance

**The work:** engagement planning and risk assessment; understanding the entity and its controls; testing controls; substantive testing (samples, confirmations, cut-off, inventory observation); collecting and indexing evidence in workpapers; review; partner sign-off; reporting under auditing standards.

**Systems:** firm audit tools (CaseWare, CCH, Thomson Reuters), client ERPs, and spreadsheets. Buyer: audit partners.

**What AI can take:** document tie-outs, workpaper drafting, sample selection support, analytics on full populations, drafting findings.

**What resists:** professional scepticism and judgement, standards and documentation requirements, sampling and evidence rules, and liability that attaches to the signing CPA. The transcript's own automation ceiling for audit/compliance is 25–35%, and that number is at least directionally right.

**The single hardest step:** the signature. A machine can prepare; it cannot sign. That caps the outcome you can sell and adds a licensed gatekeeper to every deal.

**Heaviness: highest of the eight sub-verticals.** Regulated, slow, liability-heavy, low automation ceiling.

---

## 4. Claims adjusting (property & casualty)

### The work, step by step

1. **First notice of loss (FNOL).** Intake by phone, portal or email; capture policy and loss details; set initial reserves; assign.
2. **Coverage verification.** Read the policy, endorsements and exclusions; confirm coverage, deductible and limits.
3. **Investigation.** Statements, photos, police and fire reports, medical records, experts. Auto: damage estimation via CCC, Mitchell or Audatex. Property: field inspection, contractor scopes, Xactimate estimates.
4. **Liability determination.** Comparative negligence, subrogation potential, fraud indicators.
5. **Reserving.** Set and revise case reserves.
6. **Settlement.** Negotiate with the claimant or their attorney; issue payment; close the claim.
7. **Specialty tracks.** Catastrophe surge, litigated claims, fraud referral, salvage and subrogation recovery.

### Who does it, and in what systems

Staff adjusters at carriers, independent adjusters, and third-party administrators (TPAs — Sedgwick, Crawford, Gallagher Bassett and many mid-size firms). Carrier systems are Guidewire ClaimCenter and Duck Creek; estimating uses CCC/Mitchell/Audatex/Xactimate. Adjusters are licensed by state; TPAs are licensed or registered.

### What AI can take today

FNOL intake and summarisation; extracting facts from police reports, medical bills and correspondence; checking coverage against policy language; reviewing estimates; recommending reserves; drafting letters; flagging fraud indicators.

### What resists

Physical inspection; negotiation; liability judgement; catastrophe surges; licensed adjuster authority; carrier procurement cycles; and the incumbent claim systems, which are large, customised and slow to integrate.

### The single hardest step

The physical world and the carrier's procurement. Half the job happens at a damaged property or in a negotiation, and the buyer is a slow-moving regulated institution.

### A bounded v1

FNOL plus document intake and coverage summary for one mid-size TPA or MGA, explicitly not doing field work or settlement. Sold as a capacity multiplier during surge.

### Heaviness: high

Most regulated, most physical, longest sales cycle. Only workable with an industry way-in (a TPA or MGA partner).

---

## Comparison

| | Data digital | Outcome measurable | Buyer reachable cold | Licence / liability | Integration burden | Tech difficulty | GTM difficulty | Cold-start verdict |
|---|---|---|---|---|---|---|---|---|
| **Billing denials** | High | Yes — dollars recovered | Yes — billing companies | Medium (HIPAA, coding) | High — PM systems + portals | Medium | Low–medium | **Best** |
| **Bookkeeping / close** | High | Yes | Medium | Low–medium | Low — QBO/Xero | Low | Medium — crowded, low price | Easy, undefensible |
| **Insurance broking** | High | Yes — policy bound | No — relationships | High — licence to bind | Medium | Medium | High | Good tech, bad door |
| **Audit** | Medium | Yes | No | High — CPA sign-off | Medium | High — judgement | High | Worst fit |
| **Claims adjusting** | Medium | Yes — claim closed | No — carriers/TPAs | High — adjuster licence | High — Guidewire/Duck Creek | Medium–high | High | Needs a way-in |

## The rule this produces

Choose the vertical where the **buyer is reachable without an introduction** and the **outcome is already measured in dollars**. That is billing denials. Everything else is better work to do once you already have a customer, a reference and a licence — not before.
