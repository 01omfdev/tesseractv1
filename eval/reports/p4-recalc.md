# P4-06 — the three market packs recalculated by LibreOffice

**Run 2026-11-27T06:48:09.053455+00:00.** Binary: `C:\Program Files\LibreOffice\program\soffice.com` — LibreOffice 26.8.3.1 861effc5289d539f15c4c18d1ba8579ffd78728b.

Command (run once per workbook, with a private user profile in a temporary directory that is deleted afterwards):

```
C:\Program Files\LibreOffice\program\soffice.com --headless --norestore -env:UserInstallation=file:///D:/Temp/cddw-lo-d1ulrcvv --convert-to xlsx --outdir F:\🤖Integrals Technologies\eval\reports\recalc F:\🤖Integrals Technologies\eval\reports\market-pack-intuit.xlsx
```

| Company | Input | Input sha256 | Output | Output sha256 | Bytes | Exit | Seconds | Gate defects | Result |
| --- | --- | --- | --- | --- | ---: | ---: | ---: | ---: | --- |
| Intuit Inc. | `eval\reports\market-pack-intuit.xlsx` | `779f8297ac6ae705…` | `eval\reports\recalc\market-pack-intuit.xlsx` | `8bfd159ba3a3e7c9…` | 24278 | 0 | 6.54 | 0 | passed |
| Workday, Inc. | `eval\reports\market-pack-workday.xlsx` | `076bfca281ec48ad…` | `eval\reports\recalc\market-pack-workday.xlsx` | `f167c6d8e6b611a7…` | 23786 | 0 | 6.14 | 0 | passed |
| The Sage Group plc | `eval\reports\market-pack-sage.xlsx` | `a2327e19329d5e77…` | `eval\reports\recalc\market-pack-sage.xlsx` | `d0862d76e81faae7…` | 17124 | 0 | 5.92 | 0 | passed |

Full hashes are the sha256 of the file bytes; the first 16 hex characters are shown above and the full values are in the source of this report.

## Full hashes

- Intuit Inc. input `779f8297ac6ae705de49566747b3d3f17dce9e09e284d5a20f5ba7510fb94337`, output `8bfd159ba3a3e7c9236b4facc70f306bcca04c2b5420ab3d31964757d26288b9`.
- Workday, Inc. input `076bfca281ec48adedb1782cdc60c73c3e514c0b45d611a13460aba2a5980a16`, output `f167c6d8e6b611a791fc9c420a6a9b2187df493303f136781970b81f838a4d90`.
- The Sage Group plc input `a2327e19329d5e77098c85716d1ac1cff7e248583fee9d32a505e1f3cc253e69`, output `d0862d76e81faae7422fd4a87af1a8d6b9eb0eced50a821de54f25fbd1637308`.

## Export gate on the recalculated files

Each recalculated workbook was re-verified against the live ledger, the document manifest and the hashed filing, exactly as P4-19 does.

- Intuit Inc.: 0 defect(s).
- Workday, Inc.: 0 defect(s).
- The Sage Group plc: 0 defect(s).

This run wrote no fact, action or journal row. The ledger connection string and the source document URLs are not recorded.
