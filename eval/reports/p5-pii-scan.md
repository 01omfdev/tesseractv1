# P5-12 PII scan — deterministic pattern classes

Run 2026-11-27 over `eval/reports/` recursively. No allowlist is
supplied, so every finding is unallowed and fails the command; a refused format
fails it too, because an unscanned artefact is not a pass. A clean file is
not evidence that it holds no names: name detection is deferred (see Limits).

## Summary

```
files=76
scanned=76
refused=0
findings=0
unallowed=0
result=passed
```

## Detectors

| Kind | Pattern | Validation |
|---|---|---|
| email | `local@domain.tld` | final label of two or more letters |
| phone | `+?digits` with spaces, hyphens, dots or parentheses | 10-15 digits and a separator; ISO period spans refused |
| ssn | `DDD-DD-DDDD` | area not 000, 666 or 9xx |
| national_insurance | `AA DD DD DD D` | prefix and suffix letter classes; BG/GB/NK/KN/TN/NT/ZZ refused |
| card | 13-19 digits, optional spaces or hyphens | Luhn checksum |
| iban | two letters, two digits, 11-30 alphanumerics | mod-97 equals 1 |

## Files

| File | Findings | Kind | Location |
|---|---:|---|---|
| `eval/reports/competitor-matrix-filtered.xlsx` | 0 | | |
| `eval/reports/competitor-matrix.xlsx` | 0 | | |
| `eval/reports/d8-actions.csv` | 0 | | |
| `eval/reports/d8-timings.csv` | 0 | | |
| `eval/reports/intuit-cards.json` | 0 | | |
| `eval/reports/intuit-claims.json` | 0 | | |
| `eval/reports/intuit-one-page-annex.docx` | 0 | | |
| `eval/reports/intuit-one-page.xlsx` | 0 | | |
| `eval/reports/market-pack-intuit.pptx` | 0 | | |
| `eval/reports/market-pack-intuit.xlsx` | 0 | | |
| `eval/reports/market-pack-sage.xlsx` | 0 | | |
| `eval/reports/market-pack-workday.xlsx` | 0 | | |
| `eval/reports/market-pack.md` | 0 | | |
| `eval/reports/p0-audit-claims.json` | 0 | | |
| `eval/reports/p0-audit-db.md` | 0 | | |
| `eval/reports/p0-audit-export.csv` | 0 | | |
| `eval/reports/p0-audit-export.md` | 0 | | |
| `eval/reports/p0-db.md` | 0 | | |
| `eval/reports/p1-04-grounding.json` | 0 | | |
| `eval/reports/p1-04-grounding.md` | 0 | | |
| `eval/reports/p1-facts.json` | 0 | | |
| `eval/reports/p1-facts.md` | 0 | | |
| `eval/reports/p1-ground-truth.md` | 0 | | |
| `eval/reports/p1-ingest.md` | 0 | | |
| `eval/reports/p1-live-ledger.json` | 0 | | |
| `eval/reports/p1-live-ledger.md` | 0 | | |
| `eval/reports/p1-pdf-facts.json` | 0 | | |
| `eval/reports/p1-pdf-provenance.md` | 0 | | |
| `eval/reports/p1-pdf-statement-facts.json` | 0 | | |
| `eval/reports/p1-pdf-statement-provenance.md` | 0 | | |
| `eval/reports/p1.md` | 0 | | |
| `eval/reports/p2-07-basis.md` | 0 | | |
| `eval/reports/p2.md` | 0 | | |
| `eval/reports/p3-19-actions-2.jsonl` | 0 | | |
| `eval/reports/p3-19-actions.csv` | 0 | | |
| `eval/reports/p3-19-actions.jsonl` | 0 | | |
| `eval/reports/p3-19-attempt-2026-11-24-actions.csv` | 0 | | |
| `eval/reports/p3-19-attempt-2026-11-24-timings.csv` | 0 | | |
| `eval/reports/p3-19-cold-read-2026-11-24.txt` | 0 | | |
| `eval/reports/p3-19-pilot-2026-11-23-actions.csv` | 0 | | |
| `eval/reports/p3-19-pilot-2026-11-23-timings.csv` | 0 | | |
| `eval/reports/p3-19-timings.csv` | 0 | | |
| `eval/reports/p3-cockpit-ledger.json` | 0 | | |
| `eval/reports/p3-cockpit-ledger.md` | 0 | | |
| `eval/reports/p3-flags.md` | 0 | | |
| `eval/reports/p4-16-matrix.json` | 0 | | |
| `eval/reports/p4-16-matrix.md` | 0 | | |
| `eval/reports/p4-17-workday.json` | 0 | | |
| `eval/reports/p4-17-workday.md` | 0 | | |
| `eval/reports/p4-19-ledger.json` | 0 | | |
| `eval/reports/p4-19-ledger.md` | 0 | | |
| `eval/reports/p4-20.md` | 0 | | |
| `eval/reports/p4-buyer-model.md` | 0 | | |
| `eval/reports/p4-fidelity.md` | 0 | | |
| `eval/reports/p4-presentation.md` | 0 | | |
| `eval/reports/p4-recalc.md` | 0 | | |
| `eval/reports/p4-render-check.md` | 0 | | |
| `eval/reports/p4-render.md` | 0 | | |
| `eval/reports/p4-roundtrip.md` | 0 | | |
| `eval/reports/p4-sections-deck.pptx` | 0 | | |
| `eval/reports/p4-sections.md` | 0 | | |
| `eval/reports/p4-template.md` | 0 | | |
| `eval/reports/p5-backup-drill.md` | 0 | | |
| `eval/reports/p5-model.md` | 0 | | |
| `eval/reports/p5-questionnaire.md` | 0 | | |
| `eval/reports/p5-retention.md` | 0 | | |
| `eval/reports/p5-sbom.md` | 0 | | |
| `eval/reports/p5-sso-actions.jsonl` | 0 | | |
| `eval/reports/p5-sso.md` | 0 | | |
| `eval/reports/p6-throughput.json` | 0 | | |
| `eval/reports/p6-throughput.md` | 0 | | |
| `eval/reports/recalc/market-pack-intuit.xlsx` | 0 | | |
| `eval/reports/recalc/market-pack-sage.xlsx` | 0 | | |
| `eval/reports/recalc/market-pack-workday.xlsx` | 0 | | |
| `eval/reports/sbom.cdx.json` | 0 | | |
| `eval/reports/workday-profile.xlsx` | 0 | | |

