from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from uuid import UUID

import pytest
from openpyxl import load_workbook
from openpyxl.comments import Comment
from openpyxl.utils import get_column_letter

from cddw.market_pack.one_page import (
    YEARS,
    MetricSeries,
    PageBuild,
    PageError,
    SelectedFact,
)
from cddw.market_pack.pack import (
    DraftStatement,
    FactRef,
    MarketPack,
    PackSection,
    build_pack,
    statement_fact_ids,
)
from cddw.report_composer.sheet_page import (
    DEFAULT_COLUMN_WIDTH,
    parse_fact_ids,
    render_page,
    verify_page,
)
from cddw.source_ledger.documents import DocumentManifest, LicenceClass, doc_id_for
from cddw.source_ledger.enums import Basis, ExtractionMethod, FactStatus, Unit
from cddw.source_ledger.identity import with_derived_id
from cddw.source_ledger.models import Fact

SHA = "a" * 64
CREATED_AT = datetime(2026, 11, 21, 9, 0, tzinfo=UTC)
PERIOD_YEARS = (2022, 2023, 2024)
CAPEX_CONCEPT = "PaymentsToAcquirePropertyPlantAndEquipment"
VALUES = {
    "revenue": (1_000, 1_100, 1_200),
    "ebit": (100, 150, 200),
    "net_income": (50, 80, 120),
}
CONCEPTS = {
    "revenue": "RevenueFromContractWithCustomerExcludingAssessedTax",
    "ebit": "OperatingIncomeLoss",
    "net_income": "NetIncomeLoss",
}


def manifest(*, source_url: str | None = "https://www.sec.gov/synthetic.htm") -> DocumentManifest:
    return DocumentManifest(
        doc_id=doc_id_for(SHA),
        sha256=SHA,
        filename="filing.htm",
        media_type="text/html",
        byte_size=4_096,
        source_url=source_url,
        retrieved_at=CREATED_AT,
        licence_class=LicenceClass.PUBLIC,
        created_at=CREATED_AT,
        created_by="test",
    )


def series(metric_id: str, values: tuple[int, ...]) -> MetricSeries:
    facts = []
    for year, value in zip(PERIOD_YEARS, values, strict=True):
        concept = CONCEPTS[metric_id]
        draft = Fact(
            fact_id=UUID(int=0),
            client_id=UUID(int=1),
            engagement_id=UUID(int=2),
            entity_id=UUID(int=3),
            metric_id=metric_id,
            registry_version=1,
            period_start=date(year, 1, 1),
            period_end=date(year, 12, 31),
            value=Decimal(value) * Decimal(1_000_000),
            unit=Unit.CURRENCY,
            scale=1_000_000,
            currency="USD",
            basis=Basis.REPORTED,
            source_doc_id=doc_id_for(SHA),
            source_locator=f"ixbrl:us-gaap:{concept}|d-{year}-01-01-{year}-12-31|USD|1",
            extraction_method=ExtractionMethod.XBRL,
            extractor_version="test",
            verified_locator_resolves=True,
            status=FactStatus.APPROVED,
            created_at=CREATED_AT,
            created_by="test",
        )
        facts.append(with_derived_id(draft))
    return MetricSeries(
        metric_id=metric_id,
        label=metric_id.replace("_", " ").title(),
        concept=CONCEPTS[metric_id],
        facts=tuple(facts),
    )


def make_build(*, source_url: str | None = "https://www.sec.gov/synthetic.htm") -> PageBuild:
    return PageBuild(
        filing=Path("filing.htm"),
        entity_name="Synthetic plc",
        manifest=manifest(source_url=source_url),
        source_note="Synthetic source",
        series=tuple(series(metric_id, values) for metric_id, values in VALUES.items()),
    )


def make_pack() -> MarketPack:
    return build_pack(make_build())


