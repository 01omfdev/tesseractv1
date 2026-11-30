# P5-15 security questionnaire report

Generated from `docs/security/questionnaire.md` by `scripts/p5_questionnaire.py`;
do not edit by hand.

| Status | Rows |
|---|---:|
| covered | 1 |
| partial | 8 |
| missing | 10 |
| **total** | **19** |

| Question | Status | Evidence |
|---|---|---|
| B-S1 - Single tenancy: is one deployment per firm enforced? | missing | Not yet |
| B-S2 - Is egress allowlisted at the network layer, with the application unable to widen it? | missing | Not yet |
| B-S3 - Are model routes Azure OpenAI, Bedrock or Vertex in-tenant, or local vLLM, with zero retention and no training? | partial | `docs/build/BENCHMARK.md`, `docs/build/CHECKLIST.md` |
| B-S4 - Is there SSO (OIDC/SAML) and are there partner, EM, consultant and admin roles? | partial | `src/cddw/governance/rbac.py`, `src/cddw/review_cockpit/api.py`, `src/cddw/review_cockpit/oidc.py`, `eval/reports/p5-sso.md`, `tests/review_cockpit/test_oidc.py` |
| B-S5 - Is every read of a client document and every fact action logged? | partial | `src/cddw/review_cockpit/actions.py`, `src/cddw/review_cockpit/audit_page.py` |
| B-S6 - Does a CI canary attempt a non-allowlisted connection and fail? | missing | Not yet |
| B-S7 - Is the runtime SBOM scanned, failing on GPL/AGPL and the named forbidden dependencies? | partial | `scripts/licence_gate.py`, `src/cddw/governance/licences.py` |
| B-S8 - Is retention configurable and deletion verified, not assumed? | partial | `eval/reports/p5-retention.md`, `docs/runbooks/retention.md`, `src/cddw/governance/retention.py` |
| B-S9 - Can a buyer's engineer deploy from a clean machine using an install runbook? | missing | Not yet |
| Data location: which region or environment holds client data? | missing | Not yet |
| Encryption in transit and at rest: what protects data on the wire and on disk? | missing | Not yet |
| Backups: what is backed up, how often, and has a restore been drilled? | partial | `eval/reports/p5-backup-drill.md`, `docs/runbooks/backup-restore.md` |
| Incident response: who is contacted and how is a breach notified? | missing | Not yet |
| Subprocessors: which third parties can see client data? | partial | `src/cddw/source_ledger/sec.py`, `src/cddw/source_ledger/edgar.py`, `src/cddw/source_ledger/companies_house.py` |
| PII handling: is personal data detected and redacted before leaving? | missing | Not yet |
| Vulnerability management: how are dependency and image vulnerabilities found and patched? | missing | Not yet |
| Pen test: has an independent penetration test been performed? | missing | Not yet |
| Disaster recovery: what are the RTO and RPO, and has recovery been tested? | partial | `eval/reports/p5-backup-drill.md`, `docs/runbooks/backup-restore.md` |
| Secrets management: are credentials absent from images and config files? | covered | `scripts/secrets_scan.py`, `tests/governance/test_secrets_scan.py`, `.gitignore` |
