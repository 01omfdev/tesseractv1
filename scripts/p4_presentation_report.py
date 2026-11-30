"""P4-09 — inspect a buyer presentation master and write the structure report."""

from __future__ import annotations

import argparse
import sys
from datetime import UTC, datetime
from pathlib import Path

from cddw.report_composer.presentation import (
    PresentationError,
    inspect_presentation,
    render_markdown,
)


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Inspect a buyer PPTX master, read-only.")
    parser.add_argument("--pptx", required=True, type=Path, help="the deck to inspect")
    parser.add_argument("--out", required=True, type=Path, help="the markdown report to write")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    try:
        inspection = inspect_presentation(args.pptx)
    except PresentationError as error:
        print(f"refused: {error}")
        return 1
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        render_markdown(inspection, run_at=datetime.now(UTC).isoformat()),
        encoding="utf-8",
    )
    print(
        f"{inspection.basename}: {len(inspection.slides)} slide(s), "
        f"{len(inspection.layouts)} layout(s), {len(inspection.masters)} master(s), "
        f"{inspection.media_count} media, {inspection.notes_count} note(s) -> {args.out.name}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
