from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from uuid import UUID

import pytest

from cddw.market_pack.one_page import (
    PageError,
    PageIntegrityError,
    SelectedFact,
    SingleSelection,
    annual_facts,
    build_page,
)
from cddw.source_ledger.documents import LicenceClass, ingest_document
from cddw.source_ledger.enums import Basis, ExtractionMethod, FactStatus, Unit
from cddw.source_ledger.ixbrl import parse_ixbrl
from cddw.source_ledger.models import BBox

CLIENT = UUID(int=1)
ENGAGEMENT = UUID(int=2)
ENTITY = UUID(int=3)
CREATED_AT = datetime(2026, 11, 21, 9, 0, tzinfo=UTC)
CAPEX_CONCEPT = "PaymentsToAcquirePropertyPlantAndEquipment"
CAPEX = SingleSelection(
    metric_id="capex",
    label="Capital expenditure",
    concept=CAPEX_CONCEPT,
    period_end=date(2024, 12, 31),
)
CAPEX_FACT = f"""
<ix:hidden>
<ix:nonFraction name="us-gaap:{CAPEX_CONCEPT}" contextRef="c-2022" unitRef="usd"
  decimals="-6" scale="6">60</ix:nonFraction>
<ix:nonFraction name="us-gaap:{CAPEX_CONCEPT}" contextRef="c-2023" unitRef="usd"
  decimals="-6" scale="6">70</ix:nonFraction>
<ix:nonFraction name="us-gaap:{CAPEX_CONCEPT}" contextRef="c-2024" unitRef="usd"
  decimals="-6" scale="6">75</ix:nonFraction>
</ix:hidden>"""


def annual_filing(
    *,
    revenue: tuple[int, ...] = (1_000, 1_100, 1_200),
    ebit: tuple[int, ...] = (100, 150, 200),
    net: tuple[int, ...] = (50, 80, 120),
    years: tuple[int, ...] = (2022, 2023, 2024),
    ebit_years: tuple[int, ...] | None = None,
    net_years: tuple[int, ...] | None = None,
    extra_resources: str = "",
    extra_facts: str = "",
) -> bytes:
    ebit_years = ebit_years or years
    net_years = net_years or years
    all_years = sorted({*years, *ebit_years, *net_years})
    contexts = "".join(
        f"""
<xbrli:context id="c-{year}">
  <xbrli:entity>
    <xbrli:identifier scheme="http://www.sec.gov/CIK">0000000001</xbrli:identifier>
  </xbrli:entity>
  <xbrli:period>
    <xbrli:startDate>{year}-01-01</xbrli:startDate>
    <xbrli:endDate>{year}-12-31</xbrli:endDate>
  </xbrli:period>
</xbrli:context>"""
        for year in all_years
    )

    def facts(concept: str, values: tuple[int, ...], fact_years: tuple[int, ...]) -> str:
        if not values:
            return ""
        return "".join(
            f'<ix:nonFraction name="us-gaap:{concept}" contextRef="c-{year}" unitRef="usd"'
            f' decimals="-6" scale="6">{value:,}</ix:nonFraction>'
            for year, value in zip(fact_years, values, strict=True)
        )

    return f"""<?xml version="1.0" encoding="UTF-8"?>
<html xmlns="http://www.w3.org/1999/xhtml"
      xmlns:ix="http://www.xbrl.org/2013/inlineXBRL"
      xmlns:xbrli="http://www.xbrl.org/2003/instance"
      xmlns:xbrldi="http://xbrl.org/2006/xbrldi"
      xmlns:iso4217="http://www.xbrl.org/2003/iso4217"
      xmlns:us-gaap="http://fasb.org/us-gaap/2025">
<head><title>Synthetic annual report</title></head>
<body>
<ix:header>
<ix:resources>
{contexts}
{extra_resources}
<xbrli:unit id="usd"><xbrli:measure>iso4217:USD</xbrli:measure></xbrli:unit>
</ix:resources>
</ix:header>
<p>Revenue {facts("RevenueFromContractWithCustomerExcludingAssessedTax", revenue, years)}</p>
<p>Operating income {facts("OperatingIncomeLoss", ebit, ebit_years)}</p>
<p>Net income {facts("NetIncomeLoss", net, net_years)}</p>
{extra_facts}
</body>
</html>
""".encode()