def single(
    *,
    metric_id: str = "capex",
    label: str = "Capital expenditure",
    year: int = 2024,
    value: int = 75,
) -> SelectedFact:
    draft = Fact(
        fact_id=UUID(int=0),
        client_id=UUID(int=1),
        engagement_id=UUID(int=2),
        entity_id=UUID(int=3),
        metric_id=metric_id,
        registry_version=1,
        period_start=date(year, 1, 1),
        period_end=date(year, 12, 31),
        value=Decimal(value) * Decimal(1_000_000),
        unit=Unit.CURRENCY,
        scale=1_000_000,
        currency="USD",
        basis=Basis.REPORTED,
        source_doc_id=doc_id_for(SHA),
        source_locator=f"ixbrl:us-gaap:{CAPEX_CONCEPT}|d-{year}-01-01-{year}-12-31|USD|1",
        extraction_method=ExtractionMethod.XBRL,
        extractor_version="test",
        verified_locator_resolves=True,
        status=FactStatus.APPROVED,
        created_at=CREATED_AT,
        created_by="test",
    )
    return SelectedFact(
        label=label,
        concept=CAPEX_CONCEPT,
        fact=with_derived_id(draft),
    )


def make_build_with_singles(*singles: SelectedFact) -> PageBuild:
    base = make_build()
    return PageBuild(
        filing=base.filing,
        entity_name=base.entity_name,
        manifest=base.manifest,
        source_note=base.source_note,
        series=base.series,
        singles=singles,
    )


def test_input_cells_hold_the_filed_millions(tmp_path: Path) -> None:
    build = make_build()
    out = render_page(build, tmp_path / "page.xlsx")
    sheet = load_workbook(out)["Market"]

    assert sheet["A1"].value == "Synthetic plc - revenue and profit, FY2022-FY2024"
    assert [sheet.cell(row=5, column=column).value for column in range(1, 6)] == [
        "Metric",
        "FY2022",
        "FY2023",
        "FY2024",
        "Locator",
    ]
    assert [sheet.cell(row=6, column=column).value for column in range(2, 5)] == [1000, 1100, 1200]
    assert [sheet.cell(row=7, column=column).value for column in range(2, 5)] == [100, 150, 200]
    assert [sheet.cell(row=8, column=column).value for column in range(2, 5)] == [50, 80, 120]
    assert sheet["B6"].number_format == "#,##0"


def test_every_input_carries_its_citation(tmp_path: Path) -> None:
    build = make_build()
    out = render_page(build, tmp_path / "page.xlsx")
    sheet = load_workbook(out)["Market"]

    for offset, item in enumerate(build.series):
        for column, fact in enumerate(item.facts, start=2):
            cell = sheet.cell(row=6 + offset, column=column)
            assert cell.comment is not None
            assert f"fact_id: {fact.fact_id}" in cell.comment.text
            assert "locator: ixbrl:us-gaap:" in cell.comment.text
            assert SHA in cell.comment.text
            assert cell.hyperlink is not None
            assert cell.hyperlink.target == "https://www.sec.gov/synthetic.htm"


def test_formulas_are_live_not_pasted(tmp_path: Path) -> None:
    build = make_build()
    out = render_page(build, tmp_path / "page.xlsx")
    sheet = load_workbook(out)["Market"]

    assert sheet["C10"].value == "=C6/B6-1"
    assert sheet["D10"].value == "=D6/C6-1"
    assert sheet["B11"].value == "=B7/B6"
    assert sheet["D12"].value == "=D8/D6"
    assert sheet["B13"].value == "=_xlfn.RRI(2,B6,D6)"
    assert sheet["B13"].number_format == "0.0%"
    cached = load_workbook(out, data_only=True)["Market"]
    assert cached["C10"].value is None


def test_the_sources_sheet_lists_every_fact(tmp_path: Path) -> None:
    build = make_build()
    out = render_page(build, tmp_path / "page.xlsx")
    sources = load_workbook(out)["_Source_Ledger"]

    rows = list(sources.iter_rows(min_row=2, values_only=True))
    assert len(rows) == len(build.facts)
    assert {str(row[0]) for row in rows} == {str(fact.fact_id) for fact in build.facts}
    assert {row[13] for row in rows} == {SHA}
    assert {row[6] for row in rows} == {1_000_000}
    assert {row[8] for row in rows} == {"USD"}


def test_the_sources_sheet_is_hidden(tmp_path: Path) -> None:
    build = make_build()
    out = render_page(build, tmp_path / "page.xlsx")

    assert load_workbook(out)["_Source_Ledger"].sheet_state == "hidden"


