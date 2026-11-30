# P4-13 render check

Run: 2026-11-27T05:16:54.083786+00:00.

Engine: LibreOffice 26.8.3.1 861effc5289d539f15c4c18d1ba8579ffd78728b.

A slide is blank when its page carries no text and no vector or image content. Overflow is a mapped paragraph outside its shape by more than 2.0 pt, or any glyph outside the page by more than 0.5 pt. Substitution is a typeface declared by a slide's own runs that the page does not use; an inherited face is not a declaration.

## p4-sections-deck.pptx

| Slides | Pages | Mapped paragraphs | Unmapped | Overflow | Blank | Substituted slides |
|---:|---:|---:|---:|---:|---:|---:|
| 18 | 18 | 443 of 553 | 110 | 19 | 0 | 16 |

- Theme fonts: `Calibri`
- Permitted substitution: `Aptos` — declared on the native slides, not installed on this machine; recorded here, not ignored.
- Shapes without readable geometry (not checked): 0
- Blank slides: none
- Overflow: 19 defect(s)

| Slide | Declared on slide | Used by the page | Declared, not used | Outside theme |
|---:|---|---|---|---|
| 1 | `Aptos` | `Cinzel-Black`, `ArialUnicodeMS` | `Aptos` | `Cinzel-Black`, `ArialUnicodeMS` |
| 2 | `Aptos` | `Cinzel-Black`, `ArialUnicodeMS` | `Aptos` | `Cinzel-Black`, `ArialUnicodeMS` |
| 3 | `Aptos` | `Cinzel-Black`, `ArialUnicodeMS` | `Aptos` | `Cinzel-Black`, `ArialUnicodeMS` |
| 4 | `Aptos` | `Cinzel-Black`, `ArialUnicodeMS`, `Calibri` | `Aptos` | `Cinzel-Black`, `ArialUnicodeMS` |
| 5 | `Aptos` | `Cinzel-Black`, `ArialUnicodeMS` | `Aptos` | `Cinzel-Black`, `ArialUnicodeMS` |
| 6 | `Aptos` | `Cinzel-Black`, `ArialUnicodeMS` | `Aptos` | `Cinzel-Black`, `ArialUnicodeMS` |
| 7 | `Aptos` | `Cinzel-Black`, `ArialUnicodeMS` | `Aptos` | `Cinzel-Black`, `ArialUnicodeMS` |
| 8 | `Aptos` | `Cinzel-Black`, `ArialUnicodeMS`, `Calibri` | `Aptos` | `Cinzel-Black`, `ArialUnicodeMS` |
| 9 | `Aptos` | `Cinzel-Black`, `ArialUnicodeMS`, `Calibri` | `Aptos` | `Cinzel-Black`, `ArialUnicodeMS` |
| 10 | `Aptos` | `Cinzel-Black`, `ArialUnicodeMS` | `Aptos` | `Cinzel-Black`, `ArialUnicodeMS` |
| 11 | `Aptos` | `Cinzel-Black`, `ArialUnicodeMS` | `Aptos` | `Cinzel-Black`, `ArialUnicodeMS` |
| 12 | `Aptos` | `Cinzel-Black`, `ArialUnicodeMS` | `Aptos` | `Cinzel-Black`, `ArialUnicodeMS` |
| 13 | `Aptos` | `Cinzel-Black`, `ArialUnicodeMS` | `Aptos` | `Cinzel-Black`, `ArialUnicodeMS` |
| 14 | `Aptos` | `Cinzel-Black`, `ArialUnicodeMS` | `Aptos` | `Cinzel-Black`, `ArialUnicodeMS` |
| 15 | `Aptos` | `Cinzel-Black`, `ArialUnicodeMS` | `Aptos` | `Cinzel-Black`, `ArialUnicodeMS` |
| 16 | `Aptos` | `Cinzel-Black`, `ArialUnicodeMS` | `Aptos` | `Cinzel-Black`, `ArialUnicodeMS` |
| 17 | — | `Calibri` | — | — |
| 18 | — | `Calibri`, `ArialMT` | — | `ArialMT` |

