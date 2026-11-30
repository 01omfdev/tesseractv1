# 0001 - Inference route (P0-01, D1)

Status: ACCEPTED - founder decision
Owner: founder
Blocks: P2 narrative and VLM paths, P5-04/P5-05, B-S3, P1-04 quote grounding
Date opened: 2026-11-22
Date accepted: 2026-11-24

## Decision

Founder decision 2026-11-24: local vLLM for client documents; vendor clouds not approved for client data.

The route is enforced in code, not only recorded here: `src/cddw/governance/inference.py`
refuses `azure_openai`, `bedrock` and `vertex` with "not approved by P0-01", refuses a
model endpoint that is not plain http on 127.0.0.1 or a private RFC1918/ULA address,
and builds the zero-retention request posture (`P5-04`, `P5-05`). Non-client workloads
remain as the memo describes; no hyperscaler client exists and none is approved.

## The binding constraint

Client documents cannot be uploaded to a vendor cloud.

This is the founder's constraint, not a preference to be traded against model
quality. A route fails if a client page, table crop, quote, embedded text or a
derived representation of it reaches an endpoint operated by a vendor outside the
firm's control. That includes a hyperscaler service running in the firm's own
subscription or tenant: the infrastructure is still operated by the vendor, so the
memo treats "in-tenant" as a vendor cloud unless the founder explicitly restates
the constraint to allow it.

Non-client data is different: public filings, synthetic evaluation data and
drafting text that contains no client content may use a route the firm permits
for that data. The constraint is about client documents, not about every byte the
tool processes.

## The four routes

| Route | Where data is processed and retained | What the firm must provide | Hardware and ops burden | Client-document fit under the constraint | Cost shape |
|---|---|---|---|---|---|
| Azure OpenAI in-tenant | Azure OpenAI resource in the firm's Azure subscription and chosen region. Prompts and completions are processed by the Azure OpenAI service; no training on customer data and zero retention are contractual settings (abuse-monitoring opt-out) that must be confirmed in the agreement, not assumed. | Azure tenant and subscription, an approved region, model quota, private networking (Private Link/VNet), identity, logging and cost controls. | Managed models: no GPU fleet to run, but cloud IAM, networking, quota, model-version lifecycle and regional model availability are the firm's to manage. | Fails the literal constraint for client documents: Microsoft operates the cloud. Survives for public filings and drafting only if the firm approves Azure for that data. | Per-token input/output pricing or provisioned throughput; no hardware capex; possible contract minimums. Actual rate TBD in a pilot. |
| AWS Bedrock | Bedrock in the firm's AWS account and region. Prompts are not used to train base models; zero retention must be confirmed per model and feature, because some Bedrock features persist data. Cross-region inference, if enabled, moves data to another region. | AWS account, region, model access approval, VPC endpoints/PrivateLink, IAM, KMS and quotas. | Managed models: no GPU fleet, but model access per region, guardrails, version pinning and quota management are the firm's to manage. | Fails the literal constraint for client documents: AWS operates the cloud. Survives for public filings and drafting only if the firm approves AWS for that data. | On-demand per-token pricing or provisioned throughput; no hardware capex; egress and cross-region transfer. Actual rate TBD in a pilot. |
| Google Vertex | Vertex in the firm's GCP project and region. Customer data is not used to train foundation models by default; zero retention must be configured and confirmed per feature, because logging and grounding features can retain data. Global versus regional endpoints must be checked per model. | GCP project, region, model access, VPC Service Controls or Private Service Connect, IAM and quotas. | Managed models: no GPU fleet, but regional availability, quota, model lifecycle and network controls are the firm's to manage. | Fails the literal constraint for client documents: Google operates the cloud. Survives for public filings and drafting only if the firm approves GCP for that data. | Per-token or per-character pricing or provisioned throughput; no hardware capex; egress. Actual rate TBD in a pilot. |
| Local vLLM | A firm-owned or firm-controlled GPU server or on-prem cluster. No external inference call, so retention is whatever the firm's own logging and storage do. Model weights and their licences are part of what the firm accepts. | GPU capacity sized for the chosen model and throughput, OS and container runtime, model weights with an acceptable licence, power, cooling, rack space, patching, monitoring and backup. | Highest: GPU capacity planning, serving-stack upgrades, model updates, availability and security patching are the firm's. No vendor SLA unless the firm buys one. | Survives outright. It is the only one of the four that does under the literal constraint. | Capex or reserved GPU-hours plus operations staff; no per-token fee; idle capacity is still paid for. Capacity and total cost TBD after a model and throughput target are chosen. |

## What survives, what is limited, what fails

- Survives outright: **local vLLM**. The client document never leaves hardware the
  firm controls.
- Survives only for non-client data (public filings, synthetic evaluation,
  drafting): **Azure OpenAI in-tenant, AWS Bedrock, Google Vertex**. Each is a
  vendor cloud; using one for client documents needs the founder to restate the
  constraint, not an engineering workaround.
- Fails: any public or shared endpoint of the three hyperscaler services, for
  client or non-client data where the firm forbids the vendor; and any pipeline
  that keeps the LLM local but sends client pages to an external OCR, embedding
  or reranking API. The boundary covers every outbound call that sees the
  document, not just the model call.

No route is rejected for every workload: the three hyperscalers remain usable for
public filings and drafting if the firm approves the cloud. They fail the
constraint for client documents.

## Recommendation (recommendation only - founder to sign)

If the constraint is literal for every client document, **local vLLM is the only
route that qualifies for client-document paths**. The memo recommends making it
the required route for those paths and not building a hyperscaler client for
them. A hyperscaler route should be added only after the founder either approves
a named cloud for client data or narrows the route to non-client workloads.

The tradeoff is explicit: local vLLM moves spend from per-token fees to GPU
capacity and operations, and the achievable model quality and throughput on the
firm's hardware must be measured before committing. A hyperscaler route is
cheaper to operate and likely stronger on narrative quality, but under the
literal constraint it cannot see a client document.

This was a recommendation only; the founder signed the route on 2026-11-24 (see
Decision). The memo itself does not select one.

## Questions the founder must answer to close D1

1. Is the constraint literal for every client document, or does a dedicated
   deployment inside a named cloud the firm already controls count as inside the
   boundary?
2. If local: what GPU capacity and model size are acceptable, and who operates
   and patches the server?
3. If a hyperscaler: which cloud is already approved, and does the contract
   provide no training and zero retention in writing?
4. Which workloads are non-client (public filings, synthetic evaluation,
   drafting) and may use a different route from client documents?
5. Is a second route for non-client data worth the extra client code and test
   surface, or should v1 use one route for everything?

## What this memo does not decide

It does not pick a GPU capacity, model size or operator (the founder's questions
below 2 remain open), and it does not approve a hyperscaler route for any client
data. The decision above closes P0-01; P5-04/P5-05 are implemented against the
accepted route, and P1-04 quote grounding is unblocked as a build item without
being implemented here. B-S3 keeps its own status in the questionnaire.
