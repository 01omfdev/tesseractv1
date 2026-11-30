from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError

from cddw.source_ledger import (
    Basis,
    BBox,
    ExportBlocked,
    ExtractionMethod,
    Fact,
    FactContractError,
    FactNotVerifiable,
    FactStatus,
    Unit,
    approve,
    assert_exportable,
    supersede,
)

NOW = datetime(2026, 11, 21, 12, 0, tzinfo=UTC)


def pdf_fact(**overrides: object) -> Fact:
    data: dict[str, object] = {
        "fact_id": UUID(int=1),
        "client_id": UUID(int=2),
        "engagement_id": UUID(int=3),
        "entity_id": UUID(int=4),
        "metric_id": "revenue",
        "registry_version": 1,
        "period_start": date(2024, 1, 1),
        "period_end": date(2024, 12, 31),
        "value": Decimal("1234000"),
        "unit": Unit.CURRENCY,
        "scale": 1000,
        "currency": "USD",
        "basis": Basis.REPORTED,
        "source_doc_id": UUID(int=5),
        "source_page": 42,
        "quote": "Revenue 1,234",
        "quote_char_start": 0,
        "quote_char_end": 13,
        "bbox": BBox(x0=1, y0=2, x1=3, y1=4),
        "extraction_method": ExtractionMethod.TABLE,
        "extractor_version": "test-0",
        "verified_quote_on_page": True,
        "verified_bbox_contains": True,
        "verified_table_reconciles": True,
        "created_at": NOW,
        "created_by": "tester",
    }
    data.update(overrides)
    return Fact.model_validate(data)


def xbrl_fact(**overrides: object) -> Fact:
    data: dict[str, object] = {
        "fact_id": UUID(int=1),
        "client_id": UUID(int=2),
        "engagement_id": UUID(int=3),
        "entity_id": UUID(int=4),
        "metric_id": "revenue",
        "registry_version": 1,
        "instant": date(2024, 12, 31),
        "value": Decimal("1234000000"),
        "unit": Unit.CURRENCY,
        "scale": 1_000_000_000,
        "currency": "USD",
        "basis": Basis.REPORTED,
        "source_doc_id": UUID(int=5),
        "source_locator": "us-gaap:Revenues|c-2024|USD|0000000000-24-000001",
        "extraction_method": ExtractionMethod.XBRL,
        "extractor_version": "test-0",
        "verified_locator_resolves": True,
        "created_at": NOW,
        "created_by": "tester",
    }
    data.update(overrides)
    return Fact.model_validate(data)


def test_pdf_fact_builds() -> None:
    fact = pdf_fact()
    assert fact.evidence_verified
    assert not fact.exportable


def test_xbrl_fact_builds() -> None:
    fact = xbrl_fact()
    assert fact.evidence_verified
    assert fact.source_page is None


def test_xbrl_requires_locator() -> None:
    with pytest.raises(ValidationError, match="source_locator"):
        xbrl_fact(source_locator=None)


def test_xbrl_rejects_page_evidence() -> None:
    with pytest.raises(ValidationError, match="locator, not page evidence"):
        xbrl_fact(quote="Revenue 1,234", quote_char_start=0, quote_char_end=13)


def test_pdf_requires_quote() -> None:
    with pytest.raises(ValidationError, match="quote and bbox"):
        pdf_fact(quote=None)


def test_pdf_requires_bbox() -> None:
    with pytest.raises(ValidationError, match="quote and bbox"):
        pdf_fact(bbox=None)


def test_pdf_requires_offsets() -> None:
    with pytest.raises(ValidationError, match="character offsets"):
        pdf_fact(quote_char_start=None)


def test_quote_offsets_must_span_quote() -> None:
    with pytest.raises(ValidationError, match="span exactly"):
        pdf_fact(quote_char_end=12)


def test_quote_offsets_must_increase() -> None:
    with pytest.raises(ValidationError, match="greater than"):
        pdf_fact(quote_char_start=13, quote_char_end=0)


def test_blank_quote_rejected() -> None:
    with pytest.raises(ValidationError, match="must not be blank"):
        pdf_fact(quote="   ", quote_char_start=0, quote_char_end=3)


