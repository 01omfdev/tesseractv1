"""T4 — the two-condition timing test (P3-19).

BENCHMARK's operational test asks the same reviewer, on the same day, to review
the same ten facts twice: cold, then in the cockpit. Pass needs both cockpit
≤ 10 minutes and cockpit ≤ 50% of the cold-read time.

This module records and evaluates such a session. It does not run the session:
the open and action times come from the reviewer's clock and the cockpit's
per-fact log (B-M1), so the numbers are measured rather than estimated. The
cockpit total is rounded up and the cold read down to whole seconds, so neither
condition can pass on a fraction of a second.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

TEN_MINUTES_SECONDS = 600
HALF_SHARE_PERCENT = Decimal(50)
FACTS_IN_TEST = 10


def _check_reviewer(value: str) -> None:
    if not value.strip() or value != value.strip():
        raise ValueError("reviewer must be a non-blank single-line name")
    if "\n" in value or "\r" in value:
        raise ValueError("reviewer must be a single line")


def _check_aware(value: datetime, name: str) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")


def _whole_seconds(start: datetime, end: datetime, *, upward: bool) -> int:
    delta = end - start
    seconds = delta.days * 86400 + delta.seconds
    if upward and delta.microseconds:
        seconds += 1
    return seconds


class FactReview(BaseModel):
    """One fact in the cockpit condition, from its open to its decision."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    fact_id: UUID
    reviewer: str = Field(min_length=1)
    opened_at: datetime
    action_at: datetime

    @model_validator(mode="after")
    def _rules(self) -> Self:
        _check_reviewer(self.reviewer)
        _check_aware(self.opened_at, "opened_at")
        _check_aware(self.action_at, "action_at")
        if self.action_at < self.opened_at:
            raise ValueError("a fact cannot be decided before it was opened")
        return self

    @property
    def seconds(self) -> int:
        return _whole_seconds(self.opened_at, self.action_at, upward=False)


class ColdRead(BaseModel):
    """The same ten facts read cold, as total wall-clock time."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    reviewer: str = Field(min_length=1)
    started_at: datetime
    finished_at: datetime
    fact_ids: tuple[UUID, ...]

    @model_validator(mode="after")
    def _rules(self) -> Self:
        _check_reviewer(self.reviewer)
        _check_aware(self.started_at, "started_at")
        _check_aware(self.finished_at, "finished_at")
        if self.finished_at <= self.started_at:
            raise ValueError("a cold read must take time")
        if len(self.fact_ids) != FACTS_IN_TEST:
            raise ValueError(f"a cold read covers exactly {FACTS_IN_TEST} facts")
        if len(set(self.fact_ids)) != FACTS_IN_TEST:
            raise ValueError("a cold read must cover distinct facts")
        return self

    @property
    def seconds(self) -> int:
        return _whole_seconds(self.started_at, self.finished_at, upward=False)


class TimingSession(BaseModel):
    """One reviewer, one day, the same ten facts under both conditions."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    cold_read: ColdRead
    facts: tuple[FactReview, ...]

    @model_validator(mode="after")
    def _rules(self) -> Self:
        if len(self.facts) != FACTS_IN_TEST:
            raise ValueError(f"the timing test covers exactly {FACTS_IN_TEST} facts")
        fact_ids = [review.fact_id for review in self.facts]
        if len(set(fact_ids)) != FACTS_IN_TEST:
            raise ValueError("the cockpit must cover each fact once")
        if set(fact_ids) != set(self.cold_read.fact_ids):
            raise ValueError("both conditions must cover the same facts")
        reviewers = {review.reviewer for review in self.facts}
        if reviewers != {self.cold_read.reviewer}:
            raise ValueError("both conditions need the same reviewer")

        first_open = min(review.opened_at for review in self.facts)
        if self.cold_read.finished_at > first_open:
            raise ValueError("the cold read must finish before the cockpit starts")
        cold_day = self.cold_read.started_at.astimezone(UTC).date()
        if cold_day != first_open.astimezone(UTC).date():
            raise ValueError("both conditions must run on the same day")
        return self

    @property
    def reviewer(self) -> str:
        return self.cold_read.reviewer

    @property
    def day(self) -> date:
        return self.cockpit_started_at.astimezone(UTC).date()

    @property
    def cockpit_started_at(self) -> datetime:
        return min(review.opened_at for review in self.facts)

    @property
    def cockpit_finished_at(self) -> datetime:
        return max(review.action_at for review in self.facts)

    @property
    def cockpit_seconds(self) -> int:
        return _whole_seconds(self.cockpit_started_at, self.cockpit_finished_at, upward=True)

    @property
    def cold_read_seconds(self) -> int:
        return self.cold_read.seconds

    @property
    def ratio_percent(self) -> Decimal:
        ratio = Decimal(self.cockpit_seconds) * 100 / Decimal(self.cold_read_seconds)
        return ratio.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)

    @property
    def within_ten_minutes(self) -> bool:
        return self.cockpit_seconds <= TEN_MINUTES_SECONDS

    @property
    def within_half_of_cold_read(self) -> bool:
        return self.cockpit_seconds * 100 <= self.cold_read_seconds * 50

    @property
    def passed(self) -> bool:
        return self.within_ten_minutes and self.within_half_of_cold_read


