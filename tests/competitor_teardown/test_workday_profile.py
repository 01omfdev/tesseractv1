"""P4-17 — the Workday profile assembled from the ledger, never from the filing.

The page is three three-year series ending 31 January, nine facts in all and no
single. The live tests read the engagement's approved rows from PostgreSQL —
nine on the iXBRL filing and nine on the PDF rendition — and build the profile
from the PDF page facts; the
negatives prove the builder refuses a dropped year, a foreign engagement and a
foreign document by name. The profile is a view: it does no arithmetic.
"""

from __future__ import annotations

import os
import runpy
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path
from uuid import UUID

import pytest
from openpyxl import load_workbook

from cddw.competitor_teardown.profile import (
    CompetitorProfile,
    ProfileError,
    build_profile,
)
from cddw.market_pack.one_page import PageBuild, PageError, page_build_from_ledger
from cddw.market_pack.pack import build_pack
from cddw.report_composer.sheet_page import FIRST_DATA_ROW, render_page
from cddw.source_ledger.enums import FactStatus
from cddw.source_ledger.models import Fact
from cddw.source_ledger.pgstore import PgFactStore, PgStoreError

ROOT = Path(__file__).resolve().parents[2]
URL_FILE = Path(os.environ.get("USERPROFILE", str(Path.home()))) / ".cddw" / "pg.url"
sys.path.insert(0, str(ROOT / "scripts"))


@pytest.fixture(scope="session")
def source() -> object:
    return runpy.run_path(str(ROOT / "scripts" / "intuit_source.py"))["load_edgar"]("WORKDAY")


@pytest.fixture(scope="session")
def page_facts(source: object) -> tuple[Fact, ...]:
    facts = source.build.facts
    assert len(facts) == 9
    assert not source.build.singles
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
        singles=(),
    )


def _with(facts: tuple[Fact, ...], index: int, **changes: object) -> tuple[Fact, ...]:
    updated = list(facts)
    updated[index] = updated[index].model_copy(update=changes)
    return tuple(updated)


def _revenue_index(facts: tuple[Fact, ...], end: date) -> int:
    return next(
        index
        for index, fact in enumerate(facts)
        if fact.metric_id == "revenue" and fact.period_end == end
    )


def test_the_live_ledger_assembles_the_profiles_nine_facts(
    source: object, live_rows: tuple[Fact, ...]
) -> None:
    page_rows = tuple(fact for fact in live_rows if fact.source_doc_id == source.manifest.doc_id)

    build = _build(page_rows, source)
    profile = build_profile(build)

    assert len(live_rows) == 18  # nine iXBRL rows plus nine page rows
    assert len(page_rows) == 9
    assert len(build.facts) == 9
    assert not build.singles
    assert {fact.fact_id for fact in profile.facts} == {fact.fact_id for fact in page_rows}
    assert all(fact.status is FactStatus.APPROVED for fact in profile.facts)
    assert profile.fiscal_years == (2024, 2025, 2026)
    assert profile.periods == (date(2024, 1, 31), date(2025, 1, 31), date(2026, 1, 31))
    assert profile.source_doc_id == source.manifest.doc_id
    assert profile.source_sha256 == source.manifest.sha256


def test_every_input_cell_comment_resolves_to_a_stored_approved_row(
    source: object, live_rows: tuple[Fact, ...], tmp_path: Path
) -> None:
    page_rows = tuple(fact for fact in live_rows if fact.source_doc_id == source.manifest.doc_id)
    build = _build(page_rows, source)
    page = render_page(build, tmp_path / "workday.xlsx", pack=build_pack(build))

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
    assert checked == 9


def test_a_dropped_fy2025_row_is_refused_by_name(
    source: object, page_facts: tuple[Fact, ...], tmp_path: Path
) -> None:
    dropped = tuple(
        fact
        for fact in page_facts
        if not (fact.metric_id == "revenue" and fact.period_end == date(2025, 1, 31))
    )
    out = tmp_path / "workday.xlsx"

    with pytest.raises(PageError, match="revenue: the ledger holds 2 facts"):
        _build(dropped, source)

    assert not out.exists()


def test_a_row_from_another_engagement_is_refused_by_name(
    source: object, page_facts: tuple[Fact, ...]
) -> None:
    foreign = _with(page_facts, 0, engagement_id=UUID(int=7))

    with pytest.raises(PageError, match="belongs to engagement"):
        _build(foreign, source)


def test_a_row_from_another_document_is_refused_by_name(
    source: object, page_facts: tuple[Fact, ...]
) -> None:
    foreign = _with(page_facts, 0, source_doc_id=UUID(int=7))

    with pytest.raises(PageError, match="belongs to document"):
        _build(foreign, source)


def test_a_changed_stored_value_changes_the_rendered_cell(
    source: object, live_rows: tuple[Fact, ...], tmp_path: Path
) -> None:
    page_rows = tuple(fact for fact in live_rows if fact.source_doc_id == source.manifest.doc_id)
    index = _revenue_index(page_rows, date(2025, 1, 31))
    changed = page_rows[index]
    bumped = _with(page_rows, index, value=changed.value + Decimal(1_000_000))

    page = render_page(
        _build(bumped, source), tmp_path / "changed.xlsx", pack=build_pack(_build(bumped, source))
    )

    cell = load_workbook(page)["Market"].cell(row=FIRST_DATA_ROW, column=3)
    assert Decimal(str(cell.value)) == changed.value / Decimal(1_000_000) + 1


def test_a_page_without_one_of_the_three_series_is_refused_by_name(
    source: object, page_facts: tuple[Fact, ...]
) -> None:
    build = _build(page_facts, source)

    with pytest.raises(ProfileError, match="net_income: the page has no series"):
        build_profile(build.model_copy(update={"series": build.series[:2]}))


def test_series_covering_different_years_are_refused_by_name(
    source: object, page_facts: tuple[Fact, ...]
) -> None:
    build = _build(page_facts, source)
    ebit = build.series[1]
    moved = _with(
        ebit.facts,
        0,
        period_start=date(2022, 2, 1),
        period_end=date(2023, 1, 31),
    )
    series = (build.series[0], ebit.model_copy(update={"facts": moved}), build.series[2])

    with pytest.raises(ProfileError, match="ebit: the series covers different years"):
        build_profile(build.model_copy(update={"series": series}))


def test_the_profile_is_a_view_of_the_page(source: object, page_facts: tuple[Fact, ...]) -> None:
    profile = build_profile(_build(page_facts, source))

    assert isinstance(profile, CompetitorProfile)
    assert [row.metric_id for row in profile.rows] == ["revenue", "ebit", "net_income"]
    assert [len(row.facts) for row in profile.rows] == [3, 3, 3]
    assert {fact.fact_id for fact in profile.facts} == {fact.fact_id for fact in page_facts}
