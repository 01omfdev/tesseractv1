"""P4-19 — the one-page pack assembled from stored facts, never from the filing.

The page's ten rows are three three-year series plus capex FY2026. Headcount is
in the same engagement but is page-evidenced from the PDF rendition — another
document, and ``SelectedFact`` accepts XBRL only — so it stays off this page.
"""

from __future__ import annotations

import os
import runpy
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path
from uuid import UUID
from zipfile import ZipFile

import pytest
from openpyxl import load_workbook

from cddw.market_pack import one_page
from cddw.market_pack.one_page import PageBuild, PageError, page_build_from_ledger
from cddw.market_pack.pack import build_pack
from cddw.report_composer.sheet_page import render_page
from cddw.source_ledger.enums import FactStatus
from cddw.source_ledger.models import Fact
from cddw.source_ledger.pgstore import PgFactStore, PgStoreError

ROOT = Path(__file__).resolve().parents[2]
COMMITTED = ROOT / "eval" / "reports" / "intuit-one-page.xlsx"
URL_FILE = Path(os.environ.get("USERPROFILE", str(Path.home()))) / ".cddw" / "pg.url"
sys.path.insert(0, str(ROOT / "scripts"))
_ONE_PAGE = runpy.run_path(str(ROOT / "scripts" / "intuit_one_page.py"))


@pytest.fixture(scope="session")
def source() -> object:
    return runpy.run_path(str(ROOT / "scripts" / "intuit_source.py"))["load_intuit"]()


@pytest.fixture(scope="session")
def page_facts(source: object) -> tuple[Fact, ...]:
    facts = source.build.facts
    assert len(facts) == 10
    return facts


@pytest.fixture(scope="session")
def live_rows(source: object) -> tuple[Fact, ...]:
    if not URL_FILE.is_file():
        pytest.skip(f"no {URL_FILE.name}; a skip is not evidence")
    try:
        return PgFactStore().for_engagement(source.engagement_id)
    except PgStoreError as exc:
        pytest.skip(f"the live ledger is unavailable: {exc}")


def _build(facts: tuple[Fact, ...], source: object) -> PageBuild:
    return page_build_from_ledger(
        facts,
        engagement_id=source.engagement_id,
        doc_id=source.manifest.doc_id,
        manifest=source.manifest,
        source_note=source.source_note,
        entity_name=source.entity_name,
        filing=source.filing,
    )


def _revenue_index(facts: tuple[Fact, ...], year: int) -> int:
    return next(
        index
        for index, fact in enumerate(facts)
        if fact.metric_id == "revenue" and fact.period_end == date(year, 7, 31)
    )


def _with(facts: tuple[Fact, ...], index: int, **changes: object) -> tuple[Fact, ...]:
    updated = list(facts)
    updated[index] = updated[index].model_copy(update=changes)
    return tuple(updated)


def test_the_assembly_never_parses_the_filing(
    source: object, page_facts: tuple[Fact, ...], monkeypatch: pytest.MonkeyPatch
) -> None:
    def explode(*args: object, **kwargs: object) -> None:
        raise AssertionError("the filing was parsed to build the page")

    monkeypatch.setattr(one_page, "parse_ixbrl", explode)

    build = _build(page_facts, source)

    assert len(build.facts) == 10


def test_the_ten_rows_group_into_three_series_and_capex(
    source: object, page_facts: tuple[Fact, ...]
) -> None:
    build = _build(page_facts, source)

    assert [item.metric_id for item in build.series] == ["revenue", "ebit", "net_income"]
    assert [len(item.facts) for item in build.series] == [3, 3, 3]
    assert [item.fact.metric_id for item in build.singles] == ["capex"]
    assert [fact.period_end for fact in build.series[0].facts] == [
        date(2024, 7, 31),
        date(2025, 7, 31),
        date(2026, 7, 31),
    ]


def test_the_live_ledger_assembles_the_pages_ten_facts(
    source: object, live_rows: tuple[Fact, ...]
) -> None:
    page_rows = tuple(fact for fact in live_rows if fact.source_doc_id == source.manifest.doc_id)

    build = _build(page_rows, source)

    assert len(live_rows) == 23
    assert len(page_rows) == 10
    assert len(build.facts) == 10
    assert {fact.fact_id for fact in build.facts} == {fact.fact_id for fact in page_rows}
    assert all(fact.status is FactStatus.APPROVED for fact in build.facts)


def test_every_input_cell_comment_resolves_to_a_stored_approved_row(
    source: object, live_rows: tuple[Fact, ...], tmp_path: Path
) -> None:
    page_rows = tuple(fact for fact in live_rows if fact.source_doc_id == source.manifest.doc_id)
    build = _build(page_rows, source)
    page = render_page(build, tmp_path / "page.xlsx", pack=build_pack(build))

    stored = {fact.fact_id: fact for fact in live_rows}
    checked = 0
    for row in load_workbook(page)["Market"].iter_rows():
        for cell in row:
            if cell.comment is None:
                continue
            for line in cell.comment.text.splitlines():
                if line.startswith("fact_id: "):
                    fact_id = UUID(line.split(":", 1)[1].strip())
                    assert fact_id in stored, f"{cell.coordinate}: not in the ledger"
                    assert stored[fact_id].status is FactStatus.APPROVED
                    checked += 1
    assert checked == 10


