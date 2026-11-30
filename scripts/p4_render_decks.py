"""P4-14, first step — render the two committed decks to PDF and report the proof.

This is evidence of conversion, not of visual fidelity: no pixel baseline and no
threshold are produced here. The two decks share one outside master.
"""

from __future__ import annotations

import argparse
import sys
from datetime import UTC, datetime
from pathlib import Path

from cddw.report_composer.presentation import (
    DeckInspection,
    PresentationError,
    inspect_presentation,
)
from cddw.report_composer.recalc import RecalcError, find_binary
from cddw.report_composer.render_pdf import (
    DeclaredFonts,
    RenderError,
    RenderReceipt,
    declared_fonts,
    engine_version,
    missing_fonts,
    render_deck,
)

DECKS = ("eval/reports/p4-sections-deck.pptx", "eval/reports/market-pack-intuit.pptx")
OUT_DIR = Path("eval/render")
REPORT = Path("eval/reports/p4-render.md")
# Each deck declares Aptos on its slides; the engine substitutes it every run.
# The substitution is accepted and recorded, never silent — see ``_missing_line``.
PERMITTED_MISSING = ("Aptos",)


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Render the committed decks to PDF.")
    parser.add_argument("--out", type=Path, default=REPORT, help="the markdown report")
    parser.add_argument("--render-dir", type=Path, default=OUT_DIR, help="the PDF folder")
    return parser.parse_args(argv)


def _shown_command(deck: Path, render_dir: Path) -> str:
    return " ".join(
        [
            "<soffice>",
            "--headless",
            "--norestore",
            "-env:UserInstallation=<profile>",
            "--convert-to",
            "pdf",
            "--outdir",
            render_dir.as_posix(),
            deck.as_posix(),
        ]
    )


def _declared_line(declared: DeclaredFonts, slides: int) -> str:
    named = ", ".join(f"`{face}` on {count} of {slides}" for face, count in declared.faces)
    quiet = slides - declared.slides_with_typeface
    if not named:
        return f"- Declared on slides: none ({quiet} of {slides} slides name no run typeface)"
    if quiet == 0:
        return f"- Declared on slides: {named}"
    noun = "slide" if quiet == 1 else "slides"
    verb = "declares" if quiet == 1 else "declare"
    pronoun = "it inherits" if quiet == 1 else "they inherit"
    head = f"- Declared on slides: {named} ({quiet} {noun} {verb} no run typeface;"
    return f"{head} {pronoun} the theme)"


def _missing_line(declared: DeclaredFonts, embedded: tuple[str, ...]) -> str:
    missing = missing_fonts(declared, embedded)
    if not missing:
        return "- Declared but not embedded: none — every face named on a slide is embedded"
    counts = dict(declared.faces)
    if len(missing) == 1:
        face = missing[0]
        total = counts[face]
        noun = "slide" if total == 1 else "slides"
        verb = "names" if total == 1 else "name"
        auxiliary = "was" if total == 1 else "were"
        detail = (
            f"`{face}` — the {total} {noun} that {verb} it {auxiliary} drawn in substitute faces"
        )
    else:
        names = ", ".join(f"`{face}`" for face in missing)
        detail = f"{names} — the slides that name them were drawn in substitute faces"
    return (
        f"- Declared but not embedded: {detail}; "
        "which face carries which text is not measured here (P4-13)"
    )


def _fonts(
    inspection: DeckInspection, receipt: RenderReceipt, declared: DeclaredFonts
) -> list[str]:
    fonts = inspection.fonts
    theme = [name for name in (fonts.major, fonts.minor) if name] if fonts is not None else []
    known = {name.casefold() for name in theme}
    outside = [name for name in receipt.fonts if name.casefold() not in known]
    return [
        f"- Theme: {fonts.major or '—'} / {fonts.minor or '—'}" if fonts else "- Theme: none",
        _declared_line(declared, len(inspection.slides)),
        "- Embedded: " + (", ".join(receipt.fonts) if receipt.fonts else "none"),
        "- Not in the theme: "
        + (", ".join(f"`{name}`" for name in outside) if outside else "none"),
        _missing_line(declared, receipt.fonts),
        "- Permitted substitution (recorded): "
        + (", ".join(receipt.substituted) if receipt.substituted else "none"),
    ]


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    try:
        binary = find_binary()
    except RecalcError as error:
        print(f"refused: {error}")
        return 1
    args.render_dir.mkdir(parents=True, exist_ok=True)
    version = engine_version(binary)
    sections: list[str] = []
    for name in DECKS:
        deck = Path(name)
        try:
            inspection = inspect_presentation(deck)
            receipt = render_deck(
                deck, args.render_dir, binary=binary, permitted_missing=PERMITTED_MISSING
            )
            declared = declared_fonts(deck)
        except (PresentationError, RenderError) as error:
            print(f"refused: {error}")
            return 1
        sections += [
            f"## {deck.name}",
            "",
            "| Deck sha256 | Slides | PDF | Pages | PDF bytes | PDF sha256 | Exit |",
            "|---|---:|---|---:|---:|---|---:|",
            (
                f"| `{receipt.pptx_sha256}` | {receipt.slide_count} | {receipt.pdf_name} | "
                f"{receipt.pdf_pages} | {receipt.pdf_bytes} | `{receipt.pdf_sha256}` | 0 |"
            ),
            "",
            f"Command: `{_shown_command(deck, args.render_dir)}`",
            "",
            *_fonts(inspection, receipt, declared),
            "",
        ]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        "\n".join(
            [
                "# P4-14 render proof (first step)",
                "",
                f"Run: {datetime.now(UTC).isoformat()}.",
                "",
                f"Engine: {version}.",
                "",
                "A non-zero exit, a timeout, a missing PDF, a stale PDF, a page count that "
                "disagrees with the deck, or an unreadable PDF is a refusal; no receipt is "
                "written for those. `Exit` is 0 because only a zero exit returns here.",
                "",
                "`<soffice>` is the path `recalc.find_binary` resolves; `<profile>` is a "
                "private temporary `file:///` profile removed after each run.",
                "",
                *sections,
                "## Limits",
                "",
                "- No pixel baseline and no threshold: this proves the deck converts to the "
                "same number of pages, not that it looks right.",
                "- The master lives outside the repo; the two decks share that one master.",
                "- PDF word and glyph rendering is the engine's, not the template's.",
                "",
            ]
        ),
        encoding="utf-8",
    )
    print(f"rendered {len(DECKS)} deck(s) -> {args.out.as_posix()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
