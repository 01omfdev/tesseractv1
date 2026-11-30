from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError

from cddw.review_cockpit import (
    ArithmeticAssertion,
    ArithmeticKind,
    Claim,
    ClaimFlag,
    FlagKind,
    MaterialityPolicy,
    ReviewItem,
    Severity,
    claim_materiality,
    math_not_reconciled_flags,
    new_claim,
    rank_flags,
    severity_of,
    stale_source_flags,
    unsupported_claim_flags,
)
from cddw.source_ledger import (
    Basis,
    DocumentManifest,
    ExtractionMethod,
    Fact,
    LicenceClass,
    TextLayerStats,
    Unit,
)

NOW = datetime(2026, 11, 21, 9, 0, tzinfo=UTC)
CLIENT = UUID(int=2)
ENGAGEMENT = UUID(int=3)
CUTOFF = date(2025, 1, 1)
DOC_ONE = UUID(int=301)
POLICY = MaterialityPolicy(threshold=Decimal("2000"), currency="USD")


def manifest(retrieved_at: datetime) -> DocumentManifest:
    return DocumentManifest(
        doc_id=DOC_ONE,
        sha256="a" * 64,
        filename="report.pdf",
        media_type="application/pdf",
        byte_size=100,
        text_layer=TextLayerStats(
            page_count=1, pages_with_text=1, total_chars=100, threshold_chars=10
        ),
        retrieved_at=retrieved_at,
        licence_class=LicenceClass.PUBLIC,
        created_at=NOW,
        created_by="tester",
    )


def fact(
    value: str,
    *,
    unit: Unit = Unit.CURRENCY,
    currency: str | None = "USD",
) -> Fact:
    return Fact.model_validate(
        {
            "fact_id": uuid4(),
            "client_id": CLIENT,
            "engagement_id": ENGAGEMENT,
            "entity_id": UUID(int=4),
            "metric_id": "revenue",
            "registry_version": 1,
            "period_start": date(2024, 1, 1),
            "period_end": date(2024, 12, 31),
            "value": Decimal(value),
            "unit": unit,
            "scale": 1,
            "currency": currency,
            "basis": Basis.REPORTED,
            "source_doc_id": DOC_ONE,
            "source_locator": "ixbrl:test:Revenue|d-2024-01-01-2024-12-31|USD|1",
            "extraction_method": ExtractionMethod.XBRL,
            "extractor_version": "test-0",
            "created_at": NOW,
            "created_by": "tester",
        }
    )


def make_claim(
    sentence: str,
    *sources: Fact,
    section_id: str = "market_overview",
    assertions: tuple[ArithmeticAssertion, ...] = (),
) -> Claim:
    return new_claim(
        client_id=CLIENT,
        engagement_id=ENGAGEMENT,
        section_id=section_id,
        assertion=sentence,
        fact_ids=[source.fact_id for source in sources],
        math=assertions,
        created_at=NOW,
        created_by="analyst",
    )


def ledger(*records: Fact) -> dict[UUID, Fact]:
    return {record.fact_id: record for record in records}


def unsupported_case(section: str, sentence: str) -> tuple[Claim, ClaimFlag]:
    record = make_claim(sentence, section_id=section)
    (flag,) = unsupported_claim_flags([record])
    return record, flag


def stale_case(
    value: str,
    section: str,
    sentence: str,
    *,
    retrieved: datetime = datetime(2024, 6, 1, tzinfo=UTC),
) -> tuple[Claim, dict[UUID, Fact], ClaimFlag]:
    source = fact(value)
    record = make_claim(sentence, source, section_id=section)
    facts = ledger(source)
    (flag,) = stale_source_flags([record], facts, {DOC_ONE: manifest(retrieved)}, CUTOFF)
    return record, facts, flag


def maths_case(
    values: tuple[str, str],
    stated: str,
    section: str,
    sentence: str,
) -> tuple[Claim, dict[UUID, Fact], ClaimFlag]:
    sources = [fact(values[0]), fact(values[1])]
    assertion = ArithmeticAssertion(
        kind=ArithmeticKind.SUM,
        fact_ids=(sources[0].fact_id, sources[1].fact_id),
        stated=Decimal(stated),
        tolerance=Decimal("0"),
    )
    record = make_claim(sentence, *sources, section_id=section, assertions=(assertion,))
    facts = ledger(*sources)
    (flag,) = math_not_reconciled_flags([record], facts)
    return record, facts, flag


