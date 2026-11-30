"""P4-10 — append sections to a copy of a buyer deck.

Usage: ``uv run python scripts/p4_sections.py --template PATH --out PATH --spec spec.json``
where ``spec.json`` is a JSON list of ``{"layout", "title", "bullets"}`` objects.
One line per appended slide is printed, then the receipt summary. A refusal
prints its stable code to stderr and exits 1.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from cddw.report_composer.deck_sections import (
    DeckSection,
    DeckSectionError,
    append_sections,
)


def _sections(spec: Path) -> list[DeckSection]:
    raw: Any = json.loads(spec.read_text(encoding="utf-8"))
    if not isinstance(raw, list) or not raw:
        raise ValueError("the spec must be a non-empty JSON list")
    sections: list[DeckSection] = []
    for item in raw:
        if not isinstance(item, dict):
            raise ValueError("every spec item must be a JSON object")
        layout = item.get("layout")
        title = item.get("title")
        bullets = item.get("bullets")
        if not isinstance(layout, str) or not isinstance(title, str):
            raise ValueError("every spec item needs string 'layout' and 'title'")
        if not isinstance(bullets, list) or not all(isinstance(b, str) for b in bullets):
            raise ValueError("every spec item needs a list of strings in 'bullets'")
        sections.append(DeckSection(layout=layout, title=title, bullets=tuple(bullets)))
    return sections


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Append sections to a copy of a PPTX deck.")
    parser.add_argument("--template", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--spec", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        sections = _sections(args.spec)
    except (OSError, ValueError, json.JSONDecodeError) as error:
        print(f"spec_invalid: {error}", file=sys.stderr)
        return 1
    try:
        receipt = append_sections(args.template, args.out, sections)
    except DeckSectionError as error:
        print(str(error).split(":", 1)[0], file=sys.stderr)
        return 1
    for slide in receipt.appended:
        print(
            f"{slide.position} {slide.part} {slide.layout} -> "
            f"{slide.layout_part} ({slide.geometry_source})"
        )
    print(f"template {receipt.source_name} sha256 {receipt.source_sha256}")
    print(f"output {receipt.output_name} sha256 {receipt.output_sha256}")
    print(f"slides {receipt.slides_before} -> {receipt.slides_after}")
    print(f"rewritten {', '.join(receipt.rewritten_parts)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
