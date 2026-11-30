"""T4 — assembling the evaluator's record from the cockpit timing export."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest

from cddw.review_cockpit.actions import ActionKind
from cddw.review_cockpit.session import TimingSession
from cddw.review_cockpit.session_record import (
    SessionRecordError,
    pairs_from_cards,
    record_json,
    session_from_timings_csv,
)
from cddw.review_cockpit.timing import FactTiming, timings_csv

FACT_IDS = tuple(UUID(int=number) for number in range(1, 11))
CLAIM = UUID(int=500)
OTHER_CLAIM = UUID(int=501)
FOREIGN_CLAIM = UUID(int=900)
COLD_START = datetime(2026, 11, 21, 9, 0, tzinfo=UTC)
COLD_FINISH = datetime(2026, 11, 21, 9, 10, tzinfo=UTC)
COCKPIT_START = datetime(2026, 11, 21, 10, 0, tzinfo=UTC)
EXPECTED = tuple((CLAIM, fact_id) for fact_id in FACT_IDS)


def _timing(
    number: int,
    *,
    actor: str = "alice",
    fact_id: UUID | None = None,
    claim_id: UUID | None = None,
    opened: datetime | None = None,
    action_at: datetime | None = None,
) -> FactTiming:
    opened_at = opened if opened is not None else COCKPIT_START + timedelta(minutes=number)
    decided_at = action_at if action_at is not None else opened_at + timedelta(seconds=30)
    return FactTiming(
        fact_id=FACT_IDS[number] if fact_id is None else fact_id,
        claim_id=CLAIM if claim_id is None else claim_id,
        action_id=UUID(int=100 + number),
        action_type=ActionKind.APPROVE,
        actor=actor,
        fact_opened_at=opened_at,
        fact_action_at=decided_at,
    )


def _timings() -> list[FactTiming]:
    return [_timing(number) for number in range(10)]


def _csv(rows: list[FactTiming]) -> str:
    return timings_csv(rows)


def _session(
    text: str,
    *,
    reviewer: str = "alice",
    cold_start: datetime = COLD_START,
    cold_finish: datetime = COLD_FINISH,
    expected: tuple[tuple[UUID, UUID], ...] = EXPECTED,
) -> TimingSession:
    return session_from_timings_csv(
        text,
        reviewer=reviewer,
        cold_started_at=cold_start,
        cold_finished_at=cold_finish,
        expected=expected,
    )


def _drop_header_column(text: str, column: str) -> str:
    lines = text.splitlines(keepends=True)
    cells = lines[0].rstrip("\n").split(",")
    cells.remove(column)
    lines[0] = ",".join(cells) + "\n"
    return "".join(lines)


def test_ten_rows_assemble_the_session_the_evaluator_reads() -> None:
    session = _session(_csv(_timings()))

    assert session.reviewer == "alice"
    assert {review.fact_id for review in session.facts} == set(FACT_IDS)
    assert session.cold_read.fact_ids == tuple(sorted(FACT_IDS, key=str))
    assert session.cold_read_seconds == 600
    assert session.cockpit_started_at == COCKPIT_START
    assert session.cockpit_finished_at == COCKPIT_START + timedelta(minutes=9, seconds=30)
    assert session.cockpit_seconds == 570


def test_record_json_is_a_newline_terminated_dump() -> None:
    text = record_json(_session(_csv(_timings())))

    assert text.endswith("}\n")
    payload = json.loads(text)
    assert payload["cold_read"]["reviewer"] == "alice"
    assert len(payload["facts"]) == 10


def test_a_row_short_of_ten_is_refused() -> None:
    with pytest.raises(SessionRecordError, match="9 rows"):
        _session(_csv(_timings()[:9]))


def test_an_eleventh_row_is_refused() -> None:
    rows = [
        *_timings(),
        _timing(0, fact_id=UUID(int=111), opened=COCKPIT_START + timedelta(minutes=10)),
    ]
    with pytest.raises(SessionRecordError, match="11 rows"):
        _session(_csv(rows))


def test_a_repeated_fact_is_refused() -> None:
    rows = _timings()
    rows[-1] = _timing(9, fact_id=FACT_IDS[0])
    with pytest.raises(SessionRecordError, match="repeated"):
        _session(_csv(rows))


def test_a_fact_never_opened_is_refused() -> None:
    rows = _timings()
    rows[0] = FactTiming(
        fact_id=FACT_IDS[0],
        claim_id=CLAIM,
        action_id=UUID(int=100),
        action_type=ActionKind.APPROVE,
        actor="alice",
        fact_opened_at=None,
        fact_action_at=COCKPIT_START + timedelta(seconds=30),
    )
    with pytest.raises(SessionRecordError, match="no open time"):
        _session(_csv(rows))


def test_an_actor_that_does_not_match_the_reviewer_is_refused() -> None:
    rows = _timings()
    rows[0] = _timing(0, actor="bob")
    with pytest.raises(SessionRecordError, match="does not match reviewer"):
        _session(_csv(rows))


def test_a_reviewer_that_does_not_match_the_rows_is_refused() -> None:
    with pytest.raises(SessionRecordError, match="does not match reviewer"):
        _session(_csv(_timings()), reviewer="bob")


def test_a_naive_open_time_is_refused() -> None:
    text = _csv(_timings()).replace(COCKPIT_START.isoformat(), "2026-11-21T10:00:00", 1)
    with pytest.raises(SessionRecordError, match="no timezone"):
        _session(text)


def test_a_naive_action_time_is_refused() -> None:
    action_iso = (COCKPIT_START + timedelta(seconds=30)).isoformat()
    text = _csv(_timings()).replace(action_iso, "2026-11-21T10:00:30", 1)
    with pytest.raises(SessionRecordError, match="no timezone"):
        _session(text)


def test_an_unparseable_timestamp_is_refused() -> None:
    text = _csv(_timings()).replace(COCKPIT_START.isoformat(), "yesterday", 1)
    with pytest.raises(SessionRecordError, match="not an ISO timestamp"):
        _session(text)


def test_a_cold_read_finishing_after_the_first_open_is_refused() -> None:
    with pytest.raises(SessionRecordError, match="finish before the cockpit starts"):
        _session(
            _csv(_timings()),
            cold_start=datetime(2026, 11, 21, 9, 0, tzinfo=UTC),
            cold_finish=COCKPIT_START + timedelta(seconds=1),
        )


def test_conditions_on_different_utc_days_are_refused() -> None:
    with pytest.raises(SessionRecordError, match="same day"):
        _session(
            _csv(_timings()),
            cold_start=datetime(2026, 11, 20, 23, 0, tzinfo=UTC),
            cold_finish=datetime(2026, 11, 20, 23, 10, tzinfo=UTC),
        )


def test_an_action_before_its_open_is_refused() -> None:
    action_iso = (COCKPIT_START + timedelta(seconds=30)).isoformat()
    text = _csv(_timings()).replace(action_iso, "2026-11-21T09:59:30+00:00", 1)
    with pytest.raises(SessionRecordError, match="decided before it was opened"):
        _session(text)


def test_a_header_missing_a_column_is_refused() -> None:
    text = _drop_header_column(_csv(_timings()), "seconds_to_action")
    with pytest.raises(SessionRecordError, match="missing seconds_to_action"):
        _session(text)


def test_a_header_carrying_an_extra_column_is_refused() -> None:
    lines = _csv(_timings()).splitlines(keepends=True)
    lines[0] = lines[0].rstrip("\n") + ",comment\n"
    with pytest.raises(SessionRecordError, match="unexpected comment"):
        _session("".join(lines))


def test_ten_foreign_facts_with_opens_are_refused() -> None:
    rows = [
        FactTiming(
            fact_id=UUID(int=200 + number),
            claim_id=FOREIGN_CLAIM,
            action_id=UUID(int=300 + number),
            action_type=ActionKind.APPROVE,
            actor="alice",
            fact_opened_at=COCKPIT_START + timedelta(minutes=number),
            fact_action_at=COCKPIT_START + timedelta(minutes=number, seconds=30),
        )
        for number in range(10)
    ]
    with pytest.raises(SessionRecordError, match="not on the deck"):
        _session(_csv(rows))


def test_one_foreign_pair_among_the_ten_is_refused() -> None:
    rows = _timings()
    rows[9] = _timing(9, claim_id=OTHER_CLAIM)
    with pytest.raises(SessionRecordError, match="not on the deck"):
        _session(_csv(rows))


def test_a_deck_naming_a_fact_on_two_claims_is_refused() -> None:
    deck = (*((CLAIM, fact_id) for fact_id in FACT_IDS[:9]), (OTHER_CLAIM, FACT_IDS[0]))
    with pytest.raises(SessionRecordError, match="more than one claim"):
        _session(_csv(_timings()), expected=deck)


def test_a_deck_short_of_ten_pairs_is_refused() -> None:
    with pytest.raises(SessionRecordError, match="9 claim/fact pairs"):
        _session(_csv(_timings()), expected=EXPECTED[:-1])


def test_pairs_from_cards_reads_every_evidence_id() -> None:
    payload = [
        {
            "claim_id": str(CLAIM),
            "evidence": [{"fact_id": str(fact_id)} for fact_id in FACT_IDS[:3]],
        },
        {
            "claim_id": str(OTHER_CLAIM),
            "evidence": [{"fact_id": str(fact_id)} for fact_id in FACT_IDS[3:]],
        },
    ]
    pairs = pairs_from_cards(payload)

    assert len(pairs) == 10
    assert pairs[0] == (CLAIM, FACT_IDS[0])
    assert pairs[-1] == (OTHER_CLAIM, FACT_IDS[-1])


def test_pairs_from_cards_refuses_a_missing_fact_id() -> None:
    payload = [{"claim_id": str(CLAIM), "evidence": [{}]}]
    with pytest.raises(SessionRecordError, match="fact_id"):
        pairs_from_cards(payload)


def test_pairs_from_cards_refuses_a_payload_that_is_not_a_list() -> None:
    with pytest.raises(SessionRecordError, match="not a list"):
        pairs_from_cards({})
