"""P3-19 — the two-condition timing session record."""

from __future__ import annotations

import importlib.util
import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import ModuleType
from uuid import UUID

import pytest
from pydantic import ValidationError

from cddw.review_cockpit.session import (
    ColdRead,
    FactReview,
    TimingSession,
    render_markdown,
)

ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = ROOT / "scripts" / "timing_session.py"
REVIEWER = "dana"
FACTS = tuple(UUID(int=100 + number) for number in range(10))
COLD_START = datetime(2026, 11, 21, 8, 0, tzinfo=UTC)
COCKPIT_START = datetime(2026, 11, 21, 9, 0, tzinfo=UTC)


def cold_read(
    *,
    seconds: int = 1200,
    reviewer: str = REVIEWER,
    facts: tuple[UUID, ...] = FACTS,
    start: datetime = COLD_START,
) -> ColdRead:
    return ColdRead(
        reviewer=reviewer,
        started_at=start,
        finished_at=start + timedelta(seconds=seconds),
        fact_ids=facts,
    )


def reviews(
    *,
    seconds_each: int = 30,
    gap: int = 5,
    reviewer: str = REVIEWER,
    facts: tuple[UUID, ...] = FACTS,
) -> tuple[FactReview, ...]:
    rows: list[FactReview] = []
    opened = COCKPIT_START
    for fact in facts:
        rows.append(
            FactReview(
                fact_id=fact,
                reviewer=reviewer,
                opened_at=opened,
                action_at=opened + timedelta(seconds=seconds_each),
            )
        )
        opened += timedelta(seconds=seconds_each + gap)
    return tuple(rows)


def session_with(*, cockpit_seconds: int, cold_seconds: int) -> TimingSession:
    """A valid session whose wall-clock totals are exactly the two numbers."""
    rows: list[FactReview] = []
    opened = COCKPIT_START
    for index, fact in enumerate(FACTS):
        last = index == len(FACTS) - 1
        action_at = COCKPIT_START + timedelta(seconds=cockpit_seconds) if last else opened
        rows.append(
            FactReview(fact_id=fact, reviewer=REVIEWER, opened_at=opened, action_at=action_at)
        )
        opened = action_at
    return TimingSession(
        cold_read=cold_read(seconds=cold_seconds),
        facts=tuple(rows),
    )


def test_a_session_meeting_both_conditions_passes() -> None:
    session = TimingSession(cold_read=cold_read(), facts=reviews())

    assert session.cockpit_seconds == 345
    assert session.cold_read_seconds == 1200
    assert session.ratio_percent == Decimal("28.8")
    assert session.within_ten_minutes
    assert session.within_half_of_cold_read
    assert session.passed


def test_exactly_ten_minutes_passes() -> None:
    session = session_with(cockpit_seconds=600, cold_seconds=1200)

    assert session.within_ten_minutes
    assert session.ratio_percent == Decimal("50.0")
    assert session.within_half_of_cold_read
    assert session.passed


def test_one_second_over_ten_minutes_fails() -> None:
    session = session_with(cockpit_seconds=601, cold_seconds=2400)

    assert not session.within_ten_minutes
    assert session.within_half_of_cold_read
    assert not session.passed


def test_exactly_half_the_cold_read_passes() -> None:
    session = session_with(cockpit_seconds=590, cold_seconds=1180)

    assert session.ratio_percent == Decimal("50.0")
    assert session.within_half_of_cold_read
    assert session.passed


def test_above_half_the_cold_read_fails_even_under_ten_minutes() -> None:
    session = session_with(cockpit_seconds=581, cold_seconds=1160)

    assert session.within_ten_minutes
    assert session.ratio_percent == Decimal("50.1")
    assert not session.within_half_of_cold_read
    assert not session.passed