def make_page(
    tmp_path: Path,
    data: bytes,
    *,
    singles: tuple[SingleSelection, ...] = (),
):
    path = tmp_path / "filing.htm"
    path.write_bytes(data)
    manifest = ingest_document(
        path,
        licence_class=LicenceClass.PUBLIC,
        retrieved_at=CREATED_AT,
        created_by="test",
        source_url="https://www.sec.gov/synthetic.htm",
    )
    return build_page(
        filing=path,
        entity_name="Synthetic plc",
        manifest=manifest,
        client_id=CLIENT,
        engagement_id=ENGAGEMENT,
        entity_id=ENTITY,
        registry_version=1,
        created_at=CREATED_AT,
        created_by="test",
        source_note="Synthetic source",
        singles=singles,
    )


def test_three_annual_facts_per_series(tmp_path: Path) -> None:
    build = make_page(tmp_path, annual_filing())

    assert build.periods == (date(2022, 12, 31), date(2023, 12, 31), date(2024, 12, 31))
    assert [item.metric_id for item in build.series] == ["revenue", "ebit", "net_income"]
    assert build.series[0].values == (
        Decimal("1000000000"),
        Decimal("1100000000"),
        Decimal("1200000000"),
    )


def test_facts_are_approved_reported_xbrl(tmp_path: Path) -> None:
    build = make_page(tmp_path, annual_filing())

    for fact in build.facts:
        assert fact.basis is Basis.REPORTED
        assert fact.unit is Unit.CURRENCY
        assert fact.currency == "USD"
        assert fact.scale == 1_000_000
        assert fact.status is FactStatus.APPROVED
        assert fact.verified_locator_resolves is True
        assert fact.source_page is None
        assert fact.source_doc_id == build.manifest.doc_id
        assert fact.exportable is True


def test_the_same_filing_yields_the_same_fact_ids(tmp_path: Path) -> None:
    first = make_page(tmp_path, annual_filing())
    second_dir = tmp_path / "again"
    second_dir.mkdir()
    second = make_page(second_dir, annual_filing())

    assert [fact.fact_id for fact in first.facts] == [fact.fact_id for fact in second.facts]


def test_quarterly_and_dimensioned_facts_are_not_selected(tmp_path: Path) -> None:
    resources = """
<xbrli:context id="c-q4-2024">
  <xbrli:entity>
    <xbrli:identifier scheme="http://www.sec.gov/CIK">0000000001</xbrli:identifier>
  </xbrli:entity>
  <xbrli:period>
    <xbrli:startDate>2024-10-01</xbrli:startDate>
    <xbrli:endDate>2024-12-31</xbrli:endDate>
  </xbrli:period>
</xbrli:context>
<xbrli:context id="c-segment-2024">
  <xbrli:entity>
    <xbrli:identifier scheme="http://www.sec.gov/CIK">0000000001</xbrli:identifier>
  </xbrli:entity>
  <xbrli:period>
    <xbrli:startDate>2024-01-01</xbrli:startDate>
    <xbrli:endDate>2024-12-31</xbrli:endDate>
  </xbrli:period>
  <xbrli:scenario>
    <xbrldi:explicitMember dimension="us-gaap:StatementBusinessSegmentsAxis">
      us-gaap:ConsumerSegmentMember</xbrldi:explicitMember>
  </xbrli:scenario>
</xbrli:context>"""
    facts = """
<ix:hidden>
<ix:nonFraction name="us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax"
  contextRef="c-q4-2024" unitRef="usd" decimals="-6" scale="6">333</ix:nonFraction>
<ix:nonFraction name="us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax"
  contextRef="c-segment-2024" unitRef="usd" decimals="-6" scale="6">700</ix:nonFraction>
</ix:hidden>"""
    build = make_page(tmp_path, annual_filing(extra_resources=resources, extra_facts=facts))

    assert build.series[0].values[-1] == Decimal("1200000000")


def test_identical_duplicates_are_not_ambiguous(tmp_path: Path) -> None:
    facts = """
<ix:hidden>
<ix:nonFraction name="us-gaap:NetIncomeLoss" contextRef="c-2024" unitRef="usd"
  decimals="-6" scale="6">120</ix:nonFraction>
</ix:hidden>"""
    build = make_page(tmp_path, annual_filing(extra_facts=facts))

    assert build.series[2].values[-1] == Decimal("120000000")