def test_period_and_instant_conflict() -> None:
    with pytest.raises(ValidationError, match="never both"):
        pdf_fact(instant=date(2024, 12, 31))


def test_period_is_required() -> None:
    with pytest.raises(ValidationError, match="instant or a full period"):
        pdf_fact(period_start=None)


def test_period_order() -> None:
    with pytest.raises(ValidationError, match="must not be after"):
        pdf_fact(period_start=date(2025, 1, 1), period_end=date(2024, 1, 1))


def test_currency_belongs_only_to_currency_units() -> None:
    with pytest.raises(ValidationError, match="currency is required"):
        pdf_fact(unit=Unit.COUNT)


def test_currency_unit_requires_currency() -> None:
    with pytest.raises(ValidationError, match="currency is required"):
        pdf_fact(currency=None)


def test_currency_code_format() -> None:
    with pytest.raises(ValidationError):
        pdf_fact(currency="usd")


def test_scale_is_whitelisted() -> None:
    with pytest.raises(ValidationError):
        pdf_fact(scale=2)


def test_non_finite_value_rejected() -> None:
    with pytest.raises(ValidationError):
        pdf_fact(value=Decimal("Infinity"))


def test_confidence_bounds() -> None:
    with pytest.raises(ValidationError):
        pdf_fact(confidence=Decimal("1.5"))


def test_naive_timestamp_rejected() -> None:
    with pytest.raises(ValidationError, match="timezone-aware"):
        pdf_fact(created_at=datetime(2026, 11, 21, 12, 0))


def test_extra_field_rejected() -> None:
    with pytest.raises(ValidationError):
        pdf_fact(unknown_field="x")


def test_metric_id_format() -> None:
    with pytest.raises(ValidationError):
        pdf_fact(metric_id="Revenue")


def test_fact_is_frozen() -> None:
    fact = pdf_fact()
    with pytest.raises(ValidationError):
        fact.value = Decimal("1")


def test_self_supersede_rejected() -> None:
    with pytest.raises(ValidationError, match="supersede itself"):
        pdf_fact(supersedes_fact_id=UUID(int=1))


def test_approved_requires_evidence() -> None:
    with pytest.raises(ValidationError, match="evidence checks"):
        pdf_fact(status=FactStatus.APPROVED, verified_bbox_contains=False)


def test_xbrl_approval_requires_locator_verification() -> None:
    with pytest.raises(ValidationError, match="evidence checks"):
        xbrl_fact(status=FactStatus.APPROVED, verified_locator_resolves=None)


def test_table_approval_requires_reconciliation() -> None:
    with pytest.raises(ValidationError, match="evidence checks"):
        pdf_fact(status=FactStatus.APPROVED, verified_table_reconciles=False)


def test_pdf_rejects_locator_verification() -> None:
    with pytest.raises(ValidationError, match="xbrl facts only"):
        pdf_fact(verified_locator_resolves=True)


def test_approve_helper() -> None:
    approved = approve(pdf_fact())
    assert approved.status is FactStatus.APPROVED
    assert approved.exportable


def test_approve_unverified_raises() -> None:
    with pytest.raises(FactNotVerifiable):
        approve(pdf_fact(verified_quote_on_page=False))


def test_supersede_chain() -> None:
    prior, replacement = supersede(
        approve(pdf_fact()),
        fact_id=uuid4(),
        created_at=NOW,
        created_by="editor",
    )
    assert prior.status is FactStatus.SUPERSEDED
    assert replacement.status is FactStatus.PROPOSED
    assert replacement.supersedes_fact_id == prior.fact_id
    assert replacement.fact_id != prior.fact_id
    assert not replacement.evidence_verified


def test_only_published_facts_can_be_superseded() -> None:
    with pytest.raises(FactContractError):
        supersede(pdf_fact(), fact_id=uuid4(), created_at=NOW, created_by="editor")


def test_export_gate() -> None:
    with pytest.raises(ExportBlocked):
        assert_exportable(pdf_fact())
    assert_exportable(approve(pdf_fact()))


def test_json_roundtrip() -> None:
    fact = approve(xbrl_fact())
    assert Fact.model_validate_json(fact.model_dump_json()) == fact