def test_the_sources_sheet_sets_an_explicit_width_on_every_populated_column(
    tmp_path: Path,
) -> None:
    build = make_build()
    out = render_page(build, tmp_path / "page.xlsx")
    sources = load_workbook(out)["_Source_Ledger"]
    letters = [get_column_letter(index) for index in range(1, sources.max_column + 1)]

    assert sources.max_column == 17
    assert all(sources.column_dimensions[letter].width is not None for letter in letters)
    assert {letter: sources.column_dimensions[letter].width for letter in "GHIJKLNOPQ"} == (
        dict.fromkeys("GHIJKLNOPQ", DEFAULT_COLUMN_WIDTH)
    )


def test_the_verifier_catches_a_visible_sources_sheet(tmp_path: Path) -> None:
    build = make_build()
    out = render_page(build, tmp_path / "page.xlsx")
    book = load_workbook(out)
    book["_Source_Ledger"].sheet_state = "visible"
    book.save(out)

    problems = verify_page(out, build)

    assert any("_Source_Ledger" in problem and "hidden" in problem for problem in problems)


def test_the_sections_sheet_has_one_cited_row_per_statement(tmp_path: Path) -> None:
    build = make_build()
    pack = make_pack()
    out = render_page(build, tmp_path / "page.xlsx", pack=pack)
    book = load_workbook(out)
    sheet = book["Sections"]

    assert book.sheetnames == ["Market", "Sections", "_Source_Ledger"]
    assert [sheet["A1"].value, sheet["B1"].value] == ["Section", "Statement"]
    rows = list(sheet.iter_rows(min_row=2, max_col=2))
    assert [row[0].value for row in rows] == ["Revenue trend", "Profitability"]
    assert [row[1].value for row in rows] == [statement.text for statement in pack.statements]
    for row, statement in zip(rows, pack.statements, strict=True):
        assert row[1].comment is not None
        raw = row[1].comment.text.partition("fact_ids: ")[2]
        assert parse_fact_ids(raw) == statement_fact_ids(statement, build.facts)


def test_a_statement_without_citations_is_not_rendered(tmp_path: Path) -> None:
    statement = DraftStatement(
        section_id="growth",
        text="Revenue grew over the period.",
        facts=(),
    )
    pack = MarketPack(
        sections=(PackSection(section_id="growth", title="Growth", statements=(statement,)),)
    )
    out = tmp_path / "page.xlsx"

    with pytest.raises(PageError, match="no citations"):
        render_page(make_build(), out, pack=pack)
    assert not out.exists()


def test_a_statement_with_an_unresolved_fact_is_not_rendered(tmp_path: Path) -> None:
    statement = DraftStatement(
        section_id="growth",
        text="Revenue grew over the period.",
        facts=(FactRef(metric_id="revenue", period_end=date(2030, 12, 31)),),
    )
    pack = MarketPack(
        sections=(PackSection(section_id="growth", title="Growth", statements=(statement,)),)
    )
    out = tmp_path / "page.xlsx"

    with pytest.raises(PageError, match="no such fact"):
        render_page(make_build(), out, pack=pack)
    assert not out.exists()


def test_the_verifier_accepts_the_written_sections(tmp_path: Path) -> None:
    build = make_build()
    pack = make_pack()

    assert (
        verify_page(render_page(build, tmp_path / "page.xlsx", pack=pack), build, pack=pack) == ()
    )


def test_the_verifier_catches_a_tampered_statement_citation(tmp_path: Path) -> None:
    build = make_build()
    pack = make_pack()
    out = render_page(build, tmp_path / "page.xlsx", pack=pack)
    book = load_workbook(out)
    book["Sections"]["B2"].comment = Comment(
        f"fact_ids: {build.series[1].facts[0].fact_id}",
        "Integrals",
    )
    book.save(out)

    problems = verify_page(out, build, pack=pack)

    assert any(problem.startswith("Sections!B2:") for problem in problems)


def test_a_fractional_million_is_refused(tmp_path: Path) -> None:
    build = make_build()
    broken = build.series[0].facts[0].model_copy(update={"value": Decimal("1234567890")})
    series_with_fraction = build.series[0].model_copy(
        update={"facts": (broken, *build.series[0].facts[1:])}
    )
    fractional = build.model_copy(update={"series": (series_with_fraction, *build.series[1:])})

    with pytest.raises(PageError, match="whole USD million"):
        render_page(fractional, tmp_path / "page.xlsx")


def test_a_manifest_without_a_url_renders_no_links(tmp_path: Path) -> None:
    build = make_build(source_url=None)
    out = render_page(build, tmp_path / "page.xlsx")
    sheet = load_workbook(out)["Market"]

    assert sheet["B6"].hyperlink is None
    assert sheet["B6"].comment is not None


