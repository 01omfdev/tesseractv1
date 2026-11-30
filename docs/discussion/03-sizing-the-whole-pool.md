# 03 — Sizing the whole pool

> Verbatim slice of `_source-transcript.txt`, lines 237–313 of 804. The “16 verticals” table, the capturable-revenue formula, and the $70–140B answer.
>
> User turns are speech-to-text transcriptions of voice notes (noise preserved). Assistant turns include internal reasoning traces and tool-use logs where the export contained them. Nothing is edited.

---

Um, so. You, you just talk about insurance, insurance, insurance. What the fuck is like I don't think to use the kind of a big trillion company. 6 billion market for. I think first what you I think what you first what you like you you will list on all of the industries and sectors which are subset of the 16 and all use market 6000 I said 6 trillion market use market it's a kind of type of Erode lot of but lots of type of mirrors but you will lots of types of errors so you will you will need to be precise about it so and give to me what are the their valuations and use market cap and out of this that particular market cap how much we could effectively be able to have the cap hold like I don't think so we would be able to activate and create value all over the industry in fact what we can do is subset of those particular industries and again the subset of those industries and how much like you know in order to how much we they need our thing like they need our AI right
The user wants a bottom-up, precise breakdown of the $6T vertical AI services market, covering the 16 sectors and their subsets, with valuations and effective capturable market caps. They want numbers and percentages, and they're frustrated with the previous insurance-focused answer. I need to search for the Sequoia 16-sector list, individual sector service TAMs, and the effective capturable portion. I'll start with parallel searches.

Found 69 web pages
The search results for the Sequoia list and sector TAMs are mixed. I have some data for IT services, legal services, RCM, claims adjusting, and insurance brokering. I still need data for other sectors like customer service, logistics, compliance, HR, consulting, staffing, procurement/supply chain, marketing, education, etc. I'll open some of the results to get more details.

Read 4 pages
Service as a Software
Services Are the New Software — AI Is Consuming the Services Industry | Enersys | Enersys Insights
Vertical AI Is Eating Horizontal SaaS: Defensible Startup Strategy 2026
Sell the outcome, not the AI tool: Why Pear is betting on AI-Native Services - Pear VC
The Enersys article lists several sectors with approximate market sizes: Management Consulting ($300–400B), Recruiting/Staffing ($200B+), Procurement/Supply Chain ($200B+), Insurance Brokerage ($140–200B), IT Services ($100B+), Accounting and Audit ($50–80B), Healthcare Billing ($50–80B), Claims Adjustment ($50–80B), Tax Advisory ($30–35B), Transactional Legal Services ($20–25B). That's 10 sectors, not 16. The Sequoia 16-sector list might include additional ones like customer service, logistics, compliance, healthcare admin, etc. I need to find the full list of 16. I'll search for that.

Found 63 web pages
I have a good amount of data now. The user wants a precise breakdown of the 16 sectors, their valuations, and the effective capturable portion. I'll structure the answer by first clarifying the $6T framing and the 1:6 ratio. Then I'll list the sectors with their approximate service TAMs, based on the sources I found. I'll then explain the effective capture formula: TAM × automation ceiling × take-rate × adoption factor. I'll provide a table with estimates for each sector, and then conclude with percentages. I need to be careful to distinguish between the total service TAM and the capturable revenue. I'll cite the Enersys article for the sector list and sizes, the SignalFire reference for the $6T, and other sources for specific sector data.

You're right to push back—I was sloppy. Let's strip out the "insurance-only" framing and do this properly: the $6T is a services spend pool, not a capturable market cap, and it's composed of distinct verticals that each need to be sized, then subset again by what is actually automatable and sellable as an outcome.

First, the precision you're asking for
The $6T figure comes from a single ratio: **for every $1 spent on software, roughly $6 is spent on the humans who do the work that software supports**. The software market is ~$600B; the labor/services pool it sits inside is ~$6T. That is a **total labor spend pool**, not a market cap, not revenue, and not "AI TAM." SignalFire frames it as a **$6T annual services market, 10x larger than the ~$600B market cap of all cloud software combined**.

So the correct question is not "how big is the $6T." It is: **which subsets of that $6T are structurally exposed to an autopilot, and what fraction of each subset converts into capturable revenue.**

The verticals inside the pool, with their service-spend TAMs
Sequoia and the surrounding ecosystem consistently name the same core verticals. Here are the sizes that are actually cited, not inflated:

