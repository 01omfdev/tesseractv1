"""P6-07 — the timing harness: per-rung rates and every refusal code."""

from __future__ import annotations

import pytest

from cddw.evaluation import (
    Counts,
    Job,
    Refused,
    RungKind,
    ThroughputCode,
    ThroughputError,
    measure,
)


class Clock:
    """A clock that returns the scripted instants in order."""

    def __init__(self, *instants: float) -> None:
        self._instants = iter(instants)

    def __call__(self) -> float:
        return next(self._instants)


def _job(name: str, kind: RungKind, *, pages: int = 0, facts: int = 0) -> Job:
    return Job(name, kind, lambda: Counts(pages=pages, facts=facts))


def test_pages_per_hour_uses_only_the_page_index_seconds() -> None:
    clock = Clock(0.0, 3600.0, 3600.0, 5400.0)
    result = measure(
        [
            _job("a.pdf", RungKind.PAGE_INDEX, pages=720),
            _job("b.htm", RungKind.IXBRL_PARSE, facts=1440),
        ],
        clock=clock,
    )
    assert result.pages == 720
    assert result.facts == 1440
    assert result.pages_per_hour == pytest.approx(720.0)
    assert result.facts_per_hour == pytest.approx(2880.0)


def test_a_second_document_is_summed_into_its_rung() -> None:
    clock = Clock(0.0, 60.0, 60.0, 240.0)
    result = measure(
        [
            _job("a.pdf", RungKind.PAGE_INDEX, pages=30),
            _job("b.pdf", RungKind.PAGE_INDEX, pages=60),
        ],
        clock=clock,
    )
    assert result.pages == 90
    assert result.seconds(RungKind.PAGE_INDEX) == 240.0
    assert result.pages_per_hour == pytest.approx(90 * 3600 / 240)


def test_an_unmeasured_rung_has_no_rate() -> None:
    clock = Clock(0.0, 10.0)
    result = measure([_job("a.pdf", RungKind.PAGE_INDEX, pages=10)], clock=clock)
    assert result.facts_per_hour is None
    assert result.pages_per_hour == pytest.approx(3600.0)


def test_a_refused_document_is_named_and_excluded() -> None:
    def refuse() -> Refused:
        return Refused("ixbrl_format_error")

    clock = Clock(0.0, 100.0, 100.0, 100.0)
    result = measure(
        [
            _job("ok.pdf", RungKind.PAGE_INDEX, pages=100),
            Job("bad.html", RungKind.IXBRL_PARSE, refuse),
        ],
        clock=clock,
    )
    assert [sample.name for sample in result.samples] == ["ok.pdf"]
    assert [refusal.name for refusal in result.refusals] == ["bad.html"]
    assert result.refusals[0].reason == "ixbrl_format_error"
    assert result.pages == 100
    assert result.facts == 0


def test_empty_measurement_is_refused() -> None:
    with pytest.raises(ThroughputError) as caught:
        measure([])
    assert caught.value.code is ThroughputCode.EMPTY_MEASUREMENT


def test_blank_document_name_is_refused() -> None:
    clock = Clock(0.0, 1.0)
    with pytest.raises(ThroughputError) as caught:
        measure([_job("  ", RungKind.PAGE_INDEX, pages=1)], clock=clock)
    assert caught.value.code is ThroughputCode.BLANK_DOCUMENT_NAME


def test_duplicate_document_is_refused() -> None:
    clock = Clock(0.0, 1.0)
    with pytest.raises(ThroughputError) as caught:
        measure(
            [
                _job("a.pdf", RungKind.PAGE_INDEX, pages=1),
                _job("a.pdf", RungKind.PAGE_INDEX, pages=1),
            ],
            clock=clock,
        )
    assert caught.value.code is ThroughputCode.DUPLICATE_DOCUMENT


def test_zero_elapsed_is_refused() -> None:
    clock = Clock(5.0, 5.0)
    with pytest.raises(ThroughputError) as caught:
        measure([_job("a.pdf", RungKind.PAGE_INDEX, pages=1)], clock=clock)
    assert caught.value.code is ThroughputCode.NON_POSITIVE_ELAPSED


def test_backwards_clock_is_refused() -> None:
    clock = Clock(10.0, 9.0)
    with pytest.raises(ThroughputError) as caught:
        measure([_job("a.pdf", RungKind.PAGE_INDEX, pages=1)], clock=clock)
    assert caught.value.code is ThroughputCode.CLOCK_WENT_BACKWARDS


def test_negative_count_is_refused() -> None:
    clock = Clock(0.0, 1.0)
    with pytest.raises(ThroughputError) as caught:
        measure([_job("a.pdf", RungKind.PAGE_INDEX, pages=-1)], clock=clock)
    assert caught.value.code is ThroughputCode.NEGATIVE_COUNT


def test_blank_refusal_reason_is_refused() -> None:
    clock = Clock(0.0, 1.0)
    job = Job("a.html", RungKind.IXBRL_PARSE, lambda: Refused(""))
    with pytest.raises(ThroughputError) as caught:
        measure([job], clock=clock)
    assert caught.value.code is ThroughputCode.BLANK_REFUSAL_REASON


def test_a_run_failure_names_the_document_and_the_exception_type_only() -> None:
    def explode() -> Counts:
        raise RuntimeError("page text that must not be echoed")

    clock = Clock(0.0, 1.0)
    with pytest.raises(ThroughputError) as caught:
        measure([Job("a.pdf", RungKind.PAGE_INDEX, explode)], clock=clock)
    assert caught.value.code is ThroughputCode.RUN_FAILED
    assert "a.pdf" in caught.value.detail
    assert "RuntimeError" in caught.value.detail
    assert "page text" not in str(caught.value)
