"""Regenerate the P5-15 questionnaire report, or fail when it is stale."""

from __future__ import annotations

import argparse
from pathlib import Path

from cddw.governance.questionnaire import (
    QuestionnaireError,
    Status,
    count_statuses,
    parse_questionnaire,
    render_report,
    validate_rows,
)

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs" / "security" / "questionnaire.md"
OUT = ROOT / "eval" / "reports" / "p5-questionnaire.md"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check", action="store_true", help="fail when the report on disk is stale"
    )
    args = parser.parse_args(argv)

    try:
        rows = parse_questionnaire(DOC.read_text(encoding="utf-8"))
        validate_rows(rows, ROOT)
        report = render_report(rows)
        if args.check:
            current = OUT.read_text(encoding="utf-8") if OUT.exists() else ""
            if current != report:
                print(f"FAIL {OUT.relative_to(ROOT)} is stale; run scripts/p5_questionnaire.py")
                return 1
        else:
            OUT.parent.mkdir(parents=True, exist_ok=True)
            OUT.write_text(report, encoding="utf-8")
    except (OSError, QuestionnaireError) as error:
        print(f"FAIL {error}")
        return 2

    counts = count_statuses(rows)
    print(
        f"{len(rows)} rows: covered {counts[Status.COVERED]}, "
        f"partial {counts[Status.PARTIAL]}, missing {counts[Status.MISSING]}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