def test_each_flag_has_the_benchmark_severity() -> None:
    assert severity_of(FlagKind.UNSUPPORTED_CLAIM) is Severity.CRITICAL
    assert severity_of(FlagKind.NUMBER_WITHOUT_SOURCE) is Severity.CRITICAL
    assert severity_of(FlagKind.MATH_DOES_NOT_RECONCILE) is Severity.CRITICAL
    assert severity_of(FlagKind.INCONSISTENT_FIGURES) is Severity.CRITICAL
    assert severity_of(FlagKind.STALE_SOURCE) is Severity.WARNING


def test_every_flag_kind_has_a_severity() -> None:
    for kind in FlagKind:
        assert severity_of(kind) in {Severity.CRITICAL, Severity.WARNING}


def test_severity_is_not_a_field_of_the_flag() -> None:
    assert "severity" not in ClaimFlag.model_fields


def test_confidence_is_not_a_queue_input() -> None:
    assert "confidence" not in ClaimFlag.model_fields
    assert "confidence" not in ReviewItem.model_fields


def test_materiality_is_the_largest_cited_value_in_the_policy_currency() -> None:
    sources = [fact("1000"), fact("3000")]
    record = make_claim("Revenue reached 3,000 in 2024.", *sources)
    assert claim_materiality(record, ledger(*sources), POLICY) == Decimal("3000")


def test_materiality_uses_the_absolute_value() -> None:
    source = fact("-4000")
    record = make_claim("The loss reached 4,000 in 2024.", source)
    assert claim_materiality(record, ledger(source), POLICY) == Decimal("4000")


def test_other_currencies_and_units_are_not_converted() -> None:
    pounds = fact("9000", currency="GBP")
    rate = fact("50", unit=Unit.PERCENT, currency=None)
    dollars = fact("1500")
    record = make_claim("Revenue reached 1,500 in 2024.", pounds, rate, dollars)
    assert claim_materiality(record, ledger(pounds, rate, dollars), POLICY) == Decimal("1500")
    only_foreign = make_claim("Revenue reached 9,000 in 2024.", pounds)
    assert claim_materiality(only_foreign, ledger(pounds), POLICY) == Decimal("0")


def test_a_claim_without_resolvable_facts_is_not_material() -> None:
    record = make_claim("The market grew strongly.")
    assert claim_materiality(record, {}, POLICY) == Decimal("0")


def test_the_threshold_is_inclusive() -> None:
    at_threshold = fact("2000")
    below = fact("1999.99")
    record = make_claim("Revenue reached 2,000 in 2024.", at_threshold)
    assert claim_materiality(record, ledger(at_threshold), POLICY) >= POLICY.threshold
    record = make_claim("Revenue reached 1,999.99 in 2024.", below)
    assert claim_materiality(record, ledger(below), POLICY) < POLICY.threshold


def test_severity_outranks_materiality() -> None:
    critical_claim, critical = unsupported_case("executive_summary", "The market grew steadily.")
    warning_claim, warning_facts, warning = stale_case(
        "1000000000000", "market_overview", "Revenue reached 1,000bn in 2024."
    )
    queue = rank_flags(
        [warning, critical],
        [warning_claim, critical_claim],
        warning_facts,
        POLICY,
    )
    assert [item.severity for item in queue] == [Severity.CRITICAL, Severity.WARNING]
    assert queue[0].material is False
    assert queue[1].material is True


def test_within_a_severity_material_items_come_first() -> None:
    big_claim, big_facts, big = stale_case(
        "5000", "executive_summary", "Revenue reached 5,000 in 2024."
    )
    small_claim, small_facts, small = stale_case(
        "1000", "market_overview", "Revenue reached 1,000 in 2024."
    )
    facts = {**big_facts, **small_facts}
    queue = rank_flags([small, big], [big_claim, small_claim], facts, POLICY)
    assert [item.flag.flag_id for item in queue] == [big.flag_id, small.flag_id]
    assert [item.material for item in queue] == [True, False]


