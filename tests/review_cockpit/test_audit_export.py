"""P0-13 / B-C4 — the export summary names its rehearsal rows.

Offline: no database and no connection file are touched, so these tests never
skip. The only-test-actor case is the negative proof of the split: zero review
rows, and the export says so rather than reading as reviewer evidence.
"""

from __future__ import annotations

import hashlib
import runpy
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from cddw.review_cockpit import ActionKind, ProposedAction, ReviewAction
from cddw.review_cockpit.actions import _action_id

ROOT = Path(__file__).resolve().parents[2]
_EXPORT = runpy.run_path(str(ROOT / "scripts" / "audit_export.py"))
_summary = _EXPORT["_summary"]
ExportResult = _EXPORT["ExportResult"]
actions_csv = _EXPORT["actions_csv"]

AT = datetime(2026, 11, 23, 12, 0, tzinfo=UTC)


def make_action(actor: str) -> ReviewAction:
    claim = uuid4()
    return ReviewAction(
        action_id=_action_id(
            claim, ActionKind.APPROVE, actor, AT, ProposedAction.APPROVE, (), (), None, None
        ),
        claim_id=claim,
        action=ActionKind.APPROVE,
        actor=actor,
        at=AT,
        proposed=ProposedAction.APPROVE,
        evidence_fact_ids=(),
        flag_ids=(),
    )


def summary_for(actions: tuple[ReviewAction, ...]) -> str:
    text = actions_csv(actions)
    result = ExportResult(
        actions=actions,
        csv_text=text,
        sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(),
    )
    return _summary(
        run_at=AT,
        output=ROOT / "eval" / "reports" / "p0-audit-export.csv",
        result=result,
        claims=tuple(action.claim_id for action in actions),
    )


def test_the_summary_splits_test_rows_from_non_test_rows() -> None:
    page = summary_for((make_action("test-insert"), make_action("omfdev")))

    assert "| Actor | Rows |" in page
    assert "| test-insert | 1 |" in page
    assert "| omfdev | 1 |" in page
    assert (
        "Rehearsal rows: 1 of 2 are test artefacts (actor LIKE 'test-%'); non-test rows: 1." in page
    )
    assert "1 of 2 rows are test scaffolding and must not be read as review evidence." in page


def test_a_summary_with_only_test_rows_says_zero_non_test_rows() -> None:
    page = summary_for((make_action("test-insert"), make_action("test-update")))

    assert "| test-insert | 1 |" in page
    assert "| test-update | 1 |" in page
    assert "non-test rows: 0." in page
    assert "2 of 2 rows are test scaffolding and must not be read as review evidence." in page


def test_a_summary_without_test_rows_omits_the_scaffolding_clause() -> None:
    page = summary_for((make_action("omfdev"), make_action("alice")))

    assert (
        "Rehearsal rows: 0 of 2 are test artefacts (actor LIKE 'test-%'); non-test rows: 2."
    ) in page
    assert "This export is not itself a review session." in page
    assert "test scaffolding" not in page


def test_every_summary_says_a_non_test_row_is_not_a_reviewer_decision() -> None:
    cases = (
        (make_action("test-insert"), make_action("omfdev")),
        (make_action("test-insert"), make_action("test-update")),
        (make_action("omfdev"), make_action("alice")),
        (),
    )
    for actions in cases:
        page = summary_for(actions)
        assert (
            "A non-test row is not by itself a reviewer decision; the actors table "
            "above and the runbook decide which rows count as evidence."
        ) in page
