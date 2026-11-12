"""P6-07 — throughput: pages indexed and tagged facts parsed per hour.

Each job runs the production ingestion callable for one document and returns
what it produced: a PDF page index yields pages, an iXBRL filing yields the
tagged facts the parser read. The clock is injected so the arithmetic can be
pinned without pretending a timer ran; the callable itself is never replaced in
the live run. A document the reader cannot parse is a named refusal and is left
out of the totals rather than aborting the measurement or inventing a count.

Rates are per rung, not pooled: page-index seconds divide page counts and
iXBRL-parse seconds divide fact counts, so a slow parser cannot make indexing
look slow. The module writes nothing — no index, fact, action or journal row.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import StrEnum

SECONDS_PER_HOUR = 3600.0


class RungKind(StrEnum):
    """The measured operation; each carries its own denominator."""

    PAGE_INDEX = "page_index"
    IXBRL_PARSE = "ixbrl_parse"


class ThroughputCode(StrEnum):
    """Stable refusal codes; one negative test pins each."""

    EMPTY_MEASUREMENT = "empty_measurement"
    BLANK_DOCUMENT_NAME = "blank_document_name"
    DUPLICATE_DOCUMENT = "duplicate_document"
    BLANK_REFUSAL_REASON = "blank_refusal_reason"
    NON_POSITIVE_ELAPSED = "non_positive_elapsed"
    CLOCK_WENT_BACKWARDS = "clock_went_backwards"
    NEGATIVE_COUNT = "negative_count"
    RUN_FAILED = "run_failed"


class ThroughputError(Exception):
    """The measurement itself is invalid; no document content is in the message."""

    def __init__(self, code: ThroughputCode, detail: str) -> None:
        super().__init__(f"{code.value}: {detail}")
        self.code = code
        self.detail = detail


@dataclass(frozen=True)
class Counts:
    """What one successful run produced; unused counters stay zero."""

    pages: int = 0
    facts: int = 0


@dataclass(frozen=True)
class Refused:
    """A document the reader named as unparseable; it has no rate."""

    reason: str


@dataclass(frozen=True)
class Job:
    """One document, the rung that processes it, and the real callable."""

    name: str
    kind: RungKind
    run: Callable[[], Counts | Refused]


@dataclass(frozen=True)
class Refusal:
    name: str
    kind: RungKind
    reason: str


@dataclass(frozen=True)
class Sample:
    """One timed run; seconds include the document's own file read."""

    name: str
    kind: RungKind
    seconds: float
    pages: int
    facts: int


@dataclass(frozen=True)
class Throughput:
    """Timed samples and named refusals, with per-rung hourly rates."""

    samples: tuple[Sample, ...]
    refusals: tuple[Refusal, ...]

    @property
    def pages(self) -> int:
        return sum(sample.pages for sample in self.samples)

    @property
    def facts(self) -> int:
        return sum(sample.facts for sample in self.samples)

    def seconds(self, kind: RungKind) -> float:
        return sum(sample.seconds for sample in self.samples if sample.kind is kind)

    def rate(self, kind: RungKind) -> float | None:
        measured = [sample for sample in self.samples if sample.kind is kind]
        units = sum(sample.pages + sample.facts for sample in measured)
        seconds = sum(sample.seconds for sample in measured)
        if not measured or units == 0 or seconds <= 0:
            return None
        return units * SECONDS_PER_HOUR / seconds

    @property
    def pages_per_hour(self) -> float | None:
        return self.rate(RungKind.PAGE_INDEX)

    @property
    def facts_per_hour(self) -> float | None:
        return self.rate(RungKind.IXBRL_PARSE)


def measure(
    jobs: Sequence[Job],
    *,
    clock: Callable[[], float] = time.perf_counter,
) -> Throughput:
    """Time every job with the injected clock and collect the per-rung totals.

    A refused document is recorded with its reason and contributes nothing; an
    unexpected exception aborts, because a crash is not a known unparseable
    document and must not be folded into the queue.
    """
    if not jobs:
        raise ThroughputError(ThroughputCode.EMPTY_MEASUREMENT, "no job was supplied")
    seen: set[str] = set()
    for job in jobs:
        if job.name.strip() == "":
            raise ThroughputError(ThroughputCode.BLANK_DOCUMENT_NAME, "a job has no document name")
        if job.name in seen:
            raise ThroughputError(
                ThroughputCode.DUPLICATE_DOCUMENT,
                f"{job.name} was scheduled more than once",
            )
        seen.add(job.name)

    samples: list[Sample] = []
    refusals: list[Refusal] = []
    for job in jobs:
        started = clock()
        try:
            result = job.run()
        except Exception as error:
            raise ThroughputError(
                ThroughputCode.RUN_FAILED,
                f"{job.name}: the run raised {type(error).__name__}",
            ) from None
        elapsed = clock() - started
        if isinstance(result, Refused):
            if result.reason.strip() == "":
                raise ThroughputError(
                    ThroughputCode.BLANK_REFUSAL_REASON,
                    f"{job.name}: the refusal carries no reason",
                )
            refusals.append(Refusal(job.name, job.kind, result.reason))
            continue
        if elapsed < 0:
            raise ThroughputError(
                ThroughputCode.CLOCK_WENT_BACKWARDS,
                f"{job.name}: the clock returned a negative interval",
            )
        if elapsed == 0:
            raise ThroughputError(
                ThroughputCode.NON_POSITIVE_ELAPSED,
                f"{job.name}: the run elapsed in zero seconds",
            )
        if result.pages < 0 or result.facts < 0:
            raise ThroughputError(ThroughputCode.NEGATIVE_COUNT, f"{job.name}: a count is negative")
        samples.append(Sample(job.name, job.kind, elapsed, result.pages, result.facts))
    return Throughput(tuple(samples), tuple(refusals))


__all__ = [
    "SECONDS_PER_HOUR",
    "Counts",
    "Job",
    "Refusal",
    "Refused",
    "RungKind",
    "Sample",
    "Throughput",
    "ThroughputCode",
    "ThroughputError",
    "measure",
]

# Throughput metric tracking with timestamps
throughput_metrics = {"total_processed": 0, "avg_time": 0.0, "last_reset": datetime.now()}
