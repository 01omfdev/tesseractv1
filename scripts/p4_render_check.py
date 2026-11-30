"""P4-13 — render the committed decks and check overflow, blank slides and fonts.

The two decks name ``Aptos`` on their native slides and this machine has no
Aptos, so the render's refusal is met with a named permission rather than
silence: the substitution is recorded in the receipt and in the report.
"""

from __future__ import annotations

import argparse
import sys
from datetime import UTC, datetime
from pathlib import Path

from cddw.report_composer.presentation import PresentationError
from cddw.report_composer.recalc import RecalcError, find_binary
from cddw.report_composer.render_check import RenderCheck, RenderCheckError, check_render
from cddw.report_composer.render_pdf import RenderError, engine_version, render_deck

DECKS = ("eval/reports/p4-sections-deck.pptx", "eval/reports/market-pack-intuit.pptx")
PERMITTED_MISSING = ("Aptos",)
OUT_DIR = Path("eval/render")
REPORT = Path("eval/reports/p4-render-check.md")


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Check the rendered decks.")
    parser.add_argument("--out", type=Path, default=REPORT, help="the markdown report")
    parser.add_argument("--render-dir", type=Path, default=OUT_DIR, help="the PDF folder")
    return parser.parse_args(argv)


def _joined(names: tuple[str, ...]) -> str:
    return ", ".join(f"`{name}`" for name in names) if names else "—"


def _slide_rows(check: RenderCheck) -> list[str]:
    rows = [
        "| Slide | Declared on slide | Used by the page | Declared, not used | Outside theme |",
        "|---:|---|---|---|---|",
    ]
    for page in check.pages:
        rows.append(
            f"| {page.slide} | {_joined(page.declared_fonts)} | {_joined(page.used_fonts)} | "
            f"{_joined(page.substituted)} | {_joined(page.outside_theme)} |"
        )
    return rows


def _overflow_rows(check: RenderCheck) -> list[str]:
    rows = [
        "| Slide | Kind | Shape | Text | Shape/page box | Text box | Edges |",
        "|---:|---|---|---|---|---|---|",
    ]
    for item in check.overflow:
        expected = (
            f"{item.expected.x0:.1f},{item.expected.top:.1f} → "
            f"{item.expected.x1:.1f},{item.expected.bottom:.1f}"
        )
        actual = (
            f"{item.actual.x0:.1f},{item.actual.top:.1f} → "
            f"{item.actual.x1:.1f},{item.actual.bottom:.1f}"
        )
        shown = item.text.replace("|", "\\|")
        rows.append(
            f"| {item.slide} | {item.kind.value} | {item.name or '—'} | {shown} | "
            f"{expected} | {actual} | {', '.join(item.edges)} |"
        )
    return rows


def _unmapped_rows(check: RenderCheck) -> list[str]:
    rows = ["| Slide | Shape | Reason | Paragraph |", "|---:|---|---|---|"]
    for item in check.unmapped:
        shown = item.text.replace("|", "\\|")
        rows.append(f"| {item.slide} | {item.name or '—'} | {item.reason.value} | {shown} |")
    return rows


def _section(deck: Path, check: RenderCheck, permitted: tuple[str, ...]) -> list[str]:
    substituted = check.substituted_slides
    resolved = sum(page.mapped for page in check.pages)
    paragraphs = resolved + len(check.unmapped)
    blank = check.blank_pages
    return [
        f"## {deck.name}",
        "",
        "| Slides | Pages | Mapped paragraphs | Unmapped | Overflow | Blank | Substituted slides |",
        "|---:|---:|---:|---:|---:|---:|---:|",
        (
            f"| {check.slide_count} | {check.pdf_pages} | {resolved} of {paragraphs} | "
            f"{len(check.unmapped)} | {len(check.overflow)} | {len(blank)} | {len(substituted)} |"
        ),
        "",
        f"- Theme fonts: {_joined(check.theme_fonts)}",
        f"- Permitted substitution: {_joined(permitted)} — declared on the native slides, "
        "not installed on this machine; recorded here, not ignored.",
        f"- Shapes without readable geometry (not checked): {len(check.unresolved_shapes)}",
        f"- Blank slides: {', '.join(str(n) for n in blank) if blank else 'none'}",
        f"- Overflow: {len(check.overflow)} defect(s)",
        "",
        *_slide_rows(check),
        "",
        "### Overflow",
        "",
        *(_overflow_rows(check) if check.overflow else ["None."]),
        "",
        "### Unmapped paragraphs",
        "",
        *(
            _unmapped_rows(check)
            if check.unmapped
            else ["None — every checked paragraph was found exactly once."]
        ),
        "",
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
    failed = False
    for name in DECKS:
        deck = Path(name)
        try:
            receipt = render_deck(
                deck,
                args.render_dir,
                binary=binary,
                permitted_missing=PERMITTED_MISSING,
            )
            check = check_render(deck, args.render_dir / receipt.pdf_name)
        except (PresentationError, RenderError, RenderCheckError) as error:
            print(f"refused: {error}")
            return 1
        failed = failed or not check.ok
        sections += _section(deck, check, receipt.substituted)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        "\n".join(
            [
                "# P4-13 render check",
                "",
                f"Run: {datetime.now(UTC).isoformat()}.",
                "",
                f"Engine: {version}.",
                "",
                "A slide is blank when its page carries no text and no vector or image content. "
                "Overflow is a mapped paragraph outside its shape by more than "
                "2.0 pt, or any glyph outside the page by more than 0.5 pt. Substitution is a "
                "typeface declared by a slide's own runs that the page does not use; an "
                "inherited face is not a declaration.",
                "",
                *sections,
                "## Limits",
                "",
                "- No pixel comparison: P4-14's baseline and threshold are separate and still "
                "open.",
                "- Matching is by content, not position. A paragraph found nowhere or twice is "
                "reported as unmapped and is not an overflow claim, so unmapped paragraphs are "
                "a coverage gap, not a pass.",
                "- Substitution is attributed per slide from the slide's own runs; which face "
                "carries which glyph is not measured.",
                "- The master is synthetic and lives outside the repo; the two decks share it.",
                "",
            ]
        ),
        encoding="utf-8",
    )
    print(f"checked {len(DECKS)} deck(s) -> {args.out.as_posix()}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
