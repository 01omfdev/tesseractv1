from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from uuid import UUID
from xml.etree import ElementTree
from zipfile import ZipFile

import pytest
from openpyxl import Workbook, load_workbook
from openpyxl.worksheet.worksheet import Worksheet

from cddw.analysis.registry import MetricRegistry
from cddw.analysis.seed import default_registry
from cddw.market_pack.one_page import MetricSeries, PageBuild
from cddw.report_composer.charts import ChartError, attach_charts
from cddw.report_composer.sheet_page import render_page, verify_page
from cddw.source_ledger.documents import DocumentManifest, LicenceClass, doc_id_for
from cddw.source_ledger.enums import Basis, ExtractionMethod, FactStatus, Unit
from cddw.source_ledger.identity import with_derived_id
from cddw.source_ledger.models import Fact

SHA = "a" * 64
CREATED_AT = datetime(2026, 11, 21, 9, 0, tzinfo=UTC)
PERIOD_YEARS = (2022, 2023, 2024)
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
CHART_NS = "http://schemas.openxmlformats.org/drawingml/2006/chart"
DRAWING_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"


def registry() -> MetricRegistry:
    return default_registry(published_at=CREATED_AT)


def renamed(registry: MetricRegistry, **names: str) -> MetricRegistry:
    metrics = tuple(
        item.model_copy(update={"name": names[item.metric_id]}) if item.metric_id in names else item
        for item in registry.metrics
    )
    return registry.model_copy(update={"metrics": metrics})


