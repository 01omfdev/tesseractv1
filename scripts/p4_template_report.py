"""P4-01 — inspect a buyer workbook template and write the structure report."""

from __future__ import annotations

import argparse
import sys
from datetime import UTC, datetime
from pathlib import Path

from cddw.report_composer.template import TemplateError, inspect_workbook, render_markdown


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Inspect a buyer XLSX template, read-only.")
    parser.add_argument("--xlsx", required=True, type=Path, help="the template to inspect")
    parser.add_argument("--out", required=True, type=Path, help="the markdown report to write")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    try:
        inspection = inspect_workbook(args.xlsx)
    except TemplateError as error:
        print(f"refused: {error}")
        return 1
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        render_markdown(inspection, run_at=datetime.now(UTC).isoformat()),
        encoding="utf-8",
    )
    merged = sum(len(sheet.merged_ranges) for sheet in inspection.sheets)
    print(
        f"{inspection.basename}: {inspection.sheet_count} sheet(s), "
        f"{len(inspection.defined_names)} defined name(s), "
        f"{len(inspection.formulas)} formula(s), {merged} merged range(s), "
        f"{len(inspection.charts)} chart(s) -> {args.out.name}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
