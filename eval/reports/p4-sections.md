# P4-10 section builder — live append to the synthetic master

Run: 2026-11-25T05:29:24Z.

Input: `Synthetic_Market_DD_Presentation_Master.pptx`, 16 slides.
Output: `p4-sections-deck.pptx`, 18 slides, 85,123 bytes.

| Item | Value |
|---|---|
| Template sha256 | `cee89ad29c0d6d81330936fe5681d58447f395f5e23d38cdf313e66dc9313874` |
| Output sha256 | `66b8e3514533961f1affdf2e1ddf3cbb62e50cbc4b8ec759c41325a0bcd65f86` |
| Slides | 16 → 18 |
| Template sha256 after the run | unchanged |
| Original entries | 77; 74 byte-identical, 3 rewritten |
| Slide overrides in `[Content_Types].xml` | 16 → 18 |

## Appended slides

| Position | Part | Layout | Layout part | Geometry source |
|---:|---|---|---|---|
| 17 | `ppt/slides/slide17.xml` | Title Slide | `ppt/slideLayouts/slideLayout1.xml` | layout |
| 18 | `ppt/slides/slide18.xml` | Title and Content | `ppt/slideLayouts/slideLayout2.xml` | master |

Both slides carry the layout's placeholder type and `idx`, and an explicit
`a:xfrm`. Slide 17 takes its geometry from layout 1
(`ctrTitle` 685800, 2130425, 7772400, 1470025; `subTitle` 1371600, 3886200,
6400800, 1752600). Layout 2 carries no placeholder geometry, so slide 18 takes
the master's title and body geometry (457200, 274638, 8229600, 1143000 and
457200, 1600200, 8229600, 4525963), which is why its source reads `master`.

Each new slide's relationship targets its chosen layout; the `p:sldId`
(272, 273) and `r:id` (`rId272`, `rId273`) numbers continue past the deck's
maximum, and the presentation relationship and content-type override were
appended for both parts.

## Rewritten parts

```
ppt/presentation.xml
ppt/_rels/presentation.xml.rels
[Content_Types].xml
```

Every other entry was copied with its original `ZipInfo` and bytes, in the
original order. The run read the output back before succeeding: all originals
identical, each new slide's text exact (`&` and `<` escaped on write and read
back), each slide relationship on target, id numbering continuing, the
override count 16 → 18, and `cddw.report_composer.presentation.inspect_presentation`
returns 18 slides. A second run to a temporary output produced the same sha256,
so the package bytes are deterministic.

`p:sldSz` was copied verbatim — the deck keeps `type="screen4x3"` beside its
12191695 × 6858000 EMU dimensions — and `p:notesSz` was untouched.

## Named limits

- `docProps/app.xml` is not rewritten: its `<Slides>` counter still reads 0
  while the package now holds 18 slides. It is byte-identical to the template's.
- No render proof: the slide XML is structurally valid and read back, but no
  application has opened it. Rendering fidelity is P4-14.
- Bullet characters, indentation and font sizes are not written; the body
  paragraphs rely on the layout/master list styling. Their on-screen result is
  not asserted here.
- The deck is the synthetic master, so P0-04 and D3 stay open; no client deck
  and no real engagement section map exists yet.
- The writer appends only; it does not reorder, rewrite or delete the deck's
  existing 16 slides, notes, layouts or masters.