def manifest() -> DocumentManifest:
    return DocumentManifest(
        doc_id=doc_id_for(SHA),
        sha256=SHA,
        filename="filing.htm",
        media_type="text/html",
        byte_size=4_096,
        source_url="https://www.sec.gov/synthetic.htm",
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


def make_build() -> PageBuild:
    return PageBuild(
        filing=Path("filing.htm"),
        entity_name="Synthetic plc",
        manifest=manifest(),
        source_note="Synthetic source",
        series=tuple(series(metric_id, values) for metric_id, values in VALUES.items()),
    )


def with_facts(build: PageBuild, metric_id: str, facts: tuple[Fact, ...]) -> PageBuild:
    changed = tuple(
        item.model_copy(update={"facts": facts}) if item.metric_id == metric_id else item
        for item in build.series
    )
    return build.model_copy(update={"series": changed})


def with_fact(build: PageBuild, metric_id: str, index: int, **changes: object) -> PageBuild:
    item = next(item for item in build.series if item.metric_id == metric_id)
    facts = list(item.facts)
    facts[index] = facts[index].model_copy(update=changes)
    return with_facts(build, metric_id, tuple(facts))


def market_sheet() -> Worksheet:
    book = Workbook()
    sheet = book.worksheets[0]
    sheet.title = "Market"
    return sheet


def render(build: PageBuild, path: Path, registry_: MetricRegistry | None = None) -> Path:
    chosen = registry() if registry_ is None else registry_
    return render_page(
        build,
        path,
        after_write=lambda sheet: attach_charts(sheet, build, chosen),
    )


def chart_parts(path: Path) -> dict[str, bytes]:
    with ZipFile(path) as archive:
        return {
            name: archive.read(name)
            for name in archive.namelist()
            if name.startswith("xl/charts/chart") and name.endswith(".xml")
        }


def formulas(xml: bytes) -> tuple[str, ...]:
    root = ElementTree.fromstring(xml)
    return tuple(node.text or "" for node in root.iter(f"{{{CHART_NS}}}f"))


def texts(xml: bytes) -> tuple[str, ...]:
    root = ElementTree.fromstring(xml)
    return tuple(node.text or "" for node in root.iter(f"{{{DRAWING_NS}}}t"))


def series_names(xml: bytes) -> tuple[str, ...]:
    root = ElementTree.fromstring(xml)
    return tuple(
        (node.text or "")
        for parent in root.iter(f"{{{CHART_NS}}}tx")
        for node in parent
        if node.tag == f"{{{CHART_NS}}}v"
    )


def number_formats(xml: bytes) -> tuple[str, ...]:
    root = ElementTree.fromstring(xml)
    return tuple(node.get("formatCode", "") for node in root.iter(f"{{{CHART_NS}}}numFmt"))


def category_kinds(xml: bytes) -> tuple[str, ...]:
    root = ElementTree.fromstring(xml)
    return tuple(
        child.tag.rsplit("}", 1)[-1]
        for parent in root.iter(f"{{{CHART_NS}}}cat")
        for child in parent
    )


def reference(formula: str) -> str:
    return formula.replace("'", "")


def test_the_workbook_carries_two_native_chart_parts(tmp_path: Path) -> None:
    out = render(make_build(), tmp_path / "page.xlsx")

    parts = chart_parts(out)
    assert set(parts) == {"xl/charts/chart1.xml", "xl/charts/chart2.xml"}
    with ZipFile(out) as archive:
        names = archive.namelist()
        assert "xl/drawings/drawing1.xml" in names
        assert "xl/drawings/_rels/drawing1.xml.rels" in names
        content_types = archive.read("[Content_Types].xml").decode()
    assert "application/vnd.openxmlformats-officedocument.drawingml.chart+xml" in content_types


def test_each_series_points_at_the_cells_that_hold_the_figures(tmp_path: Path) -> None:
    out = render(make_build(), tmp_path / "page.xlsx")
    parts = chart_parts(out)

    revenue = {reference(item) for item in formulas(parts["xl/charts/chart1.xml"])}
    assert revenue == {"Market!$B$5:$D$5", "Market!$B$6:$D$6"}

    margins = {reference(item) for item in formulas(parts["xl/charts/chart2.xml"])}
    assert margins == {
        "Market!$B$5:$D$5",
        "Market!$B$11:$D$11",
        "Market!$B$12:$D$12",
    }


def test_no_chart_references_another_sheet(tmp_path: Path) -> None:
    out = render(make_build(), tmp_path / "page.xlsx")

    for xml in chart_parts(out).values():
        for formula in formulas(xml):
            assert reference(formula).startswith("Market!")


def test_each_series_uses_the_multi_level_string_category_ref(tmp_path: Path) -> None:
    out = render(make_build(), tmp_path / "page.xlsx")
    parts = chart_parts(out)

    assert category_kinds(parts["xl/charts/chart1.xml"]) == ("multiLvlStrRef",)
    assert category_kinds(parts["xl/charts/chart2.xml"]) == (
        "multiLvlStrRef",
        "multiLvlStrRef",
    )


def test_a_missing_period_is_refused(tmp_path: Path) -> None:
    build = make_build()
    short = next(item for item in build.series if item.metric_id == "ebit")
    broken = with_facts(build, "ebit", short.facts[:2])
    out = tmp_path / "page.xlsx"

    with pytest.raises(ChartError, match="missing period 2024-12-31"):
        render(broken, out)
    assert not out.exists()


def test_a_mixed_unit_series_is_refused() -> None:
    build = with_fact(make_build(), "revenue", 0, unit=Unit.COUNT)

    with pytest.raises(ChartError, match="revenue: mixed units"):
        attach_charts(market_sheet(), build, registry())


def test_a_mixed_currency_series_is_refused() -> None:
    build = with_fact(make_build(), "revenue", 0, currency="EUR")

    with pytest.raises(ChartError, match="revenue: mixed currencies"):
        attach_charts(market_sheet(), build, registry())


def test_cross_series_currencies_are_refused() -> None:
    build = make_build()
    item = next(item for item in build.series if item.metric_id == "ebit")
    euros = tuple(fact.model_copy(update={"currency": "EUR"}) for fact in item.facts)
    build = with_facts(build, "ebit", euros)

    with pytest.raises(ChartError, match="margins: mixed currencies"):
        attach_charts(market_sheet(), build, registry())


def test_charts_only_attach_to_the_market_sheet() -> None:
    book = Workbook()
    book.active.title = "NotMarket"

    with pytest.raises(ChartError, match="charts belong on 'Market'"):
        attach_charts(book.active, make_build(), registry())


def test_titles_and_number_formats_come_from_the_registry(tmp_path: Path) -> None:
    custom = renamed(
        registry(),
        revenue="Turnover",
        ebit="Operating profit",
        net_income="Net profit",
    )
    out = render(make_build(), tmp_path / "page.xlsx", custom)
    parts = chart_parts(out)
    column = texts(parts["xl/charts/chart1.xml"])
    line = texts(parts["xl/charts/chart2.xml"])

    assert "Turnover, FY2022-FY2024" in column
    assert "Turnover (USD millions)" in column
    assert series_names(parts["xl/charts/chart1.xml"]) == ("Turnover",)
    assert "Revenue" not in "".join(column)

    assert "Operating profit & Net profit / Turnover, FY2022-FY2024" in line
    assert "Operating profit / Turnover; Net profit / Turnover" in line
    assert series_names(parts["xl/charts/chart2.xml"]) == (
        "Operating profit / Turnover",
        "Net profit / Turnover",
    )
    assert number_formats(parts["xl/charts/chart1.xml"]) == ("#,##0",)
    assert number_formats(parts["xl/charts/chart2.xml"]) == ("0.0%",)


def test_the_attach_call_returns_the_readable_chart_names() -> None:
    names = attach_charts(market_sheet(), make_build(), registry())

    assert names == (
        "Revenue, FY2022-FY2024",
        "EBIT & Net income / Revenue, FY2022-FY2024",
    )


def test_two_runs_produce_identical_chart_xml(tmp_path: Path) -> None:
    first = render(make_build(), tmp_path / "first.xlsx")
    second = render(make_build(), tmp_path / "second.xlsx")

    first_parts = chart_parts(first)
    second_parts = chart_parts(second)
    assert first_parts["xl/charts/chart1.xml"] == second_parts["xl/charts/chart1.xml"]
    assert first_parts["xl/charts/chart2.xml"] == second_parts["xl/charts/chart2.xml"]


def test_the_charts_do_not_disturb_the_page(tmp_path: Path) -> None:
    build = make_build()
    out = render(build, tmp_path / "page.xlsx")

    assert verify_page(out, build) == ()
    book = load_workbook(out)
    assert book.sheetnames == ["Market", "_Source_Ledger"]
    assert book["_Source_Ledger"].sheet_state == "hidden"
    assert book["Market"]["B6"].comment is not None
    assert book["Market"]["C10"].value == "=C6/B6-1"
    assert book["Market"]["C10"].number_format == "0.0%"
