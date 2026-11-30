"""T2 — the Market Pack draft is named sections over the page's facts."""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path
from uuid import UUID

import pytest
from pydantic import ValidationError

from cddw.market_pack import (
    DraftStatement,
    FactRef,
    MarketPack,
    PackSection,
    PageBuild,
    PageError,
    SingleSelection,
    build_pack,
    build_page,
    statement_fact_ids,
)
from cddw.source_ledger.documents import LicenceClass, ingest_document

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


def annual_filing(*, extra_facts: str = "") -> bytes:
    years = (2022, 2023, 2024)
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
        for year in years
    )

    def facts(concept: str, values: tuple[int, ...]) -> str:
        return "".join(
            f'<ix:nonFraction name="us-gaap:{concept}" contextRef="c-{year}" unitRef="usd"'
            f' decimals="-6" scale="6">{value:,}</ix:nonFraction>'
            for year, value in zip(years, values, strict=True)
        )

    return f"""<?xml version="1.0" encoding="UTF-8"?>
<html xmlns="http://www.w3.org/1999/xhtml"
      xmlns:ix="http://www.xbrl.org/2013/inlineXBRL"
      xmlns:xbrli="http://www.xbrl.org/2003/instance"
      xmlns:us-gaap="http://fasb.org/us-gaap/2025">
<head><title>Synthetic annual report</title></head>
<body>
<ix:header>
<ix:resources>
{contexts}
<xbrli:unit id="usd"><xbrli:measure>iso4217:USD</xbrli:measure></xbrli:unit>
</ix:resources>
</ix:header>
<p>Revenue {facts("RevenueFromContractWithCustomerExcludingAssessedTax", (1_000, 1_100, 1_200))}</p>
<p>Operating income {facts("OperatingIncomeLoss", (100, 150, 200))}</p>
<p>Net income {facts("NetIncomeLoss", (50, 80, 120))}</p>
{extra_facts}
</body>
</html>
""".encode()


def make_page(tmp_path: Path, *, singles: tuple[SingleSelection, ...] = ()) -> PageBuild:
    filing = tmp_path / "filing.htm"
    filing.write_bytes(annual_filing(extra_facts=CAPEX_FACT if singles else ""))
    manifest = ingest_document(
        filing,
        licence_class=LicenceClass.PUBLIC,
        retrieved_at=CREATED_AT,
        created_by="test",
        source_url="https://www.sec.gov/synthetic.htm",
    )
    return build_page(
        filing=filing,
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


def make_pack(tmp_path: Path) -> MarketPack:
    return build_pack(make_page(tmp_path))


def test_the_pack_has_two_named_sections_in_order(tmp_path: Path) -> None:
    pack = make_pack(tmp_path)

    assert [section.section_id for section in pack.sections] == [
        "revenue_trend",
        "profitability",
    ]
    assert [section.title for section in pack.sections] == [
        "Revenue trend",
        "Profitability",
    ]
    assert [len(section.statements) for section in pack.sections] == [1, 1]


def test_revenue_trend_names_the_three_revenue_facts(tmp_path: Path) -> None:
    pack = make_pack(tmp_path)
    section = pack.sections[0]
    statement = section.statements[0]

    assert statement.text == (
        "Revenue was 1,000 million US dollars in FY2022, "
        "1,100 million US dollars in FY2023, and 1,200 million US dollars in FY2024."
    )
    assert [ref.metric_id for ref in statement.facts] == ["revenue", "revenue", "revenue"]
    assert [ref.period_end.year for ref in statement.facts] == [2022, 2023, 2024]


def test_profitability_names_operating_income_then_net_income(tmp_path: Path) -> None:
    pack = make_pack(tmp_path)
    statement = pack.sections[1].statements[0]

    assert statement.text == (
        "Operating income was 100 million US dollars in FY2022, "
        "150 million US dollars in FY2023, and 200 million US dollars in FY2024; "
        "net income was 50 million US dollars in FY2022, "
        "80 million US dollars in FY2023, and 120 million US dollars in FY2024."
    )
    assert [ref.metric_id for ref in statement.facts] == [
        "ebit",
        "ebit",
        "ebit",
        "net_income",
        "net_income",
        "net_income",
    ]


def test_no_section_needs_a_fact_the_page_does_not_hold(tmp_path: Path) -> None:
    pack = make_pack(tmp_path)

    metrics = {ref.metric_id for statement in pack.statements for ref in statement.facts}
    assert metrics == {"revenue", "ebit", "net_income"}
    assert all(section.section_id != "market_size" for section in pack.sections)


def test_a_statement_must_carry_its_section_id() -> None:
    statement = DraftStatement(
        section_id="profitability",
        text="Revenue was recorded over the period.",
    )

    with pytest.raises(ValidationError, match="every statement"):
        PackSection(section_id="revenue_trend", title="Revenue trend", statements=(statement,))


def test_section_ids_must_not_repeat() -> None:
    statement = DraftStatement(
        section_id="revenue_trend",
        text="Revenue was flat over the period.",
    )
    section = PackSection(
        section_id="revenue_trend",
        title="Revenue trend",
        statements=(statement,),
    )

    with pytest.raises(ValidationError, match="must not repeat"):
        MarketPack(sections=(section, section))


def test_a_statement_resolves_to_the_page_fact_ids(tmp_path: Path) -> None:
    build = make_page(tmp_path)
    statement = build_pack(build).statements[0]

    assert statement_fact_ids(statement, build.facts) == tuple(
        fact.fact_id for fact in build.series[0].facts
    )


def test_an_uncited_statement_cannot_resolve() -> None:
    statement = DraftStatement(
        section_id="profitability",
        text="Revenue was recorded over the period.",
        facts=(),
    )

    with pytest.raises(PageError, match="no citations"):
        statement_fact_ids(statement, ())


def test_a_statement_with_an_unresolved_fact_cannot_resolve(tmp_path: Path) -> None:
    build = make_page(tmp_path)
    statement = DraftStatement(
        section_id="profitability",
        text="Revenue was recorded over the period.",
        facts=(FactRef(metric_id="revenue", period_end=date(2030, 12, 31)),),
    )

    with pytest.raises(PageError, match="no such fact"):
        statement_fact_ids(statement, build.facts)


def test_a_single_adds_its_own_section_after_the_two(tmp_path: Path) -> None:
    build = make_page(tmp_path, singles=(CAPEX,))
    pack = build_pack(build)

    assert [section.section_id for section in pack.sections] == [
        "revenue_trend",
        "profitability",
        "capex",
    ]
    assert [section.title for section in pack.sections] == [
        "Revenue trend",
        "Profitability",
        "Capital expenditure",
    ]
    statement = pack.sections[2].statements[0]
    assert statement.text == "Capital expenditure was 75 million US dollars in FY2024."
    assert [ref.metric_id for ref in statement.facts] == ["capex"]
    assert statement_fact_ids(statement, build.facts) == (build.singles[0].fact.fact_id,)
