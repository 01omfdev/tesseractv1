"""P0-01 - the inference memo records the founder's accepted route.

The memo must stay ACCEPTED only together with the dated decision sentence; an
acceptance that names no route or data boundary is refused. The four-route
comparison and the "recommendation only" wording remain pinned.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
MEMO = ROOT / "docs" / "decisions" / "0001-inference-route.md"
ROUTES = ("azure openai", "bedrock", "vertex", "vllm")
DECISION = (
    "Founder decision 2026-11-24: local vLLM for client documents; "
    "vendor clouds not approved for client data."
)


def _text() -> str:
    return MEMO.read_text(encoding="utf-8")


def _assert_accepted(text: str) -> None:
    assert re.search(r"^Status:\s*ACCEPTED\b", text, re.MULTILINE), "the memo must be ACCEPTED"
    assert DECISION in text, "an ACCEPTED memo must carry the dated decision sentence"


def test_the_memo_exists() -> None:
    assert MEMO.is_file()


def test_the_status_is_accepted_with_the_decision() -> None:
    _assert_accepted(_text())


def test_the_owner_is_the_founder() -> None:
    assert "owner: founder" in _text().lower()


def test_all_four_routes_are_named() -> None:
    text = _text().lower()

    for route in ROUTES:
        assert route in text, f"{route} is not named"


def test_the_binding_constraint_is_stated() -> None:
    assert "client documents cannot be uploaded to a vendor cloud" in _text().lower()


def test_the_recommendation_is_marked_as_advice() -> None:
    assert "recommendation only" in _text().lower()


def test_an_open_status_would_fail_the_pin() -> None:
    with pytest.raises(AssertionError):
        _assert_accepted("Status: OPEN - founder decision\n" + DECISION + "\n")


def test_an_acceptance_without_the_decision_sentence_is_refused() -> None:
    with pytest.raises(AssertionError):
        _assert_accepted("Status: ACCEPTED - founder decision\n")
