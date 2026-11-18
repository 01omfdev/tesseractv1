"""P5-15 - read the security questionnaire as data.

The markdown table in ``docs/security/questionnaire.md`` is the source of truth.
This module parses it, refuses an unknown status or a covered row with no
existing evidence path, and renders the deterministic report the tests compare
against. It does not decide whether an answer is true; it makes a false claim
visible as a missing path or a changed count.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

_TABLE_HEADER = ("Question", "Answer", "Evidence", "Status")
_BACKTICK = re.compile(r"`([^`]+)`")
_CONTROL = re.compile(r"^B-S[1-9]\b")
_FORBIDDEN_PREFIX = "forbidden dependencies"


class QuestionnaireError(ValueError):
    """The questionnaire or its evidence does not meet the published contract."""


class Status(StrEnum):
    COVERED = "covered"
    PARTIAL = "partial"
    MISSING = "missing"


@dataclass(frozen=True)
class QuestionRow:
    question: str
    answer: str
    evidence: str
    status: Status

    @property
    def control_id(self) -> str | None:
        """The B-Sn label when the question is a BENCHMARK commitment."""
        match = _CONTROL.match(self.question)
        return None if match is None else match.group(0)


def _cells(line: str) -> tuple[str, ...]:
    stripped = line.strip()
    if not stripped.startswith("|"):
        return ()
    return tuple(cell.strip() for cell in stripped.strip("|").split("|"))


def _is_separator(line: str) -> bool:
    cells = _cells(line)
    return bool(cells) and all(cell and set(cell) <= {"-", ":", " "} for cell in cells)


def parse_questionnaire(text: str) -> tuple[QuestionRow, ...]:
    """Every data row of the Question/Answer/Evidence/Status table, in order."""
    lines = text.splitlines()
    start: int | None = None
    for index in range(len(lines) - 1):
        if _cells(lines[index]) == _TABLE_HEADER and _is_separator(lines[index + 1]):
            start = index + 2
            break
    if start is None:
        raise QuestionnaireError("no Question/Answer/Evidence/Status table found")

    rows: list[QuestionRow] = []
    for number, line in enumerate(lines[start:], start=start + 1):
        if not _cells(line):
            break
        cells = _cells(line)
        if len(cells) != len(_TABLE_HEADER):
            raise QuestionnaireError(
                f"line {number}: expected {len(_TABLE_HEADER)} cells, got {len(cells)}"
            )
        question, answer, evidence, status_text = cells
        try:
            status = Status(status_text.lower())
        except ValueError as error:
            raise QuestionnaireError(f"line {number}: unknown status {status_text!r}") from error
        rows.append(QuestionRow(question=question, answer=answer, evidence=evidence, status=status))
    if not rows:
        raise QuestionnaireError("the questionnaire table has no rows")
    return tuple(rows)


def evidence_paths(evidence: str) -> tuple[str, ...]:
    """Backticked repository paths named as evidence."""
    return tuple(
        token.strip()
        for token in _BACKTICK.findall(evidence)
        if "/" in token or token == ".gitignore"
    )


def validate_rows(rows: Iterable[QuestionRow], root: Path) -> None:
    """Refuse a covered row with no path, or a path that is not on disk."""
    for row in rows:
        paths = evidence_paths(row.evidence)
        if row.status is Status.COVERED and not paths:
            raise QuestionnaireError(f"{row.question}: covered without an evidence path")
        for path in paths:
            if not (root / path).is_file():
                raise QuestionnaireError(f"{row.question}: evidence path {path} does not exist")


def count_statuses(rows: Iterable[QuestionRow]) -> dict[Status, int]:
    counts = {status: 0 for status in Status}
    for row in rows:
        counts[row.status] += 1
    return counts


def forbidden_dependencies(text: str) -> frozenset[str]:
    """The package names the doc says the licence gate fails on."""
    for line in text.splitlines():
        if not line.strip().lower().startswith(_FORBIDDEN_PREFIX):
            continue
        _, _, rest = line.partition(":")
        names = {token.strip().strip("`.").lower() for token in rest.replace(";", ",").split(",")}
        names.discard("")
        if not names:
            raise QuestionnaireError("the forbidden dependency list is empty")
        return frozenset(names)
    raise QuestionnaireError("no 'Forbidden dependencies:' line found")


def render_report(rows: tuple[QuestionRow, ...]) -> str:
    """The report, deterministic so a stale copy fails the test."""
    counts = count_statuses(rows)
    lines = [
        "# P5-15 security questionnaire report",
        "",
        "Generated from `docs/security/questionnaire.md` by `scripts/p5_questionnaire.py`;",
        "do not edit by hand.",
        "",
        "| Status | Rows |",
        "|---|---:|",
        f"| covered | {counts[Status.COVERED]} |",
        f"| partial | {counts[Status.PARTIAL]} |",
        f"| missing | {counts[Status.MISSING]} |",
        f"| **total** | **{len(rows)}** |",
        "",
        "| Question | Status | Evidence |",
        "|---|---|---|",
    ]
    for row in rows:
        lines.append(f"| {row.question} | {row.status.value} | {row.evidence} |")
    return "\n".join(lines) + "\n"

# Questionnaire version management
QUESTIONNAIRE_VERSIONS = ["v1.0", "v1.1", "v2.0", "v2.1"]