### Overflow

| Slide | Kind | Shape | Text | Shape/page box | Text box | Edges |
|---:|---|---|---|---|---|---|
| 3 | shape | TextBox 9 | €148m | 58.3,127.4 → 245.5,153.4 | 76.4,135.4 → 132.6,157.4 | bottom |
| 3 | shape | TextBox 14 | €24m | 274.3,127.4 → 461.5,153.4 | 292.4,135.4 → 339.7,157.4 | bottom |
| 3 | shape | TextBox 19 | €2.4bn | 490.3,127.4 → 677.5,153.4 | 508.4,135.4 → 573.0,157.4 | bottom |
| 3 | shape | TextBox 24 | 7.0% | 706.3,127.4 → 893.5,153.4 | 709.2,135.4 → 739.6,157.4 | bottom |
| 4 | shape | TextBox 2 | Market overview \| growth concentrated in automation-led applications | 39.6,37.4 → 918.0,77.0 | 42.5,37.4 → 847.2,90.2 | bottom |
| 5 | shape | TextBox 2 | Market segmentation \| precision components are the core value pool | 39.6,37.4 → 918.0,77.0 | 42.5,37.4 → 907.5,90.2 | bottom |
| 6 | shape | TextBox 2 | Competitive landscape \| differentiation is earned through engineering and service | 39.6,37.4 → 918.0,77.0 | 42.5,37.4 → 837.4,90.2 | bottom |
| 7 | shape | TextBox 2 | Customer proposition \| reliability and engineering support underpin retention | 39.6,37.4 → 918.0,77.0 | 42.5,37.4 → 852.0,90.2 | bottom |
| 7 | shape | TextBox 9 | 42% | 65.5,129.6 → 241.9,155.5 | 68.4,137.5 → 97.0,159.5 | bottom |
| 7 | shape | TextBox 14 | 78% | 270.7,129.6 → 447.1,155.5 | 273.6,137.5 → 299.4,159.5 | bottom |
| 7 | shape | TextBox 19 | 96.5% | 475.9,129.6 → 652.3,155.5 | 478.8,137.5 → 526.9,159.5 | bottom |
| 8 | shape | TextBox 2 | Revenue quality \| growth is broad-based but customer mix merits monitoring | 39.6,37.4 → 918.0,77.0 | 42.5,37.4 → 827.9,90.2 | bottom |
| 9 | shape | TextBox 2 | Financial performance \| margin expansion reflects mix and operating leverage | 39.6,37.4 → 918.0,77.0 | 42.5,37.4 → 840.6,90.2 | bottom |
| 10 | shape | TextBox 2 | Base-case outlook \| forecast implies continued growth with measured margin gains | 39.6,37.4 → 918.0,77.0 | 42.5,37.4 → 865.0,90.2 | bottom |
| 11 | shape | TextBox 2 | Operating model \| capacity and yield are the critical conversion levers | 39.6,37.4 → 918.0,77.0 | 42.5,37.4 → 757.9,90.2 | bottom |
| 12 | shape | TextBox 2 | Due diligence tracker \| priority items and evidence requirements | 39.6,37.4 → 918.0,77.0 | 42.5,37.4 → 732.1,90.2 | bottom |
| 13 | shape | TextBox 2 | Risk assessment \| key exposures are identifiable and potentially mitigable | 39.6,37.4 → 918.0,77.0 | 42.5,37.4 → 905.7,90.2 | bottom |
| 14 | shape | TextBox 2 | Valuation framework \| triangulate trading, transaction and DCF evidence | 39.6,37.4 → 918.0,77.0 | 42.5,37.4 → 871.5,90.2 | bottom |
| 15 | shape | TextBox 2 | Sensitivity framework \| valuation is most exposed to exit multiple and EBITDA delivery | 39.6,37.4 → 918.0,77.0 | 42.5,37.4 → 811.9,90.2 | bottom |