def test_conflicting_duplicates_are_refused(tmp_path: Path) -> None:
    facts = """
<ix:hidden>
<ix:nonFraction name="us-gaap:NetIncomeLoss" contextRef="c-2024" unitRef="usd"
  decimals="-6" scale="6">121</ix:nonFraction>
</ix:hidden>"""
    with pytest.raises(PageError, match="ambiguous"):
        make_page(tmp_path, annual_filing(extra_facts=facts))


def test_a_missing_concept_is_refused(tmp_path: Path) -> None:
    with pytest.raises(PageError, match="fewer than 3"):
        make_page(tmp_path, annual_filing(net=()))


def test_two_years_are_refused(tmp_path: Path) -> None:
    with pytest.raises(PageError, match="fewer than 3"):
        make_page(
            tmp_path,
            annual_filing(
                revenue=(1_100, 1_200),
                ebit=(150, 200),
                net=(80, 120),
                years=(2023, 2024),
            ),
        )


def test_series_must_cover_the_same_years(tmp_path: Path) -> None:
    with pytest.raises(PageError, match="same three years"):
        make_page(
            tmp_path,
            annual_filing(ebit=(90, 100, 150), ebit_years=(2021, 2022, 2023)),
        )


def test_a_changed_file_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "filing.htm"
    path.write_bytes(annual_filing())
    manifest = ingest_document(
        path,
        licence_class=LicenceClass.PUBLIC,
        retrieved_at=CREATED_AT,
        created_by="test",
    )
    path.write_bytes(annual_filing(revenue=(1_001, 1_101, 1_201)))

    with pytest.raises(PageIntegrityError, match="sha256"):
        build_page(
            filing=path,
            entity_name="Synthetic plc",
            manifest=manifest,
            client_id=CLIENT,
            engagement_id=ENGAGEMENT,
            entity_id=ENTITY,
            registry_version=1,
            created_at=CREATED_AT,
            created_by="test",
            source_note="Synthetic source",
        )


def test_a_pdf_manifest_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "filing.htm"
    path.write_bytes(annual_filing())
    manifest = ingest_document(
        path,
        licence_class=LicenceClass.PUBLIC,
        retrieved_at=CREATED_AT,
        created_by="test",
    )

    with pytest.raises(PageError, match="iXBRL/HTML"):
        build_page(
            filing=path,
            entity_name="Synthetic plc",
            manifest=manifest.model_copy(update={"media_type": "application/pdf"}),
            client_id=CLIENT,
            engagement_id=ENGAGEMENT,
            entity_id=ENTITY,
            registry_version=1,
            created_at=CREATED_AT,
            created_by="test",
            source_note="Synthetic source",
        )


def test_annual_selection_uses_the_latest_three_years(tmp_path: Path) -> None:
    document = parse_ixbrl(
        annual_filing(
            revenue=(900, 1_000, 1_100, 1_200),
            ebit=(80, 100, 150, 200),
            net=(40, 50, 80, 120),
            years=(2021, 2022, 2023, 2024),
        )
    )
    chosen = annual_facts(document, "OperatingIncomeLoss")

    assert sorted(chosen) == [date(2022, 12, 31), date(2023, 12, 31), date(2024, 12, 31)]
    assert chosen[date(2024, 12, 31)].value == Decimal("200000000")


def test_a_single_is_cited_with_its_evidence(tmp_path: Path) -> None:
    build = make_page(tmp_path, annual_filing(extra_facts=CAPEX_FACT), singles=(CAPEX,))

    assert len(build.facts) == 10
    single = build.singles[0]
    assert single.label == "Capital expenditure"
    assert single.fact.metric_id == "capex"
    assert single.fact.value == Decimal("75000000")
    assert single.fact.period_end == date(2024, 12, 31)
    assert single.fact.status is FactStatus.APPROVED
    assert single.fact.extraction_method is ExtractionMethod.XBRL
    assert single.fact.source_locator.startswith("ixbrl:")
    assert build.facts[-1] == single.fact