Vertical	Service-spend TAM (annual)	What the spend actually is
Management consulting	$300–400B	Project delivery, analysis, slide-building, research
Recruiting / staffing	$200B+	Sourcing, screening, coordination, placement
Procurement / supply chain	$200B+	Sourcing, vendor management, purchase-order processing
Insurance brokerage	$140–200B	Submission intake, quote comparison, binding, renewals
IT managed services	$100B+	Helpdesk, sysadmin, ticket resolution, monitoring
Accounting & audit	$50–80B (outsourced)	Bookkeeping, AP/AR, reconciliations, audit prep
Healthcare billing / RCM	$50–80B (outsourced)	Coding, claim submission, denial appeals, follow-up
Claims adjusting	$50–80B	Intake, damage estimation, settlement, fraud flagging
Payroll & compliance	$50–70B	Payroll processing, tax filing, regulatory reporting
Legal (transactional)	$20–25B	NDA drafting, contract review, diligence
Tax advisory	$30–35B	Return preparation, planning, filing
Customer support	**$50–95B** (outsourced portion ~$78B)	Tier-1/2 tickets, chat, email, voice
Logistics services	$1.38T** (broad); **$1.06T in 3PL/4PL	Freight coordination, warehousing ops, last-mile dispatch
HR professional services	$98B (professional services only)	Benefits admin, RPO, payroll support
Sources for these ranges: the Enersys/Sequoia breakdown gives consulting, staffing, procurement, insurance, IT, accounting, billing, claims, tax advisory, and transactional legal. The RCM market is cited at $80.31B in 2025** for healthcare RCM specifically. Customer support's outsourced services portion is **$77.6B in 2025. Logistics services is $1.38T in 2025** for the broad services market, with 3PL/4PL at **$1.06T. HR professional services is $98.67B in 2025.

The critical distinction: logistics at $1.38T and consulting at $300–400B are enormous service pools, but they are also the least automatable end-to-end because they are judgment-heavy, relationship-driven, and exception-dense. Insurance billing and claims adjusting are smaller pools but far more rules-based, which is why they are cited first in the autopilot thesis.

The subset logic: TAM → SAM → capturable revenue
A $6T pool does **not** convert into a $6T market cap. The effective capturable revenue is:

Capturable revenue = Service TAM × automation ceiling × take-rate × adoption factor

Here is what that produces, vertical by vertical, using the automation ceilings and pricing logic from the data:

Vertical	Service TAM	Automation ceiling (mature)	Realistic take-rate on replaced labor	Effective capturable revenue at scale
Healthcare billing / RCM	~$80B	60–70% STP achievable; 90% of denials preventable	20–30% of replaced spend	$10–17B
Claims adjusting	~$50–80B	50–60% touchless for standard auto; complex losses stay human	20–25%	$6–12B
Accounting & audit	~$50–80B	55–65% weighted average (data entry 85–90%, audit/compliance 25–35%)	20–25%	$6–12B
Insurance brokerage	~$140–200B	40–50% for mid-market commercial; small-premium higher	15–20%	$8–20B
IT managed services	~$100B+	50–60% for L1/L2 tickets; L3 stays human	20–25%	$10–15B
Customer support (outsourced)	~$78B	60–70% for tier-1; escalation stays human	20–30%	$9–16B
Transactional legal	~$20–25B	40–50% for NDAs/diligence first-pass	15–20%	$1.5–2.5B
Payroll & compliance	~$50–70B	50–60% processing; regulatory judgment stays	15–20%	$4–8B
Tax advisory	~$30–35B	40–50% return prep; planning stays	15–20%	$2–3.5B
Recruiting / staffing	~$200B+	30–40% sourcing/screening; closing stays human	10–15%	$6–12B
Procurement / supply chain	~$200B+	30–40% PO processing; supplier strategy stays	10–15%	$6–12B
Management consulting	~$300–400B	20–30% research/analysis; judgment/relationship stays	5–10%	$3–12B
The effective capturable revenue across these verticals lands roughly in the $70–140B range**—**~1.2–2.3% of the $6T pool. That is the number that matters. The $6T is the budget being competed for; the capturable revenue is a low-single-digit percentage of that budget at mature adoption, because (a) automation ceilings cap how much labor is actually removed, (b) take-rates are a fraction of replaced spend, and (c) adoption is slow—only 14% of specialty underwriting has deployed agentic AI, only 32% of adjusters use AI daily, and only 7% of CFOs report strong AI impact despite 60% piloting.

The percentage conclusion you asked for
How much potential is actually here:

The $6T service-spend pool** is real, but the **capturable revenue is ~1.2–2.3% of it** at scale—**$70–140B in aggregate revenue, not market cap.

The market cap on top of that revenue depends on gross margin and operating leverage: at 50–60% gross margins and 20–30% operating margins (the realistic band for AI-native services, not 80% SaaS margins), a **$70–140B revenue pool** supports a **$350B–$1.4T market cap** across the category at 5–10x revenue—still substantial, but nowhere near "the entire $6T."

The differentiation factor that moves the percentage is not model quality. It is exception-compression rate: the winners are the ones that push human-review ratios from 1:1 toward 1:500–800, hold material error rates below 3%, and carry the regulatory wrapper (licenses, MGA/CPA/claims authority) that lets them price on outcomes rather than seats. The startups that stall are the ones that hit 20–30% exception rates and never escape tech-enabled-services economics.

Bottom line in one line: the $6T is a **labor budget**, not a market cap; the capturable slice is **~1–2% of it in revenue**, concentrated in the **most rules-based, most outsourced, most labor-short subsets**—healthcare billing, claims, accounting, IT managed services, and outsourced support—and the percentage that separates a $10B company from a $100M services firm is the exception rate, not the TAM slide.
