"""P2-07 — one page, one basis: the system refuses, it never relabels.

A page, its pack sections and its charts must all sit on a single basis. These
tests construct facts, pages and workbooks directly: no database, no Downloads
folder, no filing on disk.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4
from zipfile import ZipFile

import pytest
from openpyxl import Workbook
from openpyxl.worksheet.worksheet import Worksheet
from pydantic import ValidationError

from cddw.analysis.registry import MetricRegistry
from cddw.analysis.seed import default_registry
from cddw.market_pack.one_page import LEDGER_SINGLES, PageBuild, PageError, page_build_from_ledger
from cddw.market_pack.pack import build_pack
from cddw.market_pack.partial import (
    PartialBuild,
    PartialPackError,
    build_partial_pack,
    partial_build_from_ledger,
)
from cddw.report_composer.charts import (
    ChartError,
    attach_charts,
    attach_charts_with_receipt,
)
from cddw.report_composer.sheet_page import render_page
from cddw.source_ledger.documents import DocumentManifest, LicenceClass, doc_id_for
from cddw.source_ledger.enums import Basis, ExtractionMethod, FactStatus, Unit
from cddw.source_ledger.models import Fact

SHA = "b" * 64
NOW = datetime(2026, 11, 25, 9, 0, tzinfo=UTC)
CLIENT = UUID(int=1)
ENGAGEMENT = UUID(int=2)
ENTITY = UUID(int=3)
YEARS = (2022, 2023, 2024)
FULL_VALUES = {
    "revenue": (1_000, 1_100, 1_200),
    "ebit": (100, 150, 200),
    "net_income": (50, 80, 120),
}
CONCEPTS = {
    "revenue": "RevenueFromContractWithCustomerExcludingAssessedTax",
    "ebit": "OperatingIncomeLoss",
    "net_income": "NetIncomeLoss",
}
PARTIAL_ENDS = (date(2024, 9, 30), date(2025, 9, 30))


def manifest() -> DocumentManifest:
    return DocumentManifest(
        doc_id=doc_id_for(SHA),
        sha256=SHA,
        filename="filing.htm",
        media_type="text/html",
        byte_size=4_096,
        source_url="https://www.sec.gov/synthetic.htm",
        retrieved_at=NOW,
        licence_class=LicenceClass.PUBLIC,
        created_at=NOW,
        created_by="test",
    )


def fact(
    metric_id: str,
    millions: int,
    *,
    end: date | None = None,
    instant: date | None = None,
    basis: Basis = Basis.REPORTED,
    currency: str = "USD",
    unit: Unit = Unit.CURRENCY,
) -> Fact:
    period_start = date(end.year - 1, end.month, end.day) if end is not None else None
    when = end or instant
    return Fact(
        fact_id=uuid4(),
        client_id=CLIENT,
        engagement_id=ENGAGEMENT,
        entity_id=ENTITY,
        metric_id=metric_id,
        registry_version=1,
        period_start=period_start,
        period_end=end,
        instant=instant,
        value=Decimal(millions) * Decimal(1_000_000),
        unit=unit,
        scale=1_000_000,
        currency=currency,
        basis=basis,
        source_doc_id=doc_id_for(SHA),
        source_locator=f"ixbrl:us-gaap:{metric_id}|{when}|{currency}|1",
        extraction_method=ExtractionMethod.XBRL,
        extractor_version="test",
        verified_locator_resolves=True,
        status=FactStatus.APPROVED,
        created_at=NOW,
        created_by="test",
    )


def full_facts(basis: Basis = Basis.REPORTED) -> tuple[Fact, ...]:
    return tuple(
        fact(metric_id, value, end=date(year, 12, 31), basis=basis)
        for metric_id, values in FULL_VALUES.items()
        for year, value in zip(YEARS, values, strict=True)
    )


def page(
    facts: tuple[Fact, ...], *, basis: Basis = Basis.REPORTED, single: Fact | None = None
) -> PageBuild:
    rows = facts if single is None else (*facts, single)
    return page_build_from_ledger(
        rows,
        engagement_id=ENGAGEMENT,
        doc_id=doc_id_for(SHA),
        manifest=manifest(),
        source_note="Synthetic source",
        entity_name="Synthetic plc",
        basis=basis,
        filing=Path("filing.htm"),
        singles=LEDGER_SINGLES if single is not None else (),
    )


def partial_facts(basis: Basis = Basis.REPORTED) -> tuple[Fact, ...]:
    rows: list[Fact] = []
    for metric_id in ("gross_profit", "ebit", "net_income", "capex"):
        for end in PARTIAL_ENDS:
            rows.append(fact(metric_id, 100, end=end, basis=basis, currency="GBP"))
    rows.append(fact("net_debt", 50, instant=PARTIAL_ENDS[-1], basis=basis, currency="GBP"))
    return tuple(rows)


def partial_page(facts: tuple[Fact, ...], *, basis: Basis = Basis.REPORTED) -> PartialBuild:
    return partial_build_from_ledger(
        facts,
        engagement_id=ENGAGEMENT,
        manifest=manifest(),
        source_note="Synthetic Sage",
        entity_name="The Sage Group plc",
        basis=basis,
        filing=Path("filing.htm"),
    )


def registry() -> MetricRegistry:
    return default_registry(published_at=NOW)


def market_sheet() -> Worksheet:
    book = Workbook()
    sheet = book.worksheets[0]
    sheet.title = "Market"
    return sheet


def chart_parts(path: Path) -> dict[str, bytes]:
    with ZipFile(path) as archive:
        return {
            name: archive.read(name)
            for name in archive.namelist()
            if name.startswith("xl/charts/chart") and name.endswith(".xml")
        }


def test_a_reported_ledger_builds_the_page_as_before() -> None:
    build = page(full_facts())

    assert build.basis is Basis.REPORTED
    assert [item.metric_id for item in build.series] == ["revenue", "ebit", "net_income"]
    assert {item.basis for item in build.facts} == {Basis.REPORTED}
    assert build_pack(build).sections[0].section_id == "revenue_trend"


def test_an_adjusted_row_on_a_reported_build_is_refused_without_output(
    tmp_path: Path,
) -> None:
    rows = list(full_facts())
    rows[0] = rows[0].model_copy(update={"basis": Basis.ADJUSTED})
    out = tmp_path / "page.xlsx"

    with pytest.raises(PageError, match=r"^unexpected_basis:"):
        build = page(tuple(rows))
        render_page(build, out, pack=build_pack(build))

    assert not out.exists()


def test_a_metric_on_two_bases_is_refused_even_when_the_page_asks_for_one(
    tmp_path: Path,
) -> None:
    rows = (*full_facts(), fact("revenue", 1_200, end=date(2024, 12, 31), basis=Basis.ADJUSTED))
    out = tmp_path / "page.xlsx"

    with pytest.raises(PageError, match=r"^mixed_basis:"):
        build = page(rows)
        render_page(build, out, pack=build_pack(build))

    assert not out.exists()


def test_a_metric_on_two_bases_is_refused_even_when_the_page_asks_for_that_basis() -> None:
    rows = (
        *full_facts(Basis.ADJUSTED),
        fact("revenue", 1_200, end=date(2024, 12, 31), basis=Basis.REPORTED),
    )

    with pytest.raises(PageError, match=r"^mixed_basis:"):
        page(rows, basis=Basis.ADJUSTED)


def test_an_adjusted_build_carries_the_adjusted_basis() -> None:
    build = page(full_facts(Basis.ADJUSTED), basis=Basis.ADJUSTED)

    assert build.basis is Basis.ADJUSTED
    assert {item.basis for item in build.facts} == {Basis.ADJUSTED}
    pack = build_pack(build)
    assert {ref.basis for ref in pack.statements[0].facts} == {Basis.ADJUSTED}


def test_a_section_that_mixes_bases_is_refused_before_the_pack_exists(
    tmp_path: Path,
) -> None:
    good = page(full_facts(), single=fact("capex", 10, end=date(2024, 12, 31)))
    adjusted = (good.singles[0].fact.model_copy(update={"basis": Basis.ADJUSTED}),)
    mixed = good.model_copy(
        update={"singles": (good.singles[0].model_copy(update={"fact": adjusted[0]}),)}
    )
    out = tmp_path / "page.xlsx"

    with pytest.raises(PageError, match=r"^mixed_basis_section:"):
        render_page(mixed, out, pack=build_pack(mixed))

    assert not out.exists()


def test_a_page_built_from_another_basis_than_its_facts_is_refused() -> None:
    reported = page(full_facts())
    relabelled = reported.model_copy(update={"basis": Basis.ADJUSTED})

    with pytest.raises(PageError, match=r"^mixed_basis_section:"):
        build_pack(relabelled)


def test_the_page_model_refuses_a_fact_on_another_basis() -> None:
    build = page(full_facts(), single=fact("capex", 10, end=date(2024, 12, 31)))
    moved = build.series[0].facts[0].model_copy(update={"basis": Basis.ADJUSTED})
    series = (
        build.series[0].model_copy(update={"facts": (moved, *build.series[0].facts[1:])}),
        *build.series[1:],
    )

    with pytest.raises(ValidationError, match="page_basis_mismatch:"):
        PageBuild(
            filing=build.filing,
            entity_name=build.entity_name,
            manifest=build.manifest,
            source_note=build.source_note,
            series=series,
            singles=build.singles,
        )

    moved_single = build.singles[0].model_copy(
        update={"fact": build.singles[0].fact.model_copy(update={"basis": Basis.ADJUSTED})}
    )
    with pytest.raises(ValidationError, match="page_basis_mismatch:"):
        PageBuild(
            filing=build.filing,
            entity_name=build.entity_name,
            manifest=build.manifest,
            source_note=build.source_note,
            series=build.series,
            singles=(moved_single,),
        )


def test_the_partial_path_refuses_a_row_on_another_basis(tmp_path: Path) -> None:
    rows = list(partial_facts())
    rows[0] = rows[0].model_copy(update={"basis": Basis.ADJUSTED})

    with pytest.raises(PartialPackError, match=r"^unexpected_basis:"):
        partial_page(tuple(rows))

    assert not any(tmp_path.iterdir())


def test_the_partial_path_refuses_a_metric_held_on_two_bases() -> None:
    rows = (
        *partial_facts(),
        fact("gross_profit", 100, end=PARTIAL_ENDS[0], basis=Basis.ADJUSTED, currency="GBP"),
    )

    with pytest.raises(PartialPackError, match=r"^mixed_basis:"):
        partial_page(rows)


def test_an_adjusted_partial_build_carries_the_adjusted_basis() -> None:
    build = partial_page(partial_facts(Basis.ADJUSTED), basis=Basis.ADJUSTED)

    assert build.basis is Basis.ADJUSTED
    pack = build_partial_pack(build)
    refs = [ref for statement in pack.statements for ref in statement.facts]
    assert {ref.basis for ref in refs} == {Basis.ADJUSTED}


def test_a_partial_section_that_mixes_bases_is_refused() -> None:
    build = partial_page(partial_facts())
    row = build.rows[0]
    cut = row.facts[0].model_copy(update={"basis": Basis.ADJUSTED})
    mixed_row = row.model_copy(update={"facts": (cut, *row.facts[1:])})
    mixed = build.model_copy(update={"rows": (mixed_row, *build.rows[1:])})

    with pytest.raises(PartialPackError, match=r"^mixed_basis_section:"):
        build_partial_pack(mixed)


def test_a_chart_spanning_two_bases_is_refused_and_adds_no_part() -> None:
    build = page(full_facts())
    broken = tuple(
        item.model_copy(
            update={
                "facts": (
                    item.facts[0].model_copy(update={"basis": Basis.ADJUSTED}),
                    *item.facts[1:],
                )
            }
        )
        if item.metric_id == "ebit"
        else item
        for item in build.series
    )
    mixed = build.model_copy(update={"series": broken})
    sheet = market_sheet()

    with pytest.raises(ChartError, match=r"^mixed_basis_chart:"):
        attach_charts(sheet, mixed, registry())

    assert sheet._charts == []


def test_the_chart_receipt_names_each_series_basis() -> None:
    receipt = attach_charts_with_receipt(market_sheet(), page(full_facts()), registry())

    assert receipt.names == (
        "Revenue, FY2022-FY2024",
        "EBIT & Net income / Revenue, FY2022-FY2024",
    )
    assert [item.series for item in receipt.series] == [
        "Revenue",
        "EBIT / Revenue",
        "Net income / Revenue",
    ]
    assert receipt.bases == (Basis.REPORTED,) * 3


def test_the_chart_receipt_names_an_adjusted_page_as_adjusted() -> None:
    build = page(full_facts(Basis.ADJUSTED), basis=Basis.ADJUSTED)

    receipt = attach_charts_with_receipt(market_sheet(), build, registry())

    assert set(receipt.bases) == {Basis.ADJUSTED}


def test_the_receipt_path_writes_the_same_chart_parts(tmp_path: Path) -> None:
    build = page(full_facts())
    with_names = render_page(
        build,
        tmp_path / "names.xlsx",
        after_write=lambda sheet: attach_charts(sheet, build, registry()),
    )
    with_receipt = render_page(
        build,
        tmp_path / "receipt.xlsx",
        after_write=lambda sheet: attach_charts_with_receipt(sheet, build, registry()),
    )

    first = chart_parts(with_names)
    second = chart_parts(with_receipt)
    assert set(first) == {"xl/charts/chart1.xml", "xl/charts/chart2.xml"}
    assert first == second


def test_a_refused_chart_leaves_no_workbook(tmp_path: Path) -> None:
    build = page(full_facts())
    broken = tuple(
        item.model_copy(
            update={
                "facts": (
                    item.facts[0].model_copy(update={"basis": Basis.ADJUSTED}),
                    *item.facts[1:],
                )
            }
        )
        if item.metric_id == "net_income"
        else item
        for item in build.series
    )
    mixed = build.model_copy(update={"series": broken})
    out = tmp_path / "page.xlsx"

    with pytest.raises(ChartError, match=r"^mixed_basis_chart:"):
        render_page(
            mixed,
            out,
            after_write=lambda sheet: attach_charts(sheet, mixed, registry()),
        )

    assert not out.exists()
