"""Evaluate a two-condition timing session and write its record (P3-19)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from pydantic import ValidationError

from cddw.review_cockpit.session import TimingSession, render_markdown

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT = ROOT / "eval" / "reports" / "p3-19-session.md"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args(argv)

    try:
        raw = json.loads(args.session.read_text(encoding="utf-8"))
        session = TimingSession.model_validate(raw)
    except (OSError, json.JSONDecodeError, ValidationError) as error:
        print(f"{args.session}: {error}")
        return 2

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(render_markdown(session), encoding="utf-8")

    target = args.out.relative_to(ROOT) if args.out.is_relative_to(ROOT) else args.out
    print(
        f"cockpit {session.cockpit_seconds}s ({session.ratio_percent}% of cold read), "
        f"cold read {session.cold_read_seconds}s -> {target}"
    )
    return 0 if session.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
