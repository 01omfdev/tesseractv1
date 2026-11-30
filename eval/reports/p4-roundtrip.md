# P4-07 — cached values checked against the Python arithmetic

**Run 2026-11-27T06:48:09.053455+00:00.** Each cell is recomputed through `cddw.analysis.calc`, the same path P2-18 uses; percent cells store a 0-1 ratio, so a computed percentage-point share or change is divided by 100 before comparison.

The tolerance is measured, not chosen in advance: all deltas are measured with the 1E-12 double-precision ceiling, then the tolerance is set to the next power of ten above the largest observed delta. No delta may exceed the ceiling, because a value wrong by more than floating-point noise is not a rounding difference.

| Company | Formula cells | Error literals | Problems | Largest delta | Tolerance | Result |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| Intuit Inc. | 9 | 0 | 0 | 4.85E-16 | 1E-15 | passed |
| Workday, Inc. | 9 | 0 | 0 | 4.70E-16 | 1E-15 | passed |
| The Sage Group plc | 0 | 0 | 0 | 0 | 1E-15 | passed |

## Intuit Inc.

| Cell | Formula | Python | Cached | Delta | Result |
| --- | --- | ---: | ---: | ---: | --- |
| Market!B11 | `=B7/B6` | 2.229045E-1 | 2.229045E-1 | 5.93E-17 | ok |
| Market!B12 | `=B8/B6` | 1.819466E-1 | 1.819466E-1 | 2.79E-17 | ok |
| Market!B13 | `=_xlfn.RRI(2,B6,D6)` | 1.476237E-1 | 1.476237E-1 | 2.55E-16 | ok |
| Market!C10 | `=C6/B6-1` | 1.563402E-1 | 1.563402E-1 | 2.82E-16 | ok |
| Market!C11 | `=C7/C6` | 2.614306E-1 | 2.614306E-1 | 4.85E-16 | ok |
| Market!C12 | `=C8/C6` | 2.054591E-1 | 2.054591E-1 | 2.01E-16 | ok |
| Market!D10 | `=D6/C6-1` | 1.389730E-1 | 1.389730E-1 | 4.26E-16 | ok |
| Market!D11 | `=D7/D6` | 2.743379E-1 | 2.743379E-1 | 1.11E-16 | ok |
| Market!D12 | `=D8/D6` | 2.128870E-1 | 2.128870E-1 | 1.00E-16 | ok |

Formula preservation: 9 expected formula(s), 9 found; `_xlfn.` prefixes, case and spaces are normalised before the text comparison.

## Workday, Inc.

| Cell | Formula | Python | Cached | Delta | Result |
| --- | --- | ---: | ---: | ---: | --- |
| Market!B11 | `=B7/B6` | 2.521008E-2 | 2.521008E-2 | 4.54E-17 | ok |
| Market!B12 | `=B8/B6` | 1.902466E-1 | 1.902466E-1 | 4.70E-16 | ok |
| Market!B13 | `=_xlfn.RRI(2,B6,D6)` | 1.471198E-1 | 1.471198E-1 | 1.74E-16 | ok |
| Market!C10 | `=C6/B6-1` | 1.635211E-1 | 1.635211E-1 | 3.86E-16 | ok |
| Market!C11 | `=C7/C6` | 4.913569E-2 | 4.913569E-2 | 2.32E-18 | ok |
| Market!C12 | `=C8/C6` | 6.227800E-2 | 6.227800E-2 | 6.94E-18 | ok |
| Market!D10 | `=D6/C6-1` | 1.309496E-1 | 1.309496E-1 | 3.06E-16 | ok |
| Market!D11 | `=D7/D6` | 7.548157E-2 | 7.548157E-2 | 1.59E-17 | ok |
| Market!D12 | `=D8/D6` | 7.255025E-2 | 7.255025E-2 | 7.04E-18 | ok |

Formula preservation: 9 expected formula(s), 9 found; `_xlfn.` prefixes, case and spaces are normalised before the text comparison.

## The Sage Group plc

No formula cells: the partial pack carries filed figures only, so there is nothing to recompute. The error-literal scan still covered every cell on every sheet.

A missing cached value is a failure, not a blank pass: it would mean the file a reader opens has no result until Excel recalculates it.