## Refused formats

None.

## Limits

- **No name detection.** A person's name is not a pattern; no names model,
  gazetteer or heuristic is applied.
- **No free-text semantic pass.** There is no NLP and no model; only the six
  pattern classes above are detected.
- **Allowlist is exact-match only.** The caller supplies whole strings; there
  is no default allowlist and no fuzzy or case-insensitive matching.
- **Wired into the composer, not the ledger.** `render_page` and
  `render_annex` stage each artefact beside its target, scan it with an
  empty allowlist and only then `os.replace` it into place; a finding
  removes the temporary file and raises `PiiBlocked`. The source-ledger
  fact export is not covered by this gate.
- **Values split across lines or XML runs are missed.** Text files are scanned
  line by line; OOXML is scanned text node by text node.
- **XLSX cells only.** Comments, headers, footers, drawings, charts and images
  are not scanned; hidden sheets are.
- **No OCR.** Image-only documents cannot be read and are refused unless their
  extension is one the scanner reads.
- **The report does not scan itself.** `eval/reports/p5-pii-scan.md` is excluded
  so the artefact does not contaminate the next run.
- **Unsupported formats are refused by name and fail the run.** `scan_artefact`
  raises for any extension outside `.xlsx`, `.docx`, `.pptx`, `.csv`, `.json`,
  `.jsonl`, `.md` and `.txt`.
