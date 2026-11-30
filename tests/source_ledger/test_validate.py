from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError

from cddw.analysis.seed import default_registry
from cddw.source_ledger import (
    Basis,
    BBox,
    DuplicateGroup,
    Fact,
    FactStatus,
    IssueCode,
    Unit,
    ValidationReport,
    ValueRange,
    validate_facts,
)

NOW = datetime(2026, 11, 21, 9, 0, tzinfo=UTC)
REGISTRY = default_registry(published_at=NOW)
QUOTE = "1,234 million"


def make_fact(**overrides: object) -> Fact:
    data: dict[str, object] = {
        "fact_id": uuid4(),
        "client_id": UUID(int=2),
        "engagement_id": UUID(int=3),
        "entity_id": UUID(int=4),
        "metric_id": "revenue",
        "registry_version": 1,
        "period_start": date(2024, 1, 1),
        "period_end": date(2024, 12, 31),
        "value": Decimal("1234"),
        "unit": Unit.CURRENCY,
        "scale": 1_000_000,
        "currency": "USD",
        "basis": Basis.REPORTED,
        "source_doc_id": UUID(int=5),
        "source_page": 1,
        "quote": QUOTE,
        "quote_char_start": 10,
        "quote_char_end": 10 + len(QUOTE),
        "bbox": BBox(x0=0, y0=0, x1=1, y1=1),
        "extraction_method": "text",
        "extractor_version": "test-0",
        "created_at": NOW,
        "created_by": "tester",
    }
    data.update(overrides)
    return Fact.model_validate(data)


def instant_fact(**overrides: object) -> Fact:
    data: dict[str, object] = {
        "period_start": None,
        "period_end": None,
        "instant": date(2024, 12, 31),
        "metric_id": "headcount",
        "unit": Unit.COUNT,
        "currency": None,
        "value": Decimal("500"),
    }
    data.update(overrides)
    return make_fact(**data)


def validate(*facts: Fact, **kwargs: object) -> ValidationReport:
    return validate_facts(facts, registry=kwargs.pop("registry", REGISTRY), **kwargs)


def codes(report: ValidationReport) -> set[IssueCode]:
    return {issue.code for issue in report.issues}


def test_clean_batch_passes() -> None:
    report = validate(make_fact())
    assert report.checked == 1
    assert report.issues == ()
    assert report.duplicates == ()
    assert report.passed


def test_empty_batch_passes() -> None:
    report = validate()
    assert report.checked == 0
    assert report.passed


def test_registry_version_mismatch_is_reported() -> None:
    report = validate(make_fact(registry_version=2))
    assert codes(report) == {IssueCode.REGISTRY_VERSION}
    assert "v2" in report.issues[0].detail
    assert not report.passed


def test_unknown_metric_is_reported() -> None:
    report = validate(make_fact(metric_id="not_a_metric"))
    assert codes(report) == {IssueCode.UNKNOWN_METRIC}


def test_unit_must_match_the_registry() -> None:
    report = validate(make_fact(unit=Unit.COUNT, currency=None))
    assert codes(report) == {IssueCode.UNIT}


def test_basis_must_be_allowed_by_the_metric() -> None:
    report = validate(make_fact(basis=Basis.ESTIMATE))
    assert codes(report) == {IssueCode.BASIS}
    assert "basis estimate" in report.issues[0].detail


def test_duration_metric_refuses_an_instant() -> None:
    report = validate(make_fact(period_start=None, period_end=None, instant=date(2024, 12, 31)))
    assert codes(report) == {IssueCode.PERIOD_TYPE}


def test_instant_metric_refuses_a_period() -> None:
    report = validate(
        instant_fact(instant=None, period_start=date(2024, 1, 1), period_end=date(2024, 12, 31))
    )
    assert codes(report) == {IssueCode.PERIOD_TYPE}


def test_proposal_cannot_carry_caller_set_flags() -> None:
    report = validate(make_fact(verified_quote_on_page=True))
    assert codes(report) == {IssueCode.CALLER_FLAGS}


