"""P0-13 — export the PostgreSQL audit journal as one CSV plus a summary.

The export is scoped: it takes the engagement's claim ids and refuses when the
journal holds an action for any claim outside that set, so a run cannot silently
widen past the claims it was given. Rows are written one per action in time
order, using the JSONL journal's own ``actions_csv`` so both backends export the
same columns. The connection URL is read from the environment file and never
printed. A rehearsal export is not the D8 review session.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

from cddw.review_cockpit import JournalError, PgActionJournal, ReviewAction, actions_csv

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT = ROOT / "eval" / "reports" / "p0-audit-export.csv"


class ExportError(RuntimeError):
    """The journal cannot be exported for the supplied claims."""


@dataclass(frozen=True)
class ExportResult:
    actions: tuple[ReviewAction, ...]
    csv_text: str
    sha256: str


def load_claims(path: Path) -> tuple[UUID, ...]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ExportError(f"{path}: {error}") from error
    if not isinstance(data, list) or not all(isinstance(item, str) for item in data):
        raise ExportError(f"{path}: the claims file must be a JSON array of id strings")
    claims: list[UUID] = []
    for item in data:
        try:
            claims.append(UUID(item))
        except ValueError as error:
            raise ExportError(f"{path}: {item!r} is not a UUID") from error
    return tuple(dict.fromkeys(claims))


def export_actions(journal: PgActionJournal, claim_ids: Iterable[UUID]) -> ExportResult:
    """Every journal row, provided the supplied claims cover every claim in it."""
    allowed = set(claim_ids)
    outside = sorted(str(claim) for claim in journal.claim_ids() if claim not in allowed)
    if outside:
        raise ExportError(
            "the journal holds actions for claim(s) outside the supplied set: " + ", ".join(outside)
        )
    actions = journal.load(allowed)
    text = actions_csv(actions)
    return ExportResult(
        actions=actions,
        csv_text=text,
        sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(),
    )


def _summary(
    *,
    run_at: datetime,
    output: Path,
    result: ExportResult,
    claims: tuple[UUID, ...],
) -> str:
    kinds = Counter(action.action.value for action in result.actions)
    actors = Counter(action.actor for action in result.actions)
    total = len(result.actions)
    test_rows = sum(count for actor, count in actors.items() if actor.startswith("test-"))
    relative = output.relative_to(ROOT) if output.is_relative_to(ROOT) else output
    lines = [
        "# P0-13 — the audit journal exported",
        "",
        f"Run {run_at.isoformat()}. Supplied claim ids: {len(claims)}.",
        "",
        "| Reading | Value |",
        "|---|---|",
        f"| journal rows exported | {total} |",
        f"| distinct claims | {len({action.claim_id for action in result.actions})} |",
        f"| distinct actors | {len(actors)} |",
        f"| CSV | `{relative}` |",
        f"| CSV sha256 | `{result.sha256}` |",
        "",
        "| Action | Rows |",
        "|---|---:|",
    ]
    for kind in ("approve", "override", "send_back"):
        lines.append(f"| {kind} | {kinds.get(kind, 0)} |")
    lines += [
        "",
        "| Actor | Rows |",
        "|---|---:|",
    ]
    for actor in sorted(actors):
        lines.append(f"| {actor} | {actors[actor]} |")
    lines += [
        "",
        f"Rehearsal rows: {test_rows} of {total} are test artefacts "
        f"(actor LIKE 'test-%'); non-test rows: {total - test_rows}.",
        "",
        "A non-test row is not by itself a reviewer decision; the actors table above "
        "and the runbook decide which rows count as evidence.",
        "",
        'Rows are one per action in time order (`ORDER BY "at", action_id`), with '
        "the same ten columns the JSONL journal exports. The supplied claims must "
        "cover every claim the journal holds; an action for a claim outside the set "
        "refuses the run rather than being dropped or appended silently.",
        "",
    ]
    if test_rows:
        lines.append(
            "This export is not itself a review session; "
            f"{test_rows} of {total} rows are test scaffolding and must not be read "
            "as review evidence."
        )
    else:
        lines.append("This export is not itself a review session.")
    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--actions", choices=("postgres",), default="postgres")
    parser.add_argument("--claims", type=Path, required=True, metavar="IDS-JSON")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args(argv)

    try:
        claims = load_claims(args.claims)
        journal = PgActionJournal()
        result = export_actions(journal, claims)
    except (ExportError, JournalError) as error:
        print(f"FAIL {error}")
        return 2

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(result.csv_text, encoding="utf-8", newline="")
    summary = args.out.with_name("p0-audit-export.md")
    summary.write_text(
        _summary(
            run_at=datetime.now(UTC),
            output=args.out,
            result=result,
            claims=claims,
        ),
        encoding="utf-8",
    )
    kinds = Counter(action.action.value for action in result.actions)
    print(
        f"exported {len(result.actions)} action(s): "
        + ", ".join(f"{kind}={count}" for kind, count in sorted(kinds.items()))
    )
    print(f"sha256 {result.sha256}")
    print(f"wrote {args.out} and {summary.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
