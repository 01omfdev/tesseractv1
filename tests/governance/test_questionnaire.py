"""P5-15 - the questionnaire's claims are pinned to files and to the gate."""

from __future__ import annotations

from pathlib import Path

import pytest

from cddw.governance.licences import _FORBIDDEN_PACKAGES
from cddw.governance.questionnaire import (
    QuestionnaireError,
    QuestionRow,
    Status,
    forbidden_dependencies,
    parse_questionnaire,
    render_report,
    validate_rows,
)

ROOT = Path(__file__).resolve().parents[2]
DOC = ROOT / "docs" / "security" / "questionnaire.md"
REPORT = ROOT / "eval" / "reports" / "p5-questionnaire.md"
COMMITMENTS = tuple(f"B-S{number}" for number in range(1, 10))
DERIVED = (
    "Data location",
    "Encryption in transit and at rest",
    "Backups",
    "Incident response",
    "Subprocessors",
    "PII handling",
    "Vulnerability management",
    "Pen test",
    "Disaster recovery",
    "Secrets management",
)


def _rows() -> tuple[QuestionRow, ...]:
    return parse_questionnaire(DOC.read_text(encoding="utf-8"))


def _row(selector: str) -> QuestionRow:
    matches = [
        row for row in _rows() if row.control_id == selector or row.question.startswith(selector)
    ]
    assert len(matches) == 1, f"{selector} matched {len(matches)} rows"
    return matches[0]


def test_every_commitment_has_exactly_one_row() -> None:
    ids = [row.control_id for row in _rows() if row.control_id is not None]

    assert tuple(ids) == COMMITMENTS


def test_every_derived_buyer_question_has_a_row() -> None:
    for label in DERIVED:
        _row(label)


def test_every_covered_row_names_an_existing_path() -> None:
    validate_rows(_rows(), ROOT)


def test_the_forbidden_list_equals_the_gate() -> None:
    assert forbidden_dependencies(DOC.read_text(encoding="utf-8")) == _FORBIDDEN_PACKAGES


@pytest.mark.parametrize(
    "selector",
    ["B-S4", "B-S7", "B-S8", "PII handling", "Backups"],
)
def test_these_controls_are_not_marked_covered(selector: str) -> None:
    assert _row(selector).status is not Status.COVERED


def test_the_inference_route_is_partial_not_covered() -> None:
    assert _row("B-S3").status is Status.PARTIAL


def test_the_report_matches_the_questionnaire() -> None:
    assert REPORT.read_text(encoding="utf-8") == render_report(_rows())


def test_a_covered_row_without_a_path_is_refused(tmp_path: Path) -> None:
    row = QuestionRow("B-S1 test", "yes", "Not yet", Status.COVERED)

    with pytest.raises(QuestionnaireError, match="covered without an evidence path"):
        validate_rows((row,), tmp_path)


def test_a_covered_row_with_a_missing_path_is_refused(tmp_path: Path) -> None:
    row = QuestionRow("B-S1 test", "yes", "`src/not_here.py`", Status.COVERED)

    with pytest.raises(QuestionnaireError, match="does not exist"):
        validate_rows((row,), tmp_path)


def test_an_unknown_status_is_refused() -> None:
    text = (
        "| Question | Answer | Evidence | Status |\n"
        "|---|---|---|---|\n"
        "| B-S1 | not yet | Not yet | done |\n"
    )

    with pytest.raises(QuestionnaireError, match="unknown status"):
        parse_questionnaire(text)


def test_a_document_without_the_table_is_refused() -> None:
    with pytest.raises(QuestionnaireError, match="no Question/Answer/Evidence/Status table"):
        parse_questionnaire("# no table here\n")