### Unmapped paragraphs

| Slide | Shape | Reason | Paragraph |
|---:|---|---|---|
| 2 | TextBox 5 | ambiguous | 02 |
| 2 | TextBox 10 | ambiguous | 02 |
| 2 | TextBox 23 | ambiguous | Due diligence |
| 3 | Table 29 | ambiguous | Growth |
| 3 | Table 29 | ambiguous | Margin |
| 3 | Table 29 | ambiguous | Execution |
| 5 | Table 6 | ambiguous | Segment |
| 5 | Table 6 | ambiguous | High |
| 5 | Table 6 | ambiguous | Core |
| 5 | Table 6 | ambiguous | High |
| 5 | Table 6 | ambiguous | Medium |
| 5 | Table 6 | ambiguous | Medium |
| 6 | Table 6 | ambiguous | Engineering |
| 6 | Table 6 | ambiguous | Large |
| 6 | Table 6 | ambiguous | High |
| 6 | Table 6 | ambiguous | Medium |
| 6 | Table 6 | ambiguous | Premium |
| 6 | Table 6 | ambiguous | Medium |
| 6 | Table 6 | ambiguous | High |
| 6 | Table 6 | ambiguous | Short |
| 6 | Table 6 | ambiguous | Medium |
| 6 | Table 6 | ambiguous | Short |
| 6 | Table 6 | ambiguous | Large |
| 6 | Table 6 | ambiguous | Low |
| 6 | Table 6 | ambiguous | Medium |
| 6 | Table 6 | ambiguous | High |
| 6 | Table 6 | ambiguous | Short |
| 7 | TextBox 5 | ambiguous | 07 |
| 7 | TextBox 24 | ambiguous | 0.7% |
| 7 | Table 27 | ambiguous | Strong |
| 7 | Table 27 | ambiguous | Engineering support |
| 7 | Table 27 | ambiguous | High |
| 7 | Table 27 | ambiguous | Strong |
| 7 | Table 27 | ambiguous | High |
| 7 | Table 27 | ambiguous | Strong |
| 7 | Table 27 | ambiguous | High |
| 8 | Table 8 | ambiguous | 2025A |
| 9 | Table 6 | ambiguous | 2023A |
| 9 | Table 6 | ambiguous | 2024A |
| 9 | Table 6 | ambiguous | 2025A |
| 9 | Table 6 | ambiguous | 17.4 |
| 9 | Table 6 | ambiguous | 12.0 |
| 9 | Table 6 | ambiguous | 14.5 |
| 9 | Table 6 | ambiguous | 17.4 |
| 9 | Table 6 | ambiguous | 4.5% |
| 9 | Table 6 | ambiguous | 5.0 |
| 9 | Table 6 | ambiguous | 5.0% |
| 10 | TextBox 5 | ambiguous | 10 |
| 10 | Table 6 | ambiguous | Revenue |
| 10 | Table 6 | ambiguous | Growth |
| 10 | Table 6 | ambiguous | 9.0% |
| 10 | Table 6 | ambiguous | 9.0% |
| 10 | Table 6 | ambiguous | 9.0% |
| 10 | Table 6 | ambiguous | 9.0% |
| 10 | Table 6 | ambiguous | 9.0% |
| 10 | Table 6 | ambiguous | EBITDA |
| 10 | Table 6 | ambiguous | EBITDA margin |
| 10 | Table 6 | ambiguous | 16.2% |
| 10 | Table 6 | ambiguous | 18.6% |
| 10 | Table 6 | ambiguous | Capex |
| 10 | Table 6 | ambiguous | NWC |
| 11 | Table 6 | ambiguous | 96.5% |
| 11 | Table 6 | ambiguous | 97.0% |
| 11 | Table 6 | ambiguous | 96.5% |
| 11 | Table 6 | ambiguous | 97.0% |
| 11 | Table 6 | ambiguous | 2.1% |
| 11 | Table 6 | ambiguous | 2.1% |
| 12 | Table 6 | ambiguous | Priority |
| 12 | Table 6 | ambiguous | Market |
| 12 | Table 6 | ambiguous | High |
| 12 | Table 6 | ambiguous | Open |
| 12 | Table 6 | ambiguous | High |
| 12 | Table 6 | ambiguous | Open |
| 12 | Table 6 | ambiguous | High |
| 12 | Table 6 | ambiguous | Open |
| 12 | Table 6 | ambiguous | High |
| 12 | Table 6 | ambiguous | Open |
| 12 | Table 6 | ambiguous | Medium |
| 12 | Table 6 | ambiguous | Open |
| 12 | Table 6 | ambiguous | Medium |
| 12 | Table 6 | ambiguous | Open |
| 12 | Table 6 | ambiguous | Medium |
| 12 | Table 6 | ambiguous | Open |
| 12 | Table 6 | ambiguous | Medium |
| 12 | Table 6 | ambiguous | Open |
| 13 | Table 6 | ambiguous | Risk |
| 13 | Table 6 | ambiguous | Medium |
| 13 | Table 6 | ambiguous | High |
| 13 | Table 6 | ambiguous | High |
| 13 | Table 6 | ambiguous | Medium |
| 13 | Table 6 | ambiguous | High |
| 13 | Table 6 | ambiguous | High |
| 13 | Table 6 | ambiguous | Medium |
| 13 | Table 6 | ambiguous | Medium |
| 13 | Table 6 | ambiguous | Medium |
| 13 | Table 6 | ambiguous | Low |
| 13 | Table 6 | ambiguous | High |
| 13 | Table 6 | ambiguous | Medium |
| 13 | Table 6 | ambiguous | Medium |
| 13 | Table 6 | ambiguous | Medium |
| 13 | Table 6 | ambiguous | Medium |
| 13 | Table 6 | ambiguous | Low |
| 13 | Table 6 | ambiguous | High |
| 13 | Table 6 | ambiguous | Medium |
| 14 | Table 6 | ambiguous | 30% |
| 14 | Table 6 | ambiguous | DCF |
| 14 | Table 6 | ambiguous | 30% |
| 14 | Table 6 | ambiguous | 100% |
| 15 | Table 6 | ambiguous | 270 |
| 15 | Table 6 | ambiguous | 270 |

