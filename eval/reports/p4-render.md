# P4-14 render proof (first step)

Run: 2026-11-27T05:15:53.118609+00:00.

Engine: LibreOffice 26.8.3.1 861effc5289d539f15c4c18d1ba8579ffd78728b.

A non-zero exit, a timeout, a missing PDF, a stale PDF, a page count that disagrees with the deck, or an unreadable PDF is a refusal; no receipt is written for those. `Exit` is 0 because only a zero exit returns here.

`<soffice>` is the path `recalc.find_binary` resolves; `<profile>` is a private temporary `file:///` profile removed after each run.

## p4-sections-deck.pptx

| Deck sha256 | Slides | PDF | Pages | PDF bytes | PDF sha256 | Exit |
|---|---:|---|---:|---:|---|---:|
| `66b8e3514533961f1affdf2e1ddf3cbb62e50cbc4b8ec759c41325a0bcd65f86` | 18 | p4-sections-deck.pdf | 18 | 541717 | `0866bbb4d261a2d1cb6ae54c2e14065cac073e88872c0b2f27955bc5f1ea87d5` | 0 |

Command: `<soffice> --headless --norestore -env:UserInstallation=<profile> --convert-to pdf --outdir eval/reports/render eval/reports/p4-sections-deck.pptx`

- Theme: Calibri / Calibri
- Declared on slides: `Aptos` on 16 of 18 (2 slides declare no run typeface; they inherit the theme)
- Embedded: Calibri, ArialMT, ArialUnicodeMS, Cinzel-Black
- Not in the theme: `ArialMT`, `ArialUnicodeMS`, `Cinzel-Black`
- Declared but not embedded: `Aptos` — the 16 slides that name it were drawn in substitute faces; which face carries which text is not measured here (P4-13)
- Permitted substitution (recorded): Aptos

## market-pack-intuit.pptx

| Deck sha256 | Slides | PDF | Pages | PDF bytes | PDF sha256 | Exit |
|---|---:|---|---:|---:|---|---:|
| `f48bb7390f0d8193b0d4140ef97d6992604c49c278e4102b421d76e89f967581` | 21 | market-pack-intuit.pdf | 21 | 556038 | `0fc4935b2d7ea6e50579cc2176dc4cb16d7302501e8d712836d259c1748019ac` | 0 |

Command: `<soffice> --headless --norestore -env:UserInstallation=<profile> --convert-to pdf --outdir eval/reports/render eval/reports/market-pack-intuit.pptx`

- Theme: Calibri / Calibri
- Declared on slides: `Aptos` on 16 of 21 (5 slides declare no run typeface; they inherit the theme)
- Embedded: Calibri, ArialMT, ArialUnicodeMS, Cinzel-Black
- Not in the theme: `ArialMT`, `ArialUnicodeMS`, `Cinzel-Black`
- Declared but not embedded: `Aptos` — the 16 slides that name it were drawn in substitute faces; which face carries which text is not measured here (P4-13)
- Permitted substitution (recorded): Aptos

## Limits

- No pixel baseline and no threshold: this proves the deck converts to the same number of pages, not that it looks right.
- The master lives outside the repo; the two decks share that one master.
- PDF word and glyph rendering is the engine's, not the template's.