def test_a_missing_revenue_row_is_refused_by_name(
    source: object, page_facts: tuple[Fact, ...], tmp_path: Path
) -> None:
    dropped = tuple(
        fact
        for fact in page_facts
        if not (fact.metric_id == "revenue" and fact.period_end == date(2024, 7, 31))
    )
    out = tmp_path / "page.xlsx"

    with pytest.raises(PageError, match="revenue: the ledger holds 2 facts"):
        build = _build(dropped, source)
        render_page(build, out, pack=build_pack(build))

    assert not out.exists()


def test_a_duplicated_period_is_refused_by_name(
    source: object, page_facts: tuple[Fact, ...]
) -> None:
    facts = _with(page_facts, _revenue_index(page_facts, 2025), period_end=date(2024, 7, 31))

    with pytest.raises(PageError, match="revenue: the ledger repeats a period"):
        _build(facts, source)


def test_unequal_series_periods_are_refused_by_name(
    source: object, page_facts: tuple[Fact, ...]
) -> None:
    facts = _with(
        page_facts,
        _revenue_index(page_facts, 2024),
        period_start=date(2022, 8, 1),
        period_end=date(2023, 7, 31),
    )

    with pytest.raises(PageError, match="ebit: the ledger covers different periods"):
        _build(facts, source)


def test_an_unapproved_row_is_refused_by_name(source: object, page_facts: tuple[Fact, ...]) -> None:
    facts = _with(page_facts, 0, status=FactStatus.VERIFIED)

    with pytest.raises(PageError, match="not approved"):
        _build(facts, source)


def test_a_non_exportable_row_is_refused_by_name(
    source: object, page_facts: tuple[Fact, ...]
) -> None:
    broken = Fact.model_construct(
        **{**page_facts[0].model_dump(), "verified_locator_resolves": False}
    )

    with pytest.raises(PageError, match="not exportable"):
        _build((broken, *page_facts[1:]), source)


def test_a_row_from_another_engagement_is_refused_by_name(
    source: object, page_facts: tuple[Fact, ...]
) -> None:
    facts = _with(page_facts, 0, engagement_id=UUID(int=987654321))

    with pytest.raises(PageError, match="belongs to engagement"):
        _build(facts, source)


def test_a_row_from_another_document_is_refused_by_name(
    source: object, page_facts: tuple[Fact, ...]
) -> None:
    facts = _with(page_facts, 0, source_doc_id=UUID(int=987654321))

    with pytest.raises(PageError, match="belongs to document"):
        _build(facts, source)


def test_a_single_outside_the_series_is_refused_by_name(
    source: object, page_facts: tuple[Fact, ...]
) -> None:
    facts = _with(page_facts, 9, period_end=date(2023, 7, 31))

    with pytest.raises(PageError, match="capex: 2023-07-31 is outside"):
        _build(facts, source)


def test_a_metric_the_page_does_not_carry_is_refused_by_name(
    source: object, page_facts: tuple[Fact, ...]
) -> None:
    headcount = page_facts[9].model_copy(update={"metric_id": "headcount"})

    with pytest.raises(PageError, match="headcount: the page has no series or single"):
        _build((*page_facts, headcount), source)


def test_a_changed_stored_value_changes_the_rendered_cell(
    source: object, page_facts: tuple[Fact, ...], tmp_path: Path
) -> None:
    index = _revenue_index(page_facts, 2024)
    facts = _with(page_facts, index, value=page_facts[index].value + Decimal(1_000_000))
    build = _build(facts, source)

    page = render_page(build, tmp_path / "page.xlsx", pack=build_pack(build))

    cell = load_workbook(page)["Market"]["B6"].value
    assert cell == facts[index].value / Decimal(1_000_000)
    if COMMITTED.is_file():
        assert cell != load_workbook(COMMITTED)["Market"]["B6"].value


def _zip(path: Path, members: dict[str, bytes]) -> Path:
    with ZipFile(path, "w") as archive:
        for name, data in members.items():
            archive.writestr(name, data)
    return path


def test_the_comparison_strips_core_timestamps_and_names_a_changed_member(
    tmp_path: Path,
) -> None:
    compare = _ONE_PAGE["_package_state"]
    core_a = (
        b'<cp:coreProperties><dcterms:created xsi:type="dcterms:W3CDTF">'
        b"2026-11-21T09:00:00Z</dcterms:created></cp:coreProperties>"
    )
    core_b = (
        b'<cp:coreProperties><dcterms:created xsi:type="dcterms:W3CDTF">'
        b"2026-11-23T15:00:00Z</dcterms:created></cp:coreProperties>"
    )
    fresh = _zip(tmp_path / "fresh.xlsx", {"docProps/core.xml": core_a, "xl/sheet.xml": b"same"})
    committed = _zip(
        tmp_path / "committed.xlsx", {"docProps/core.xml": core_b, "xl/sheet.xml": b"same"}
    )
    changed = _zip(
        tmp_path / "changed.xlsx", {"docProps/core.xml": core_a, "xl/sheet.xml": b"other"}
    )

    assert compare(fresh, committed, volatile=frozenset({"docProps/core.xml"})) == (
        "identical",
        2,
        (),
    )
    assert compare(changed, committed, volatile=frozenset({"docProps/core.xml"})) == (
        "differs",
        2,
        ("xl/sheet.xml",),
    )
    assert compare(fresh, tmp_path / "absent.xlsx") == ("absent", 0, ())