## market-pack-intuit.pptx

| Slides | Pages | Mapped paragraphs | Unmapped | Overflow | Blank | Substituted slides |
|---:|---:|---:|---:|---:|---:|---:|
| 21 | 21 | 449 of 560 | 111 | 23 | 0 | 16 |

- Theme fonts: `Calibri`
- Permitted substitution: `Aptos` — declared on the native slides, not installed on this machine; recorded here, not ignored.
- Shapes without readable geometry (not checked): 0
- Blank slides: none
- Overflow: 23 defect(s)

| Slide | Declared on slide | Used by the page | Declared, not used | Outside theme |
|---:|---|---|---|---|
| 1 | `Aptos` | `Cinzel-Black`, `ArialUnicodeMS` | `Aptos` | `Cinzel-Black`, `ArialUnicodeMS` |
| 2 | `Aptos` | `Cinzel-Black`, `ArialUnicodeMS` | `Aptos` | `Cinzel-Black`, `ArialUnicodeMS` |
| 3 | `Aptos` | `Cinzel-Black`, `ArialUnicodeMS` | `Aptos` | `Cinzel-Black`, `ArialUnicodeMS` |
| 4 | `Aptos` | `Cinzel-Black`, `ArialUnicodeMS`, `Calibri` | `Aptos` | `Cinzel-Black`, `ArialUnicodeMS` |
| 5 | `Aptos` | `Cinzel-Black`, `ArialUnicodeMS` | `Aptos` | `Cinzel-Black`, `ArialUnicodeMS` |
| 6 | `Aptos` | `Cinzel-Black`, `ArialUnicodeMS` | `Aptos` | `Cinzel-Black`, `ArialUnicodeMS` |
| 7 | `Aptos` | `Cinzel-Black`, `ArialUnicodeMS` | `Aptos` | `Cinzel-Black`, `ArialUnicodeMS` |
| 8 | `Aptos` | `Cinzel-Black`, `ArialUnicodeMS`, `Calibri` | `Aptos` | `Cinzel-Black`, `ArialUnicodeMS` |
| 9 | `Aptos` | `Cinzel-Black`, `ArialUnicodeMS`, `Calibri` | `Aptos` | `Cinzel-Black`, `ArialUnicodeMS` |
| 10 | `Aptos` | `Cinzel-Black`, `ArialUnicodeMS` | `Aptos` | `Cinzel-Black`, `ArialUnicodeMS` |
| 11 | `Aptos` | `Cinzel-Black`, `ArialUnicodeMS` | `Aptos` | `Cinzel-Black`, `ArialUnicodeMS` |
| 12 | `Aptos` | `Cinzel-Black`, `ArialUnicodeMS` | `Aptos` | `Cinzel-Black`, `ArialUnicodeMS` |
| 13 | `Aptos` | `Cinzel-Black`, `ArialUnicodeMS` | `Aptos` | `Cinzel-Black`, `ArialUnicodeMS` |
| 14 | `Aptos` | `Cinzel-Black`, `ArialUnicodeMS` | `Aptos` | `Cinzel-Black`, `ArialUnicodeMS` |
| 15 | `Aptos` | `Cinzel-Black`, `ArialUnicodeMS` | `Aptos` | `Cinzel-Black`, `ArialUnicodeMS` |
| 16 | `Aptos` | `Cinzel-Black`, `ArialUnicodeMS` | `Aptos` | `Cinzel-Black`, `ArialUnicodeMS` |
| 17 | — | `Calibri` | — | — |
| 18 | — | `Calibri`, `ArialMT` | — | `ArialMT` |
| 19 | — | `Calibri`, `ArialMT` | — | `ArialMT` |
| 20 | — | `Calibri`, `ArialMT` | — | `ArialMT` |
| 21 | — | `Calibri`, `ArialMT` | — | `ArialMT` |