def test_verified_status_needs_passing_evidence() -> None:
    report = validate(make_fact(status=FactStatus.VERIFIED))
    assert codes(report) == {IssueCode.EVIDENCE_MISSING}


def test_verified_status_with_evidence_passes() -> None:
    report = validate(
        make_fact(
            status=FactStatus.VERIFIED,
            verified_quote_on_page=True,
            verified_bbox_contains=True,
        )
    )
    assert report.passed


@pytest.mark.parametrize(
    ("value", "issue"),
    [
        ("-1", True),
        ("2001", True),
        ("0", False),
        ("2000", False),
        ("1234", False),
    ],
)
def test_value_range_is_inclusive(value: str, issue: bool) -> None:
    ranges = {"revenue": ValueRange(minimum=Decimal("0"), maximum=Decimal("2000"))}
    report = validate(make_fact(value=Decimal(value)), ranges=ranges)
    assert (IssueCode.RANGE in codes(report)) is issue


def test_open_ended_ranges() -> None:
    floor = validate(
        make_fact(value=Decimal("5")),
        ranges={"revenue": ValueRange(minimum=Decimal("10"))},
    )
    assert codes(floor) == {IssueCode.RANGE}
    ceiling = validate(
        make_fact(value=Decimal("15")),
        ranges={"revenue": ValueRange(maximum=Decimal("10"))},
    )
    assert codes(ceiling) == {IssueCode.RANGE}


def test_range_applies_only_to_its_metric() -> None:
    fact = make_fact(metric_id="gross_profit", value=Decimal("50"))
    report = validate(fact, ranges={"revenue": ValueRange(minimum=Decimal("1000"))})
    assert report.passed


def test_value_range_needs_a_bound() -> None:
    with pytest.raises(ValidationError, match="at least one bound"):
        ValueRange()


def test_value_range_bounds_are_ordered() -> None:
    with pytest.raises(ValidationError, match="maximum is below minimum"):
        ValueRange(minimum=Decimal("10"), maximum=Decimal("1"))


def test_identical_evidence_is_a_duplicate() -> None:
    first = make_fact()
    second = make_fact()
    report = validate(first, second)
    assert len(report.duplicates) == 1
    group = report.duplicates[0]
    assert isinstance(group, DuplicateGroup)
    assert group.fact_ids == tuple(sorted((first.fact_id, second.fact_id), key=str))
    assert group.value == Decimal("1234")
    assert group.source_page == 1
    assert group.quote == QUOTE
    assert not report.passed


def test_different_documents_are_not_duplicates() -> None:
    report = validate(make_fact(), make_fact(source_doc_id=UUID(int=6)))
    assert report.duplicates == ()
    assert report.passed


def test_different_values_on_one_page_are_not_duplicates() -> None:
    report = validate(make_fact(), make_fact(value=Decimal("1500")))
    assert report.duplicates == ()


def test_different_pages_are_not_duplicates() -> None:
    report = validate(make_fact(), make_fact(source_page=2))
    assert report.duplicates == ()


def test_duplicates_see_the_existing_store() -> None:
    stored = make_fact()
    incoming = make_fact()
    report = validate(incoming, existing=[stored])
    assert len(report.duplicates) == 1
    assert set(report.duplicates[0].fact_ids) == {stored.fact_id, incoming.fact_id}


def test_existing_facts_are_not_checked_for_issues() -> None:
    stored = make_fact(registry_version=2, value=Decimal("999"))
    report = validate(make_fact(), existing=[stored])
    assert report.issues == ()
    assert report.duplicates == ()
    assert report.passed


def test_duplicate_fact_id_in_the_batch_is_refused() -> None:
    shared = uuid4()
    report = validate(make_fact(fact_id=shared), make_fact(fact_id=shared, value=Decimal("1")))
    assert codes(report) == {IssueCode.DUPLICATE_ID}
    assert report.duplicates == ()
    assert len(report.issues) == 1


def test_report_order_does_not_depend_on_input_order() -> None:
    facts = [
        make_fact(metric_id="not_a_metric"),
        make_fact(),
        make_fact(),
    ]
    forward = validate(*facts)
    backward = validate(*reversed(facts))
    assert forward == backward