def test_within_critical_material_items_come_first() -> None:
    big_claim, big_facts, big = maths_case(
        ("5000", "1000"), "10000", "executive_summary", "Revenue summed to 10,000 in 2024."
    )
    small_claim, small_facts, small = maths_case(
        ("1000", "200"), "9999", "market_overview", "Revenue summed to 9,999 in 2024."
    )
    facts = {**big_facts, **small_facts}
    queue = rank_flags([small, big], [big_claim, small_claim], facts, POLICY)
    assert [item.flag.flag_id for item in queue] == [big.flag_id, small.flag_id]
    assert queue[0].materiality == Decimal("5000")
    assert queue[0].material is True
    assert queue[1].material is False


def test_equal_items_are_ordered_by_flag_id() -> None:
    first_claim, first = unsupported_case("executive_summary", "The market grew steadily.")
    second_claim, second = unsupported_case("market_overview", "The market grew strongly.")
    queue = rank_flags([first, second], [first_claim, second_claim], {}, POLICY)
    assert [str(item.flag.flag_id) for item in queue] == sorted(
        (str(first.flag_id), str(second.flag_id))
    )


def test_queue_order_is_independent_of_input_order() -> None:
    critical_claim, critical = unsupported_case("executive_summary", "The market grew steadily.")
    warning_claim, warning_facts, warning = stale_case(
        "5000", "market_overview", "Revenue reached 5,000 in 2024."
    )
    claims = [critical_claim, warning_claim]
    forward = rank_flags([critical, warning], claims, warning_facts, POLICY)
    backward = rank_flags([warning, critical], claims, warning_facts, POLICY)
    assert forward == backward


def test_repeating_a_flag_does_not_repeat_the_queue() -> None:
    record, flag = unsupported_case("market_overview", "The market grew steadily.")
    once = rank_flags([flag], [record], {}, POLICY)
    assert rank_flags([flag, flag], [record], {}, POLICY) == once


def test_a_flag_without_its_claim_stays_in_the_queue() -> None:
    _, flag = unsupported_case("market_overview", "The market grew steadily.")
    (item,) = rank_flags([flag], [], {}, POLICY)
    assert item.flag == flag
    assert item.materiality == Decimal("0")
    assert item.material is False


def test_a_forged_severity_is_refused() -> None:
    record, flag = unsupported_case("market_overview", "The market grew steadily.")
    (item,) = rank_flags([flag], [record], {}, POLICY)
    with pytest.raises(ValidationError, match="severity does not match"):
        ReviewItem(
            flag=item.flag,
            severity=Severity.WARNING,
            materiality=item.materiality,
            material=item.material,
        )


def test_a_negative_materiality_is_refused() -> None:
    record, flag = unsupported_case("market_overview", "The market grew steadily.")
    (item,) = rank_flags([flag], [record], {}, POLICY)
    with pytest.raises(ValidationError):
        ReviewItem(
            flag=item.flag,
            severity=item.severity,
            materiality=Decimal("-1"),
            material=False,
        )


def test_an_extra_queue_field_is_refused() -> None:
    record, flag = unsupported_case("market_overview", "The market grew steadily.")
    (item,) = rank_flags([flag], [record], {}, POLICY)
    with pytest.raises(ValidationError):
        ReviewItem(
            flag=item.flag,
            severity=item.severity,
            materiality=item.materiality,
            material=item.material,
            confidence=Decimal("0.9"),
        )


def test_a_queue_item_is_frozen() -> None:
    record, flag = unsupported_case("market_overview", "The market grew steadily.")
    (item,) = rank_flags([flag], [record], {}, POLICY)
    with pytest.raises(ValidationError):
        item.material = True  # type: ignore[misc]


@pytest.mark.parametrize(
    "payload",
    [
        {"threshold": Decimal("0"), "currency": "USD"},
        {"threshold": Decimal("-1"), "currency": "USD"},
        {"threshold": Decimal("2000"), "currency": "usd"},
        {"threshold": Decimal("2000"), "currency": "US"},
    ],
)
def test_a_bad_materiality_policy_is_refused(payload: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        MaterialityPolicy.model_validate(payload)


def test_the_policy_is_frozen_and_closed() -> None:
    with pytest.raises(ValidationError):
        POLICY.threshold = Decimal("1")  # type: ignore[misc]
    with pytest.raises(ValidationError):
        MaterialityPolicy.model_validate(
            {"threshold": Decimal("2000"), "currency": "USD", "note": "cover"}
        )