def test_a_fraction_of_a_second_cannot_pass_the_ten_minute_gate() -> None:
    times = COCKPIT_START + timedelta(seconds=600, microseconds=400)
    rows = tuple(
        FactReview(
            fact_id=fact,
            reviewer=REVIEWER,
            opened_at=COCKPIT_START,
            action_at=times if index == len(FACTS) - 1 else COCKPIT_START,
        )
        for index, fact in enumerate(FACTS)
    )
    session = TimingSession(cold_read=cold_read(seconds=2400), facts=rows)

    assert session.cockpit_seconds == 601
    assert not session.within_ten_minutes


def test_the_cold_read_is_rounded_down() -> None:
    cold = ColdRead(
        reviewer=REVIEWER,
        started_at=COLD_START,
        finished_at=COLD_START + timedelta(seconds=1200, microseconds=900),
        fact_ids=FACTS,
    )

    assert cold.seconds == 1200


def test_nine_facts_are_refused() -> None:
    with pytest.raises(ValidationError, match="exactly 10 facts"):
        TimingSession(cold_read=cold_read(facts=FACTS[:9]), facts=reviews(facts=FACTS[:9]))


def test_eleven_facts_are_refused() -> None:
    extra = (*FACTS, UUID(int=999))
    with pytest.raises(ValidationError, match="exactly 10 facts"):
        TimingSession(cold_read=cold_read(facts=extra), facts=reviews(facts=extra))


def test_a_repeated_fact_is_refused() -> None:
    facts = (*FACTS[:9], FACTS[0])
    with pytest.raises(ValidationError, match="distinct facts"):
        cold_read(facts=facts)
    with pytest.raises(ValidationError, match="each fact once"):
        TimingSession(cold_read=cold_read(), facts=reviews(facts=facts))


def test_both_conditions_must_cover_the_same_facts() -> None:
    swapped = (*FACTS[:9], UUID(int=999))
    with pytest.raises(ValidationError, match="same facts"):
        TimingSession(cold_read=cold_read(facts=swapped), facts=reviews())


def test_a_different_reviewer_in_the_cockpit_is_refused() -> None:
    with pytest.raises(ValidationError, match="same reviewer"):
        TimingSession(cold_read=cold_read(), facts=reviews(reviewer="other"))


def test_a_mixed_reviewer_in_the_cockpit_is_refused() -> None:
    rows = list(reviews())
    rows[4] = rows[4].model_copy(update={"reviewer": "other"})
    with pytest.raises(ValidationError, match="same reviewer"):
        TimingSession(cold_read=cold_read(), facts=tuple(rows))


def test_a_cold_read_finishing_after_the_cockpit_starts_is_refused() -> None:
    late = cold_read(start=COCKPIT_START)
    with pytest.raises(ValidationError, match="before the cockpit"):
        TimingSession(cold_read=late, facts=reviews())


def test_conditions_on_different_days_are_refused() -> None:
    previous = datetime(2026, 11, 20, 23, 50, tzinfo=UTC)
    with pytest.raises(ValidationError, match="same day"):
        TimingSession(cold_read=cold_read(start=previous), facts=reviews())


def test_a_fact_decided_before_it_was_opened_is_refused() -> None:
    with pytest.raises(ValidationError, match="decided before"):
        FactReview(
            fact_id=FACTS[0],
            reviewer=REVIEWER,
            opened_at=COCKPIT_START + timedelta(seconds=5),
            action_at=COCKPIT_START,
        )


@pytest.mark.parametrize("name", ["opened_at", "action_at"])
def test_a_naive_review_time_is_refused(name: str) -> None:
    values = {
        "fact_id": FACTS[0],
        "reviewer": REVIEWER,
        "opened_at": COCKPIT_START,
        "action_at": COCKPIT_START + timedelta(seconds=30),
    }
    values[name] = values[name].replace(tzinfo=None)
    with pytest.raises(ValidationError, match=f"{name} must be timezone-aware"):
        FactReview.model_validate(values)


@pytest.mark.parametrize("name", ["started_at", "finished_at"])
def test_a_naive_cold_read_time_is_refused(name: str) -> None:
    values = {
        "reviewer": REVIEWER,
        "started_at": COLD_START,
        "finished_at": COLD_START + timedelta(seconds=60),
        "fact_ids": FACTS,
    }
    values[name] = values[name].replace(tzinfo=None)
    with pytest.raises(ValidationError, match=f"{name} must be timezone-aware"):
        ColdRead.model_validate(values)


