"""P4-12 — reader-facing source footnotes beside every statement."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from uuid import UUID

import pytest
from openpyxl import load_workbook

from cddw.market_pack.one_page import MetricSeries, PageBuild, PageError, SelectedFact
from cddw.market_pack.pack import build_pack, statement_fact_ids
from cddw.report_composer.footnotes import FootnoteError, footnote, footnote_text, footnotes
from cddw.report_composer.sheet_page import render_page, verify_page
from cddw.source_ledger.documents import DocumentManifest, LicenceClass, doc_id_for
from cddw.source_ledger.enums import Basis, ExtractionMethod, FactStatus, Unit
from cddw.source_ledger.identity import with_derived_id
from cddw.source_ledger.models import BBox, Fact

SHA = "a" * 64
OTHER_SHA = "b" * 64
CREATED_AT = datetime(2026, 11, 21, 9, 0, tzinfo=UTC)
PERIOD_YEARS = (2022, 2023, 2024)
DOCUMENT = "filing.htm"
CONCEPTS = {
    "revenue": "RevenueFromContractWithCustomerExcludingAssessedTax",
    "ebit": "OperatingIncomeLoss",
    "net_income": "NetIncomeLoss",
}
VALUES = {
    "revenue": (1_000, 1_100, 1_200),
    "ebit": (100, 150, 200),
    "net_income": (50, 80, 120),
}


def manifest() -> DocumentManifest:
    return DocumentManifest(
        doc_id=doc_id_for(SHA),
        sha256=SHA,
        filename=DOCUMENT,
        media_type="text/html",
        byte_size=4_096,
        source_url="https://www.sec.gov/synthetic.htm",
        retrieved_at=CREATED_AT,
        licence_class=LicenceClass.PUBLIC,
        created_at=CREATED_AT,
        created_by="test",
    )


def xbrl_fact(
    metric_id: str = "revenue",
    *,
    year: int = 2024,
    value: int = 1_200,
) -> Fact:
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
    return with_derived_id(draft)


def page_fact(*, page: int = 12) -> Fact:
    quote = "Revenue 1,000"
    return Fact(
        fact_id=UUID(int=41),
        client_id=UUID(int=1),
        engagement_id=UUID(int=2),
        entity_id=UUID(int=3),
        metric_id="revenue",
        registry_version=1,
        period_start=date(2024, 1, 1),
        period_end=date(2024, 12, 31),
        value=Decimal(1_000) * Decimal(1_000_000),
        unit=Unit.CURRENCY,
        scale=1_000_000,
        currency="USD",
        basis=Basis.REPORTED,
        source_doc_id=doc_id_for(SHA),
        source_page=page,
        quote=quote,
        quote_char_start=0,
        quote_char_end=len(quote),
        bbox=BBox(x0=10, y0=20, x1=200, y1=40),
        extraction_method=ExtractionMethod.TEXT,
        extractor_version="test",
        verified_quote_on_page=True,
        verified_bbox_contains=True,
        status=FactStatus.APPROVED,
        created_at=CREATED_AT,
        created_by="test",
    )


def series(metric_id: str) -> MetricSeries:
    return MetricSeries(
        metric_id=metric_id,
        label=metric_id.replace("_", " ").title(),
        concept=CONCEPTS[metric_id],
        facts=tuple(
            xbrl_fact(metric_id, year=year, value=value)
            for year, value in zip(PERIOD_YEARS, VALUES[metric_id], strict=True)
        ),
    )


def make_build(*, singles: tuple[SelectedFact, ...] = ()) -> PageBuild:
    return PageBuild(
        filing=Path(DOCUMENT),
        entity_name="Synthetic plc",
        manifest=manifest(),
        source_note="Synthetic source",
        series=tuple(series(metric_id) for metric_id in VALUES),
        singles=singles,
    )


def single_from_other_document() -> SelectedFact:
    draft = Fact(
        fact_id=UUID(int=0),
        client_id=UUID(int=1),
        engagement_id=UUID(int=2),
        entity_id=UUID(int=3),
        metric_id="capex",
        registry_version=1,
        period_start=date(2024, 1, 1),
        period_end=date(2024, 12, 31),
        value=Decimal(75) * Decimal(1_000_000),
        unit=Unit.CURRENCY,
        scale=1_000_000,
        currency="USD",
        basis=Basis.REPORTED,
        source_doc_id=doc_id_for(OTHER_SHA),
        source_locator="ixbrl:us-gaap:PaymentsToAcquirePropertyPlantAndEquipment|d-2024|USD|1",
        extraction_method=ExtractionMethod.XBRL,
        extractor_version="test",
        verified_locator_resolves=True,
        status=FactStatus.APPROVED,
        created_at=CREATED_AT,
        created_by="test",
    )
    return SelectedFact(
        label="Capital expenditure",
        concept="PaymentsToAcquirePropertyPlantAndEquipment",
        fact=with_derived_id(draft),
    )


def test_a_page_fact_is_cited_by_its_page() -> None:
    fact = page_fact()

    assert footnote(fact, document_name=DOCUMENT) == (
        f"[Source: filing.htm, p. 12 | {fact.fact_id}]"
    )


def test_an_xbrl_fact_is_cited_by_concept_and_never_by_page() -> None:
    fact = xbrl_fact()

    citation = footnote(fact, document_name=DOCUMENT)

    assert citation == (
        "[Source: filing.htm, XBRL "
        "us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax "
        f"| {fact.fact_id}]"
    )
    assert "p. " not in citation


def test_two_facts_in_one_sentence_render_both_in_citation_order() -> None:
    revenue = xbrl_fact()
    profit = xbrl_fact("ebit", value=200)

    rendered = footnotes((revenue, profit), document_name=DOCUMENT)

    assert rendered == (
        footnote(revenue, document_name=DOCUMENT),
        footnote(profit, document_name=DOCUMENT),
    )
    text = footnote_text((revenue, profit), document_name=DOCUMENT)
    assert str(revenue.fact_id) in text
    assert str(profit.fact_id) in text
    assert text.index(str(revenue.fact_id)) < text.index(str(profit.fact_id))


def test_a_repeated_fact_is_cited_once() -> None:
    revenue = xbrl_fact()
    profit = xbrl_fact("ebit", value=200)

    rendered = footnotes((revenue, profit, revenue), document_name=DOCUMENT)

    assert rendered == (
        footnote(revenue, document_name=DOCUMENT),
        footnote(profit, document_name=DOCUMENT),
    )


def test_the_order_is_first_appearance_and_stable_across_runs() -> None:
    revenue = xbrl_fact()
    profit = xbrl_fact("ebit", value=200)
    expected = (
        footnote(profit, document_name=DOCUMENT),
        footnote(revenue, document_name=DOCUMENT),
    )

    assert footnotes((profit, revenue, profit), document_name=DOCUMENT) == expected
    assert footnotes((profit, revenue, profit), document_name=DOCUMENT) == expected


def test_a_fact_with_neither_page_nor_locator_is_refused() -> None:
    # The Fact contract cannot build this shape today; the refusal is defensive.
    orphan = Fact.model_construct(
        fact_id=UUID(int=99),
        source_page=None,
        source_locator=None,
    )

    with pytest.raises(FootnoteError, match="neither a page nor an XBRL locator"):
        footnote(orphan, document_name=DOCUMENT)


def test_a_locator_that_is_not_xbrl_is_refused_rather_than_shown_as_a_page() -> None:
    fact = xbrl_fact().model_copy(update={"source_locator": "sha256:abc123"})

    with pytest.raises(FootnoteError, match="not an XBRL locator"):
        footnote(fact, document_name=DOCUMENT)


@pytest.mark.parametrize("document_name", ["", "filing\nhtm"])
def test_a_missing_or_multiline_document_name_is_refused(document_name: str) -> None:
    with pytest.raises(FootnoteError, match="one non-blank line"):
        footnote(xbrl_fact(), document_name=document_name)


def test_the_written_sections_sheet_carries_a_footnote_beside_each_statement(
    tmp_path: Path,
) -> None:
    build = make_build()
    pack = build_pack(build)
    out = render_page(build, tmp_path / "page.xlsx", pack=pack)
    sheet = load_workbook(out)["Sections"]

    assert [sheet["A1"].value, sheet["B1"].value, sheet["C1"].value] == [
        "Section",
        "Statement",
        "Footnotes",
    ]
    revenue, ebit, net = build.series
    rows = list(sheet.iter_rows(min_row=2, max_col=3))
    assert [row[1].value for row in rows] == [statement.text for statement in pack.statements]
    assert rows[0][2].value == footnote_text(revenue.facts, document_name=DOCUMENT)
    assert rows[1][2].value == footnote_text((*ebit.facts, *net.facts), document_name=DOCUMENT)
    for row, statement in zip(rows, pack.statements, strict=True):
        text = str(row[2].value)
        for fact_id in statement_fact_ids(statement, build.facts):
            assert str(fact_id) in text
        assert "XBRL us-gaap:" in text
        assert "p. " not in text

    problems = verify_page(out, build, pack=pack)

    assert problems == ()


def test_the_verifier_catches_a_tampered_footnote(tmp_path: Path) -> None:
    build = make_build()
    pack = build_pack(build)
    out = render_page(build, tmp_path / "page.xlsx", pack=pack)
    book = load_workbook(out)
    book["Sections"]["C2"] = "[Source: filing.htm, p. 999 | invented]"
    book.save(out)

    problems = verify_page(out, build, pack=pack)

    assert any(problem.startswith("Sections!C2:") for problem in problems)


def test_a_statement_citing_another_documents_fact_is_not_rendered(tmp_path: Path) -> None:
    build = make_build(singles=(single_from_other_document(),))
    out = tmp_path / "page.xlsx"

    with pytest.raises(PageError, match="another document"):
        render_page(build, out, pack=build_pack(build))
    assert not out.exists()