def _clock(seconds: int) -> str:
    minutes, remainder = divmod(seconds, 60)
    return f"{minutes} min {remainder} s"


def _result(ok: bool) -> str:
    return "pass" if ok else "fail"


def render_markdown(session: TimingSession) -> str:
    """The two-condition session record with its per-fact rows."""
    lines = [
        "# T4 timing test - two-condition session (P3-19)",
        "",
        f"Reviewer: `{session.reviewer}`",
        f"Day: {session.day.isoformat()} (UTC)",
        f"Facts: {FACTS_IN_TEST}",
        "",
        "| Condition | Target | Measured | Result |",
        "|---|---:|---:|---|",
        f"| Cockpit, {FACTS_IN_TEST} facts | ≤ {TEN_MINUTES_SECONDS} s (10 min) | "
        f"{session.cockpit_seconds} s ({_clock(session.cockpit_seconds)}) | "
        f"{_result(session.within_ten_minutes)} |",
        f"| Cockpit vs cold read | ≤ {HALF_SHARE_PERCENT}% | "
        f"{session.ratio_percent}% | {_result(session.within_half_of_cold_read)} |",
        f"| Overall | both conditions | | **{_result(session.passed)}** |",
        "",
        "Cold read: "
        f"{session.cold_read.started_at.astimezone(UTC).isoformat()} → "
        f"{session.cold_read.finished_at.astimezone(UTC).isoformat()} "
        f"({session.cold_read_seconds} s, {_clock(session.cold_read_seconds)})",
        "",
        "Cockpit: "
        f"{session.cockpit_started_at.astimezone(UTC).isoformat()} → "
        f"{session.cockpit_finished_at.astimezone(UTC).isoformat()} "
        f"({session.cockpit_seconds} s, {_clock(session.cockpit_seconds)})",
        "",
        "The cockpit total is rounded up and the cold read down to whole seconds, so neither "
        "condition passes on a fraction of a second.",
        "",
        "## Facts",
        "",
        "| # | Fact | Opened (UTC) | Decided (UTC) | Seconds |",
        "|---:|---|---|---|---:|",
    ]
    ordered = sorted(session.facts, key=lambda review: (review.opened_at, str(review.fact_id)))
    for number, review in enumerate(ordered, start=1):
        lines.append(
            f"| {number} | `{review.fact_id}` | "
            f"{review.opened_at.astimezone(UTC).isoformat()} | "
            f"{review.action_at.astimezone(UTC).isoformat()} | {review.seconds} |"
        )
    return "\n".join(lines) + "\n"

# Session management with timeout calculation
SESSION_TIMEOUT_SECONDS = 3600