### Overflow

| Slide | Kind | Shape | Text | Shape/page box | Text box | Edges |
|---:|---|---|---|---|---|---|
| 3 | shape | TextBox 9 | €148m | 58.3,127.4 → 245.5,153.4 | 76.4,135.4 → 132.6,157.4 | bottom |
| 3 | shape | TextBox 14 | €24m | 274.3,127.4 → 461.5,153.4 | 292.4,135.4 → 339.7,157.4 | bottom |
| 3 | shape | TextBox 19 | €2.4bn | 490.3,127.4 → 677.5,153.4 | 508.4,135.4 → 573.0,157.4 | bottom |
| 3 | shape | TextBox 24 | 7.0% | 706.3,127.4 → 893.5,153.4 | 709.2,135.4 → 739.6,157.4 | bottom |
| 4 | shape | TextBox 2 | Market overview \| growth concentrated in automation-led applications | 39.6,37.4 → 918.0,77.0 | 42.5,37.4 → 847.2,90.2 | bottom |
| 5 | shape | TextBox 2 | Market segmentation \| precision components are the core value pool | 39.6,37.4 → 918.0,77.0 | 42.5,37.4 → 907.5,90.2 | bottom |
| 6 | shape | TextBox 2 | Competitive landscape \| differentiation is earned through engineering and service | 39.6,37.4 → 918.0,77.0 | 42.5,37.4 → 837.4,90.2 | bottom |
| 7 | shape | TextBox 2 | Customer proposition \| reliability and engineering support underpin retention | 39.6,37.4 → 918.0,77.0 | 42.5,37.4 → 852.0,90.2 | bottom |
| 7 | shape | TextBox 9 | 42% | 65.5,129.6 → 241.9,155.5 | 68.4,137.5 → 97.0,159.5 | bottom |
| 7 | shape | TextBox 14 | 78% | 270.7,129.6 → 447.1,155.5 | 273.6,137.5 → 299.4,159.5 | bottom |
| 7 | shape | TextBox 19 | 96.5% | 475.9,129.6 → 652.3,155.5 | 478.8,137.5 → 526.9,159.5 | bottom |
| 8 | shape | TextBox 2 | Revenue quality \| growth is broad-based but customer mix merits monitoring | 39.6,37.4 → 918.0,77.0 | 42.5,37.4 → 827.9,90.2 | bottom |
| 9 | shape | TextBox 2 | Financial performance \| margin expansion reflects mix and operating leverage | 39.6,37.4 → 918.0,77.0 | 42.5,37.4 → 840.6,90.2 | bottom |
| 10 | shape | TextBox 2 | Base-case outlook \| forecast implies continued growth with measured margin gains | 39.6,37.4 → 918.0,77.0 | 42.5,37.4 → 865.0,90.2 | bottom |
| 11 | shape | TextBox 2 | Operating model \| capacity and yield are the critical conversion levers | 39.6,37.4 → 918.0,77.0 | 42.5,37.4 → 757.9,90.2 | bottom |
| 12 | shape | TextBox 2 | Due diligence tracker \| priority items and evidence requirements | 39.6,37.4 → 918.0,77.0 | 42.5,37.4 → 732.1,90.2 | bottom |
| 13 | shape | TextBox 2 | Risk assessment \| key exposures are identifiable and potentially mitigable | 39.6,37.4 → 918.0,77.0 | 42.5,37.4 → 905.7,90.2 | bottom |
| 14 | shape | TextBox 2 | Valuation framework \| triangulate trading, transaction and DCF evidence | 39.6,37.4 → 918.0,77.0 | 42.5,37.4 → 871.5,90.2 | bottom |
| 15 | shape | TextBox 2 | Sensitivity framework \| valuation is most exposed to exit multiple and EBITDA delivery | 39.6,37.4 → 918.0,77.0 | 42.5,37.4 → 811.9,90.2 | bottom |
| 18 | shape | Content 1 | [Source: CIK0000896878-0000896878-26-000037-intu-20260731.htm, XBRL us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax \| 37f467a8-22e6-54e3-9fb7-9f69967413d5] [Source: CIK0000896878-0000896878-26-000037-intu-20260731.htm, XBRL us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax \| ded445f0-fdb6-5951-b4c8-cfaf3784cba4] [Source: CIK0000896878-0000896878-26-000037-intu-20260731.htm, XBRL us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax \| b65f6df4-e033-53d6-ab2b-16ef19c38ef6] | 36.0,126.0 → 684.0,482.4 | 70.2,259.2 → 670.8,829.0 | bottom |
| 18 | page | — | gaap:RevenueFromContractWithCustomerExcludingAssessedTax\|ded445f0-fdb6-5951-b4c8-cfaf3784cba4][Source:CIK0000896878-0000 | 0.0,0.0 → 960.0,540.0 | 70.2,528.1 → 670.8,829.0 | bottom |
| 19 | shape | Content 1 | [Source: CIK0000896878-0000896878-26-000037-intu-20260731.htm, XBRL us-gaap:OperatingIncomeLoss \| 58bfdb53-3327-53d8-818e-7d012f454492] [Source: CIK0000896878-0000896878-26-000037-intu-20260731.htm, XBRL us-gaap:OperatingIncomeLoss \| 96fc1b59-15d2-53d5-b5b8-e795193b6a77] [Source: CIK0000896878-0000896878-26-000037-intu-20260731.htm, XBRL us-gaap:OperatingIncomeLoss \| 779a9377-83fb-51f1-ba8e-08aba3a2b1d0] [Source: CIK0000896878-0000896878-26-000037-intu-20260731.htm, XBRL us-gaap:NetIncomeLoss \| 47e74928-d1ad-5758-a328-5b5c1f4538ca] [Source: CIK0000896878-0000896878-26-000037-intu-20260731.htm, XBRL us-gaap:NetIncomeLoss \| cd2f6e72-a8f4-5983-b5b8-edfc6aaa7e02] [Source: CIK0000896878-0000896878-26-000037-intu-20260731.htm, XBRL us-gaap:NetIncomeLoss \| ea0e0824-b52e-5c15-9bf6-9e20e5e36ae5] | 36.0,126.0 → 684.0,482.4 | 70.2,374.5 → 661.2,1251.5 | bottom |
| 19 | page | — | CIK0000896878-0000896878-26-000037-intu-20260731.htm,XBRLus-gaap:OperatingIncomeLoss\|96fc1b59-15d2-53d5-b5b8-e795193b6a7 | 0.0,0.0 → 960.0,540.0 | 70.2,528.1 → 671.0,1251.5 | bottom |

### Unmapped paragraphs

| Slide | Shape | Reason | Paragraph |
|---:|---|---|---|
| 2 | TextBox 5 | ambiguous | 02 |
| 2 | TextBox 10 | ambiguous | 02 |
| 2 | TextBox 23 | ambiguous | Due diligence |
| 3 | Table 29 | ambiguous | Growth |
| 3 | Table 29 | ambiguous | Margin |
| 3 | Table 29 | ambiguous | Execution |
| 5 | Table 6 | ambiguous | Segment |
| 5 | Table 6 | ambiguous | High |
| 5 | Table 6 | ambiguous | Core |
| 5 | Table 6 | ambiguous | High |
| 5 | Table 6 | ambiguous | Medium |
| 5 | Table 6 | ambiguous | Medium |
| 6 | Table 6 | ambiguous | Engineering |
| 6 | Table 6 | ambiguous | Large |
| 6 | Table 6 | ambiguous | High |
| 6 | Table 6 | ambiguous | Medium |
| 6 | Table 6 | ambiguous | Premium |
| 6 | Table 6 | ambiguous | Medium |
| 6 | Table 6 | ambiguous | High |
| 6 | Table 6 | ambiguous | Short |
| 6 | Table 6 | ambiguous | Medium |
| 6 | Table 6 | ambiguous | Short |
| 6 | Table 6 | ambiguous | Large |
| 6 | Table 6 | ambiguous | Low |
| 6 | Table 6 | ambiguous | Medium |
| 6 | Table 6 | ambiguous | High |
| 6 | Table 6 | ambiguous | Short |
| 7 | TextBox 5 | ambiguous | 07 |
| 7 | TextBox 24 | ambiguous | 0.7% |
| 7 | Table 27 | ambiguous | Strong |
| 7 | Table 27 | ambiguous | Engineering support |
| 7 | Table 27 | ambiguous | High |
| 7 | Table 27 | ambiguous | Strong |
| 7 | Table 27 | ambiguous | High |
| 7 | Table 27 | ambiguous | Strong |
| 7 | Table 27 | ambiguous | High |
| 8 | Table 8 | ambiguous | 2025A |
| 9 | Table 6 | ambiguous | 2023A |
| 9 | Table 6 | ambiguous | 2024A |
| 9 | Table 6 | ambiguous | 2025A |
| 9 | Table 6 | ambiguous | 17.4 |
| 9 | Table 6 | ambiguous | 12.0 |
| 9 | Table 6 | ambiguous | 14.5 |
| 9 | Table 6 | ambiguous | 17.4 |
| 9 | Table 6 | ambiguous | 4.5% |
| 9 | Table 6 | ambiguous | 5.0 |
| 9 | Table 6 | ambiguous | 5.0% |
| 10 | TextBox 5 | ambiguous | 10 |
| 10 | Table 6 | ambiguous | Revenue |
| 10 | Table 6 | ambiguous | Growth |
| 10 | Table 6 | ambiguous | 9.0% |
| 10 | Table 6 | ambiguous | 9.0% |
| 10 | Table 6 | ambiguous | 9.0% |
| 10 | Table 6 | ambiguous | 9.0% |
| 10 | Table 6 | ambiguous | 9.0% |
| 10 | Table 6 | ambiguous | EBITDA |
| 10 | Table 6 | ambiguous | EBITDA margin |
| 10 | Table 6 | ambiguous | 16.2% |
| 10 | Table 6 | ambiguous | 18.6% |
| 10 | Table 6 | ambiguous | Capex |
| 10 | Table 6 | ambiguous | NWC |
| 11 | Table 6 | ambiguous | 96.5% |
| 11 | Table 6 | ambiguous | 97.0% |
| 11 | Table 6 | ambiguous | 96.5% |
| 11 | Table 6 | ambiguous | 97.0% |
| 11 | Table 6 | ambiguous | 2.1% |
| 11 | Table 6 | ambiguous | 2.1% |
| 12 | Table 6 | ambiguous | Priority |
| 12 | Table 6 | ambiguous | Market |
| 12 | Table 6 | ambiguous | High |
| 12 | Table 6 | ambiguous | Open |
| 12 | Table 6 | ambiguous | High |
| 12 | Table 6 | ambiguous | Open |
| 12 | Table 6 | ambiguous | High |
| 12 | Table 6 | ambiguous | Open |
| 12 | Table 6 | ambiguous | High |
| 12 | Table 6 | ambiguous | Open |
| 12 | Table 6 | ambiguous | Medium |
| 12 | Table 6 | ambiguous | Open |
| 12 | Table 6 | ambiguous | Medium |
| 12 | Table 6 | ambiguous | Open |
| 12 | Table 6 | ambiguous | Medium |
| 12 | Table 6 | ambiguous | Open |
| 12 | Table 6 | ambiguous | Medium |
| 12 | Table 6 | ambiguous | Open |
| 13 | Table 6 | ambiguous | Risk |
| 13 | Table 6 | ambiguous | Medium |
| 13 | Table 6 | ambiguous | High |
| 13 | Table 6 | ambiguous | High |
| 13 | Table 6 | ambiguous | Medium |
| 13 | Table 6 | ambiguous | High |
| 13 | Table 6 | ambiguous | High |
| 13 | Table 6 | ambiguous | Medium |
| 13 | Table 6 | ambiguous | Medium |
| 13 | Table 6 | ambiguous | Medium |
| 13 | Table 6 | ambiguous | Low |
| 13 | Table 6 | ambiguous | High |
| 13 | Table 6 | ambiguous | Medium |
| 13 | Table 6 | ambiguous | Medium |
| 13 | Table 6 | ambiguous | Medium |
| 13 | Table 6 | ambiguous | Medium |
| 13 | Table 6 | ambiguous | Low |
| 13 | Table 6 | ambiguous | High |
| 13 | Table 6 | ambiguous | Medium |
| 14 | Table 6 | ambiguous | 30% |
| 14 | Table 6 | ambiguous | DCF |
| 14 | Table 6 | ambiguous | 30% |
| 14 | Table 6 | ambiguous | 100% |
| 15 | Table 6 | ambiguous | 270 |
| 15 | Table 6 | ambiguous | 270 |
| 20 | Title 1 | ambiguous | Capital expenditure |

## Limits

- No pixel comparison: P4-14's baseline and threshold are separate and still open.
- Matching is by content, not position. A paragraph found nowhere or twice is reported as unmapped and is not an overflow claim, so unmapped paragraphs are a coverage gap, not a pass.
- Substitution is attributed per slide from the slide's own runs; which face carries which glyph is not measured.
- The master is synthetic and lives outside the repo; the two decks share it.