def test_a_single_outside_the_page_years_is_refused(tmp_path: Path) -> None:
    outside = CAPEX.model_copy(update={"period_end": date(2021, 12, 31)})

    with pytest.raises(PageError, match="outside the page's years"):
        make_page(tmp_path, annual_filing(), singles=(outside,))


def test_a_single_cannot_repeat_a_series_metric(tmp_path: Path) -> None:
    collide = CAPEX.model_copy(update={"metric_id": "revenue"})

    with pytest.raises(PageError, match="cannot repeat a series metric"):
        make_page(tmp_path, annual_filing(), singles=(collide,))


def test_a_repeated_single_is_refused(tmp_path: Path) -> None:
    with pytest.raises(PageError, match="selection repeats"):
        make_page(tmp_path, annual_filing(extra_facts=CAPEX_FACT), singles=(CAPEX, CAPEX))


def test_a_missing_single_concept_is_refused(tmp_path: Path) -> None:
    with pytest.raises(PageError, match="fewer than 3"):
        make_page(tmp_path, annual_filing(), singles=(CAPEX,))


def test_an_ambiguous_single_is_refused(tmp_path: Path) -> None:
    conflicting = f"""
<ix:hidden>
<ix:nonFraction name="us-gaap:{CAPEX_CONCEPT}" contextRef="c-2024" unitRef="usd"
  decimals="-6" scale="6">76</ix:nonFraction>
</ix:hidden>"""

    with pytest.raises(PageError, match="ambiguous"):
        make_page(
            tmp_path,
            annual_filing(extra_facts=CAPEX_FACT + conflicting),
            singles=(CAPEX,),
        )


def test_a_single_that_is_not_a_whole_million_is_refused(tmp_path: Path) -> None:
    fractional = f"""
<ix:hidden>
<ix:nonFraction name="us-gaap:{CAPEX_CONCEPT}" contextRef="c-2022" unitRef="usd"
  decimals="-6" scale="6">60</ix:nonFraction>
<ix:nonFraction name="us-gaap:{CAPEX_CONCEPT}" contextRef="c-2023" unitRef="usd"
  decimals="-6" scale="6">70</ix:nonFraction>
<ix:nonFraction name="us-gaap:{CAPEX_CONCEPT}" contextRef="c-2024" unitRef="usd"
  decimals="0" scale="0">75000001</ix:nonFraction>
</ix:hidden>"""

    with pytest.raises(PageError, match="refusing to round"):
        make_page(tmp_path, annual_filing(extra_facts=fractional), singles=(CAPEX,))


def test_a_single_fact_must_be_approved_xbrl_with_evidence(tmp_path: Path) -> None:
    build = make_page(tmp_path, annual_filing(extra_facts=CAPEX_FACT), singles=(CAPEX,))
    fact = build.singles[0].fact

    with pytest.raises(ValueError, match="approved"):
        SelectedFact(
            label="Capital expenditure",
            concept=CAPEX_CONCEPT,
            fact=fact.model_copy(update={"status": FactStatus.PROPOSED}),
        )

    quote = "Capital expenditure 75"
    pdf_fact = fact.model_copy(
        update={
            "source_locator": None,
            "source_page": 1,
            "quote": quote,
            "quote_char_start": 0,
            "quote_char_end": len(quote),
            "bbox": BBox(x0=0.1, y0=0.1, x1=1.0, y1=1.0),
            "extraction_method": ExtractionMethod.TABLE,
            "verified_locator_resolves": None,
            "verified_quote_on_page": True,
            "verified_bbox_contains": True,
            "verified_table_reconciles": True,
        }
    )
    with pytest.raises(ValueError, match="XBRL"):
        SelectedFact(
            label="Capital expenditure",
            concept=CAPEX_CONCEPT,
            fact=pdf_fact,
        )
    with pytest.raises(ValueError, match="locator"):
        SelectedFact(
            label="Capital expenditure",
            concept=CAPEX_CONCEPT,
            fact=fact.model_copy(update={"source_locator": None}),
        )
    with pytest.raises(ValueError, match="period"):
        SelectedFact(
            label="Capital expenditure",
            concept=CAPEX_CONCEPT,
            fact=fact.model_copy(update={"period_end": None}),
        )
