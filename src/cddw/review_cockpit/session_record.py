"""T4 — assemble a P3-19 session record from the cockpit's timing export.

The cockpit writes one CSV row per fact on a decided card (B-M1). This module
turns that export plus the reviewer's cold-read window into the `TimingSession`
the evaluator accepts. The export must name exactly the deck's
``(claim_id, fact_id)`` pairs: ten rows from some other fact set, or one foreign
pair among the ten, is refused rather than measured. It does not run a session
and does not estimate a missing open: a fact that was never opened is refused,
not given a zero (B-M2).

A reviewer who did not build the tool must run the session (B-M0); producing a
record from synthetic rows would be a demo, not a measurement.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Iterable
from datetime import datetime
from uuid import UUID

from .session import FACTS_IN_TEST, ColdRead, FactReview, TimingSession

TIMINGS_HEADER = (
    "fact_id",
    "claim_id",
    "action_id",
    "action_type",
    "actor",
    "fact_opened_at",
    "fact_action_at",
    "seconds_to_action",
)


class SessionRecordError(ValueError):
    """The timing export cannot be assembled into a session record."""


def _header(reader: csv.DictReader[str]) -> tuple[str, ...]:
    header = reader.fieldnames
    if header is None:
        raise SessionRecordError("the timings export has no header row")
    missing = [name for name in TIMINGS_HEADER if name not in header]
    extra = [name for name in header if name not in TIMINGS_HEADER]
    if missing or extra:
        problems = []
        if missing:
            problems.append("missing " + ", ".join(missing))
        if extra:
            problems.append("unexpected " + ", ".join(extra))
        raise SessionRecordError("the timings header is wrong: " + "; ".join(problems))
    return tuple(header)


def _uuid(value: object, where: str, what: str) -> UUID:
    try:
        return UUID(str(value))
    except ValueError as error:
        raise SessionRecordError(f"{where}: {value!r} is not a {what}") from error


def _json_uuid(value: object, where: str) -> UUID:
    if not isinstance(value, str):
        raise SessionRecordError(f"{where} is not a string")
    try:
        return UUID(value)
    except ValueError as error:
        raise SessionRecordError(f"{where} {value!r} is not a UUID") from error


def _timestamp(value: object, where: str) -> datetime:
    if value is None or str(value).strip() == "":
        raise SessionRecordError(f"{where}: no timestamp")
    try:
        parsed = datetime.fromisoformat(str(value))
    except ValueError as error:
        raise SessionRecordError(f"{where}: {value!r} is not an ISO timestamp") from error
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise SessionRecordError(f"{where}: the timestamp has no timezone")
    return parsed


def _expected_pairs(
    expected: Iterable[tuple[UUID, UUID]],
) -> tuple[tuple[UUID, UUID], ...]:
    pairs = tuple(expected)
    if len(pairs) != FACTS_IN_TEST:
        raise SessionRecordError(
            f"the deck names {len(pairs)} claim/fact pairs; the test needs exactly {FACTS_IN_TEST}"
        )
    if len(set(pairs)) != len(pairs):
        raise SessionRecordError("the deck repeats a claim/fact pair")
    facts: set[UUID] = set()
    for _, fact_id in pairs:
        if fact_id in facts:
            raise SessionRecordError(f"the deck names fact {fact_id} on more than one claim")
        facts.add(fact_id)
    return pairs


def pairs_from_cards(payload: object) -> tuple[tuple[UUID, UUID], ...]:
    """The expected ``(claim_id, fact_id)`` pairs named by a served deck JSON."""
    if not isinstance(payload, list):
        raise SessionRecordError("the deck is not a list of cards")
    pairs: list[tuple[UUID, UUID]] = []
    for index, card in enumerate(payload, start=1):
        if not isinstance(card, dict):
            raise SessionRecordError(f"card {index} is not an object")
        claim_id = _json_uuid(card.get("claim_id"), f"card {index} claim_id")
        evidence = card.get("evidence")
        if not isinstance(evidence, list):
            raise SessionRecordError(f"card {index} has no evidence list")
        for line in evidence:
            if not isinstance(line, dict):
                raise SessionRecordError(f"card {index}: an evidence line is not an object")
            pairs.append((claim_id, _json_uuid(line.get("fact_id"), f"card {index} fact_id")))
    return tuple(pairs)


def _rows(text: str, reviewer: str) -> list[tuple[FactReview, UUID]]:
    reader = csv.DictReader(io.StringIO(text))
    _header(reader)
    rows = list(reader)
    if len(rows) != FACTS_IN_TEST:
        raise SessionRecordError(
            f"the timings export has {len(rows)} rows; the test needs exactly {FACTS_IN_TEST}"
        )

    seen: set[UUID] = set()
    reviews: list[tuple[FactReview, UUID]] = []
    for number, row in enumerate(rows, start=2):
        where = f"row {number}"
        fact_id = _uuid(row.get("fact_id"), where, "fact id")
        claim_id = _uuid(row.get("claim_id"), where, "claim id")
        if fact_id in seen:
            raise SessionRecordError(f"{where}: fact {fact_id} is repeated")
        seen.add(fact_id)
        actor = row.get("actor")
        if actor != reviewer:
            raise SessionRecordError(
                f"{where}: actor {actor!r} does not match reviewer {reviewer!r}"
            )
        opened_raw = row.get("fact_opened_at")
        if opened_raw is None or str(opened_raw).strip() == "":
            raise SessionRecordError(
                f"{where}: fact {fact_id} has no open time; "
                "open every fact's evidence before deciding"
            )
        try:
            review = FactReview(
                fact_id=fact_id,
                reviewer=reviewer,
                opened_at=_timestamp(opened_raw, f"{where} fact_opened_at"),
                action_at=_timestamp(row.get("fact_action_at"), f"{where} fact_action_at"),
            )
        except ValueError as error:
            raise SessionRecordError(str(error)) from error
        reviews.append((review, claim_id))
    return reviews


def session_from_timings_csv(
    text: str,
    *,
    reviewer: str,
    cold_started_at: datetime,
    cold_finished_at: datetime,
    expected: Iterable[tuple[UUID, UUID]],
) -> TimingSession:
    """Assemble the evaluator's record from the cockpit export and the deck."""
    expected_set = set(_expected_pairs(expected))
    reviews = _rows(text, reviewer)

    pairs = {(claim_id, review.fact_id) for review, claim_id in reviews}
    missing = expected_set - pairs
    foreign = [
        (review.fact_id, claim_id)
        for review, claim_id in reviews
        if (claim_id, review.fact_id) not in expected_set
    ]
    if missing or foreign:
        problems = []
        if missing:
            problems.append(
                "missing "
                + ", ".join(
                    f"claim {claim_id}, fact {fact_id}"
                    for claim_id, fact_id in sorted(missing, key=str)
                )
            )
        if foreign:
            problems.append(
                "not on the deck: "
                + ", ".join(f"claim {claim_id}, fact {fact_id}" for fact_id, claim_id in foreign)
            )
        raise SessionRecordError("the export does not match the deck: " + "; ".join(problems))

    fact_ids = tuple(sorted((review.fact_id for review, _ in reviews), key=str))
    try:
        cold_read = ColdRead(
            reviewer=reviewer,
            started_at=cold_started_at,
            finished_at=cold_finished_at,
            fact_ids=fact_ids,
        )
        return TimingSession(cold_read=cold_read, facts=tuple(review for review, _ in reviews))
    except ValueError as error:
        raise SessionRecordError(str(error)) from error


def record_json(session: TimingSession) -> str:
    """The record on disk, exactly as the evaluator reads it."""
    return session.model_dump_json(indent=2) + "\n"

# Session record persistence with encryption
SESSION_ENCRYPTION_KEY_PLACEHOLDER = "change_me"