def test_a_zero_length_cold_read_is_refused() -> None:
    with pytest.raises(ValidationError, match="must take time"):
        ColdRead(reviewer=REVIEWER, started_at=COLD_START, finished_at=COLD_START, fact_ids=FACTS)


@pytest.mark.parametrize("reviewer", ["", " dana", "dana ", "da\nna"])
def test_a_bad_reviewer_is_refused(reviewer: str) -> None:
    with pytest.raises(ValidationError, match="reviewer"):
        cold_read(reviewer=reviewer)


def test_the_record_is_frozen_and_closed() -> None:
    session = session_with(cockpit_seconds=600, cold_seconds=1200)
    with pytest.raises(ValidationError, match="frozen"):
        session.facts = ()
    with pytest.raises(ValidationError, match="Extra inputs"):
        TimingSession(cold_read=cold_read(), facts=reviews(), note="demo")


def test_the_rendered_record_states_both_conditions_and_every_fact() -> None:
    text = render_markdown(TimingSession(cold_read=cold_read(), facts=reviews()))

    assert f"Reviewer: `{REVIEWER}`" in text
    assert "| Cockpit, 10 facts | ≤ 600 s (10 min) | 345 s (5 min 45 s) | pass |" in text
    assert "| Cockpit vs cold read | ≤ 50% | 28.8% | pass |" in text
    assert "| Overall | both conditions | | **pass** |" in text
    assert "| 1 | `00000000-0000-0000-0000-000000000064` |" in text
    for fact in FACTS:
        assert f"`{fact}`" in text


def test_the_rendered_record_names_a_failed_condition() -> None:
    text = render_markdown(session_with(cockpit_seconds=601, cold_seconds=2400))

    assert "| Cockpit, 10 facts | ≤ 600 s (10 min) | 601 s (10 min 1 s) | fail |" in text
    assert "25.0%" in text
    assert "**fail**" in text


def _script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("timing_session", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _write_session(path: Path, session: TimingSession) -> Path:
    path.write_text(
        json.dumps(
            {
                "cold_read": session.cold_read.model_dump(mode="json"),
                "facts": [row.model_dump(mode="json") for row in session.facts],
            }
        ),
        encoding="utf-8",
    )
    return path


def test_the_script_writes_a_passing_record(tmp_path: Path) -> None:
    session = session_with(cockpit_seconds=600, cold_seconds=1200)
    source = _write_session(tmp_path / "session.json", session)
    out = tmp_path / "reports" / "p3-19-session.md"

    code = _script().main(["--session", str(source), "--out", str(out)])

    assert code == 0
    text = out.read_text(encoding="utf-8")
    assert "**pass**" in text
    assert "50.0%" in text


def test_the_script_exits_nonzero_on_a_failed_condition(tmp_path: Path) -> None:
    source = _write_session(
        tmp_path / "session.json", session_with(cockpit_seconds=581, cold_seconds=1160)
    )

    code = _script().main(["--session", str(source), "--out", str(tmp_path / "out.md")])

    assert code == 1


def test_the_script_refuses_an_invalid_session(tmp_path: Path) -> None:
    session = session_with(cockpit_seconds=600, cold_seconds=1200)
    source = _write_session(tmp_path / "session.json", session)
    raw = json.loads(source.read_text(encoding="utf-8"))
    raw["facts"] = raw["facts"][:9]
    source.write_text(json.dumps(raw), encoding="utf-8")

    assert _script().main(["--session", str(source), "--out", str(tmp_path / "out.md")]) == 2


def test_the_script_refuses_a_missing_file(tmp_path: Path) -> None:
    code = _script().main(
        ["--session", str(tmp_path / "absent.json"), "--out", str(tmp_path / "o.md")]
    )
    assert code == 2