def test_the_page_needs_three_periods() -> None:
    build = make_build()
    short = build.series[0]

    with pytest.raises(ValueError, match=f"exactly {YEARS}"):
        MetricSeries(
            metric_id=short.metric_id,
            label=short.label,
            concept=short.concept,
            facts=short.facts[:2],
        )


def test_the_verifier_accepts_the_written_page(tmp_path: Path) -> None:
    build = make_build()

    assert verify_page(render_page(build, tmp_path / "page.xlsx"), build) == ()


def test_the_verifier_catches_a_missing_citation(tmp_path: Path) -> None:
    build = make_build()
    out = render_page(build, tmp_path / "page.xlsx")
    book = load_workbook(out)
    book["Market"]["B6"].comment = None
    book.save(out)

    problems = verify_page(out, build)

    assert any("B6" in problem and "fact id" in problem for problem in problems)


def test_the_verifier_catches_a_changed_input(tmp_path: Path) -> None:
    build = make_build()
    out = render_page(build, tmp_path / "page.xlsx")
    book = load_workbook(out)
    book["Market"]["C7"] = 999
    book.save(out)

    problems = verify_page(out, build)

    assert any(problem.startswith("C7:") for problem in problems)


def test_the_verifier_catches_a_pasted_formula_result(tmp_path: Path) -> None:
    build = make_build()
    out = render_page(build, tmp_path / "page.xlsx")
    book = load_workbook(out)
    book["Market"]["C10"] = 0.1
    book.save(out)

    problems = verify_page(out, build)

    assert any(problem.startswith("C10:") for problem in problems)


def test_a_single_lands_in_its_year_with_its_citation(tmp_path: Path) -> None:
    build = make_build_with_singles(single())
    out = render_page(build, tmp_path / "page.xlsx")
    sheet = load_workbook(out)["Market"]

    assert sheet["A1"].value == (
        "Synthetic plc - revenue, profit and capital expenditure, FY2022-FY2024"
    )
    assert sheet["A9"].value == "Capital expenditure"
    assert sheet["B9"].value is None
    assert sheet["C9"].value is None
    assert sheet["D9"].value == 75
    assert sheet["D9"].comment is not None
    assert f"fact_id: {build.singles[0].fact.fact_id}" in sheet["D9"].comment.text
    assert "locator: ixbrl:" in sheet["D9"].comment.text
    assert sheet["D9"].hyperlink is not None


def test_the_sources_sheet_names_the_single_and_its_concept(tmp_path: Path) -> None:
    build = make_build_with_singles(single())
    out = render_page(build, tmp_path / "page.xlsx")
    sources = load_workbook(out)["_Source_Ledger"]

    rows = list(sources.iter_rows(min_row=2, values_only=True))
    assert len(rows) == 10
    assert [row for row in rows if row[1] == "capex" and row[2] == CAPEX_CONCEPT]


def test_the_verifier_accepts_a_page_with_a_single(tmp_path: Path) -> None:
    build = make_build_with_singles(single())

    assert verify_page(render_page(build, tmp_path / "page.xlsx"), build) == ()


def test_the_verifier_catches_a_tampered_single_value(tmp_path: Path) -> None:
    build = make_build_with_singles(single())
    out = render_page(build, tmp_path / "page.xlsx")
    book = load_workbook(out)
    book["Market"]["D9"] = 76
    book.save(out)

    problems = verify_page(out, build)

    assert any(problem.startswith("D9:") for problem in problems)


def test_the_verifier_catches_a_single_in_the_wrong_year(tmp_path: Path) -> None:
    build = make_build_with_singles(single())
    out = render_page(build, tmp_path / "page.xlsx")
    book = load_workbook(out)
    book["Market"]["C9"] = 75
    book.save(out)

    problems = verify_page(out, build)

    assert any("C9" in problem and "one year" in problem for problem in problems)


def test_a_single_that_would_reach_the_derived_rows_is_refused(tmp_path: Path) -> None:
    build = make_build_with_singles(
        single(),
        single(metric_id="dividends", label="Dividends paid", value=10),
    )
    out = tmp_path / "page.xlsx"

    with pytest.raises(PageError, match="no free row"):
        render_page(build, out)
    assert not out.exists()
