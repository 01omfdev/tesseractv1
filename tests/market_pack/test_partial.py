"""T2 — the partial pack: only the series the ledger stores, refusals by name."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError

from cddw.market_pack.partial import (
    PARTIAL_METRICS,
    PartialPackError,
    PartialRow,
    build_partial_pack,
    partial_build_from_ledger,
)
from cddw.source_ledger.documents import DocumentManifest, LicenceClass, ingest_document
from cddw.source_ledger.enums import Basis, ExtractionMethod, FactStatus, Unit
from cddw.source_ledger.models import Fact

CLIENT = UUID(int=1)
ENGAGEMENT = UUID(int=2)
ENTITY = UUID(int=3)
CREATED_AT = datetime(2026, 11, 21, 9, 0, tzinfo=UTC)
YEARS = (date(2024, 9, 30), date(2025, 9, 30))


def make_manifest(tmp_path: Path) -> tuple[Path, DocumentManifest]:
    filing = tmp_path / "sage.htm"
    filing.write_text("<html><body>Synthetic Sage filing</body></html>", encoding="utf-8")
    manifest = ingest_document(
        filing,
        licence_class=LicenceClass.PUBLIC,
        retrieved_at=CREATED_AT,
        created_by="test",
        source_url="https://www.sage.com/synthetic.htm",
    )
    return filing, manifest


def fact(
    metric_id: str,
    value: str,
    *,
    manifest: DocumentManifest,
    period_end: date | None = None,
    instant: date | None = None,
    engagement_id: UUID = ENGAGEMENT,
) -> Fact:
    period_start = None
    if instant is None:
        assert period_end is not None
        period_start = date(period_end.year - 1, 10, 1)
    return Fact(
        fact_id=uuid4(),
        client_id=CLIENT,
        engagement_id=engagement_id,
        entity_id=ENTITY,
        metric_id=metric_id,
        registry_version=1,
        period_start=period_start,
        period_end=period_end,
        instant=instant,
        value=Decimal(value),
        unit=Unit.CURRENCY,
        scale=1_000_000,
        currency="GBP",
        basis=Basis.REPORTED,
        source_doc_id=manifest.doc_id,
        source_locator=f"ixbrl:gb:{metric_id}|{period_end or instant}|1",
        extraction_method=ExtractionMethod.XBRL,
        extractor_version="test",
        verified_locator_resolves=True,
        status=FactStatus.APPROVED,
        created_at=CREATED_AT,
        created_by="test",
    )


def sage_ledger(manifest: DocumentManifest) -> tuple[Fact, ...]:
    return (
        fact("gross_profit", "2164000000", manifest=manifest, period_end=YEARS[0]),
        fact("gross_profit", "2330000000", manifest=manifest, period_end=YEARS[1]),
        fact("ebit", "451000000", manifest=manifest, period_end=YEARS[0]),
        fact("ebit", "492000000", manifest=manifest, period_end=YEARS[1]),
        fact("net_income", "314000000", manifest=manifest, period_end=YEARS[0]),
        fact("net_income", "361000000", manifest=manifest, period_end=YEARS[1]),
        fact("capex", "169000000", manifest=manifest, period_end=YEARS[0]),
        fact("capex", "183000000", manifest=manifest, period_end=YEARS[1]),
        fact("net_debt", "1189000000", manifest=manifest, instant=YEARS[1]),
    )


def full_series(manifest: DocumentManifest) -> tuple[Fact, ...]:
    years = (date(2022, 12, 31), date(2023, 12, 31), date(2024, 12, 31))
    return tuple(
        fact(metric_id, value, manifest=manifest, period_end=end)
        for metric_id, values in (
            ("revenue", ("1000000000", "1100000000", "1200000000")),
            ("ebit", ("100000000", "150000000", "200000000")),
            ("net_income", ("50000000", "80000000", "120000000")),
        )
        for end, value in zip(years, values, strict=True)
    )


def test_a_sage_shaped_ledger_builds_a_partial_pack_without_a_revenue_row(
    tmp_path: Path,
) -> None:
    filing, manifest = make_manifest(tmp_path)

    build = partial_build_from_ledger(
        sage_ledger(manifest),
        engagement_id=ENGAGEMENT,
        manifest=manifest,
        source_note="Synthetic Sage",
        entity_name="The Sage Group plc",
        filing=filing,
    )

    assert build.periods == YEARS
    assert [row.metric_id for row in build.rows] == list(PARTIAL_METRICS)
    net_debt = build.rows[-1]
    assert net_debt.facts[0] is None
    assert net_debt.facts[1] is not None
    assert net_debt.facts[1].instant == YEARS[-1]
    assert all(row.metric_id != "revenue" for row in build.rows)
    assert all(fact.metric_id != "revenue" for fact in build.facts)

    pack = build_partial_pack(build)
    assert [section.section_id for section in pack.sections] == list(PARTIAL_METRICS)
    assert len(pack.statements) == len(PARTIAL_METRICS)
    assert pack.sections[0].statements[0].text == (
        "Gross profit was 2,164 million GBP in FY2024 and 2,330 million GBP in FY2025."
    )
    assert pack.sections[-1].statements[0].text == (
        "Net debt was 1,189 million GBP at 30 September 2025."
    )


def test_a_full_series_company_is_refused_by_the_partial_path(tmp_path: Path) -> None:
    _, manifest = make_manifest(tmp_path)

    with pytest.raises(PartialPackError, match="belongs on the full page"):
        partial_build_from_ledger(
            full_series(manifest),
            engagement_id=ENGAGEMENT,
            manifest=manifest,
            source_note="Synthetic plc",
            entity_name="Synthetic plc",
        )


def test_a_partial_pack_with_a_fabricated_series_is_refused(tmp_path: Path) -> None:
    _, manifest = make_manifest(tmp_path)
    revenue = fact("revenue", "1200000000", manifest=manifest, period_end=YEARS[-1])
    arr = fact("arr", "900000000", manifest=manifest, period_end=YEARS[-1])

    with pytest.raises(ValidationError, match="no revenue row"):
        PartialRow(metric_id="revenue", label="Revenue", facts=(revenue,))
    with pytest.raises(ValidationError, match="no row for this metric"):
        PartialRow(metric_id="arr", label="ARR", facts=(arr,))
    with pytest.raises(PartialPackError, match="refusing to drop or invent it"):
        partial_build_from_ledger(
            (*sage_ledger(manifest), arr),
            engagement_id=ENGAGEMENT,
            manifest=manifest,
            source_note="Synthetic Sage",
            entity_name="The Sage Group plc",
        )
