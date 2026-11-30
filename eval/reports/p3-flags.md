# T4 flag test - seeded defect corpus

Corpus: `eval/defects/corpus.json`
Generated: 2026-11-21T13:19:52+00:00

Critical defects detected: **16 / 16 (100.0%)** - M9 target 100%.
Critical defects missed: **0**.
False positives: **0** (flags no seeded defect explains; logged, never ignored).

## By flag kind

| Flag kind | Severity | Seeded | Detected | Missed |
|---|---|---:|---:|---:|
| unsupported_claim | critical | 4 | 4 | 0 |
| number_without_source | critical | 4 | 4 | 0 |
| math_does_not_reconcile | critical | 4 | 4 | 0 |
| inconsistent_figures | critical | 4 | 4 | 0 |
| stale_source | warning | 4 | 4 | 0 |

## Detected

| Defect | Kind | Severity | Claim(s) | Expected evidence |
|---|---|---|---|---|
| D01 | unsupported_claim | critical | `u1_claim` | - |
| D02 | unsupported_claim | critical | `u2_claim` | - |
| D03 | unsupported_claim | critical | `u3_claim` | - |
| D04 | unsupported_claim | critical | `u4_claim` | - |
| D05 | number_without_source | critical | `n1_claim` | token `1250` |
| D06 | number_without_source | critical | `n2_claim` | token `42%` |
| D07 | number_without_source | critical | `n3_claim` | token `61%` |
| D08 | number_without_source | critical | `n4_claim` | token `$4.8 billion` |
| D09 | math_does_not_reconcile | critical | `m1_claim` | assertion 0 |
| D10 | math_does_not_reconcile | critical | `m2_claim` | assertion 0 |
| D11 | math_does_not_reconcile | critical | `m3_claim` | assertion 0 |
| D12 | math_does_not_reconcile | critical | `m4_claim` | assertion 0 |
| D13 | inconsistent_figures | critical | `i1_left_claim`, `i1_right_claim` | paired with `i1_right_claim` |
| D14 | inconsistent_figures | critical | `i2_usd_claim`, `i2_eur_claim` | paired with `i2_eur_claim` |
| D15 | inconsistent_figures | critical | `i3_low_claim`, `i3_high_claim` | paired with `i3_high_claim` |
| D16 | inconsistent_figures | critical | `i4_left_claim`, `i4_right_claim` | paired with `i4_right_claim` |
| D17 | stale_source | warning | `s1_claim` | `stale_2025` |
| D18 | stale_source | warning | `s2_claim` | `stale_2025`, `stale_2024` |
| D19 | stale_source | warning | `s3_claim` | `missing_manifest` |
| D20 | stale_source | warning | `s4_claim` | `stale_2024` |

## Missed

None.

## False positives

None.
