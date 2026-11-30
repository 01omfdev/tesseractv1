"""Assemble a P3-19 session record from the cockpit's timings export."""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path

from cddw.review_cockpit.session_record import (
    SessionRecordError,
    pairs_from_cards,
    record_json,
    session_from_timings_csv,
)

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CARDS = ROOT / "eval" / "reports" / "intuit-cards.json"
DEFAULT_OUT = ROOT / "eval" / "reports" / "p3-19-record.json"


def _aware_iso(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError(f"{value!r} is not ISO 8601") from error
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise argparse.ArgumentTypeError(f"{value!r} has no UTC offset")
    return parsed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--timings", type=Path, required=True)
    parser.add_argument(
        "--cards",
        type=Path,
        default=DEFAULT_CARDS,
        help="deck JSON naming the expected (claim_id, fact_id) pairs",
    )
    parser.add_argument("--reviewer", required=True)
    parser.add_argument("--cold-start", type=_aware_iso, required=True)
    parser.add_argument("--cold-finish", type=_aware_iso, required=True)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args(argv)

    try:
        cards = json.loads(args.cards.read_text(encoding="utf-8"))
        expected = pairs_from_cards(cards)
    except (OSError, json.JSONDecodeError, SessionRecordError) as error:
        print(f"{args.cards}: {error}")
        return 2

    try:
        text = args.timings.read_text(encoding="utf-8")
        session = session_from_timings_csv(
            text,
            reviewer=args.reviewer,
            cold_started_at=args.cold_start,
            cold_finished_at=args.cold_finish,
            expected=expected,
        )
    except (OSError, SessionRecordError) as error:
        print(f"{args.timings}: {error}")
        return 2

    args.out.parent.mkdir(parents=True, exist_ok=True)
    try:
        args.out.write_text(record_json(session), encoding="utf-8")
    except OSError as error:
        print(f"{args.out}: {error}")
        return 2

    target = args.out.relative_to(ROOT) if args.out.is_relative_to(ROOT) else args.out
    cards_target = args.cards.relative_to(ROOT) if args.cards.is_relative_to(ROOT) else args.cards
    print(f"reviewer: {session.reviewer}")
    print(f"deck: {len(expected)} claim/fact pairs from {cards_target}")
    print("facts: " + ", ".join(str(fact_id) for fact_id in session.cold_read.fact_ids))
    print(f"cold read: {session.cold_read_seconds} s")
    print(
        f"cockpit: {session.cockpit_started_at.isoformat()} -> "
        f"{session.cockpit_finished_at.isoformat()} ({session.cockpit_seconds} s)"
    )
    print(f"now run scripts/timing_session.py --session {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
