"""P4-18 — the export gate refuses a workbook whose evidence has moved."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

import pytest
from openpyxl import load_workbook
from openpyxl.comments import Comment

from cddw.market_pack.one_page import PageBuild, build_page
from cddw.market_pack.pack import DraftStatement, MarketPack, PackSection, build_pack
from cddw.report_composer.export_gate import (
    EvidenceDocument,
    ExportRefused,
    GateCode,
    gate_export,
)
from cddw.report_composer.sheet_page import render_page
from cddw.source_ledger.documents import LicenceClass, ingest_document
from cddw.source_ledger.enums import FactStatus

CLIENT = UUID(int=1)
ENGAGEMENT = UUID(int=2)
ENTITY = UUID(int=3)
CREATED_AT = datetime(2026, 11, 21, 9, 0, tzinfo=UTC)


def annual_filing(
    *,
    revenue: tuple[int, ...] = (1_000, 1_100, 1_200),
    ebit: tuple[int, ...] = (100, 150, 200),
    net: tuple[int, ...] = (50, 80, 120),
    years: tuple[int, ...] = (2022, 2023, 2024),
) -> bytes:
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
<p>Revenue {facts("RevenueFromContractWithCustomerExcludingAssessedTax", revenue)}</p>
<p>Operating income {facts("OperatingIncomeLoss", ebit)}</p>
<p>Net income {facts("NetIncomeLoss", net)}</p>
</body>
</html>
""".encode()


def make_case(tmp_path: Path) -> tuple[PageBuild, Path, tuple[EvidenceDocument, ...], Path]:
    filing = tmp_path / "filing.htm"
    filing.write_bytes(annual_filing())
    manifest = ingest_document(
        filing,
        licence_class=LicenceClass.PUBLIC,
        retrieved_at=CREATED_AT,
        created_by="test",
        source_url="https://www.sec.gov/synthetic.htm",
    )
    build = build_page(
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
    )
    page = render_page(build, tmp_path / "page.xlsx")
    return build, page, (EvidenceDocument(manifest=manifest, path=filing),), filing


def make_section_case(
    tmp_path: Path,
) -> tuple[PageBuild, Path, tuple[EvidenceDocument, ...], MarketPack]:
    build, _, documents, _ = make_case(tmp_path)
    pack = build_pack(build)
    page = render_page(build, tmp_path / "sections.xlsx", pack=pack)
    return build, page, documents, pack


def gate(
    build: PageBuild,
    page: Path,
    documents: tuple[EvidenceDocument, ...],
    pack: MarketPack | None = None,
):
    return gate_export(
        page,
        build=build,
        ledger=build.facts,
        documents=documents,
        pack=pack,
    )


def codes(gate_result) -> set[GateCode]:
    return {defect.code for defect in gate_result.defects}


def test_a_complete_page_is_exportable(tmp_path: Path) -> None:
    build, page, documents, _ = make_case(tmp_path)

    result = gate(build, page, documents)

    assert result.ok
    assert result.defects == ()
    result.require_exportable()


def test_a_page_with_sections_is_exportable(tmp_path: Path) -> None:
    build, page, documents, pack = make_section_case(tmp_path)

    result = gate(build, page, documents, pack)

    assert result.ok
    assert result.defects == ()


def test_a_visible_source_sheet_is_refused(tmp_path: Path) -> None:
    build, page, documents, _ = make_case(tmp_path)
    book = load_workbook(page)
    book["_Source_Ledger"].sheet_state = "visible"
    book.save(page)

    result = gate(build, page, documents)

    assert GateCode.SOURCE_SHEET_VISIBLE in codes(result)


def test_a_tampered_statement_comment_is_refused(tmp_path: Path) -> None:
    build, page, documents, pack = make_section_case(tmp_path)
    other = build.facts[1]
    book = load_workbook(page)
    book["Sections"]["B2"].comment = Comment(f"fact_ids: {other.fact_id}", "Integrals")
    book.save(page)

    result = gate(build, page, documents, pack)

    assert GateCode.COMMENT_FACT_MISMATCH in codes(result)
    assert any(
        defect.where == "Sections!B2" and defect.code is GateCode.COMMENT_FACT_MISMATCH
        for defect in result.defects
    )


def test_a_missing_statement_comment_is_refused(tmp_path: Path) -> None:
    build, page, documents, pack = make_section_case(tmp_path)
    book = load_workbook(page)
    book["Sections"]["B2"].comment = None
    book.save(page)

    result = gate(build, page, documents, pack)

    assert GateCode.COMMENT_MISSING in codes(result)
    assert any(
        defect.where == "Sections!B2" and defect.code is GateCode.COMMENT_MISSING
        for defect in result.defects
    )


def test_a_tampered_footnote_is_refused(tmp_path: Path) -> None:
    build, page, documents, pack = make_section_case(tmp_path)
    book = load_workbook(page)
    book["Sections"]["C2"] = "[Source: filing.htm, p. 999 | invented]"
    book.save(page)

    result = gate(build, page, documents, pack)

    assert GateCode.FOOTNOTE_MISMATCH in codes(result)
    assert any(
        defect.where == "Sections!C2" and defect.code is GateCode.FOOTNOTE_MISMATCH
        for defect in result.defects
    )


def test_a_missing_statement_row_is_refused(tmp_path: Path) -> None:
    build, page, documents, pack = make_section_case(tmp_path)
    book = load_workbook(page)
    book["Sections"].delete_rows(2)
    book.save(page)

    result = gate(build, page, documents, pack)

    assert GateCode.STATEMENT_ROW_MISMATCH in codes(result)


def test_a_statement_without_citations_is_refused_by_the_gate(tmp_path: Path) -> None:
    build, page, documents, pack = make_section_case(tmp_path)
    statement = DraftStatement(
        section_id="growth",
        text="Revenue grew over the period.",
        facts=(),
    )
    broken = MarketPack(
        sections=(
            *pack.sections[:2],
            PackSection(section_id="growth", title="Growth", statements=(statement,)),
        )
    )

    result = gate(build, page, documents, broken)

    assert GateCode.STATEMENT_UNSOURCED in codes(result)


def test_a_missing_fact_is_refused(tmp_path: Path) -> None:
    build, page, documents, _ = make_case(tmp_path)
    first = build.facts[0]

    result = gate_export(
        page,
        build=build,
        ledger=build.facts[1:],
        documents=documents,
    )

    assert GateCode.FACT_MISSING in codes(result)
    assert any(
        defect.fact_id == first.fact_id and defect.code is GateCode.FACT_MISSING
        for defect in result.defects
    )


def test_a_superseded_fact_is_refused(tmp_path: Path) -> None:
    build, page, documents, _ = make_case(tmp_path)
    replaced = build.facts[0].model_copy(update={"status": FactStatus.SUPERSEDED})
    ledger = (replaced, *build.facts[1:])

    result = gate_export(page, build=build, ledger=ledger, documents=documents)

    assert GateCode.FACT_NOT_APPROVED in codes(result)
    assert any(
        defect.fact_id == replaced.fact_id
        and defect.code is GateCode.FACT_NOT_APPROVED
        and "superseded" in defect.detail
        for defect in result.defects
    )


def test_a_changed_document_hash_is_refused(tmp_path: Path) -> None:
    build, page, documents, filing = make_case(tmp_path)
    changed = tmp_path / "changed.htm"
    changed.write_bytes(filing.read_bytes() + b"\n<!-- changed -->\n")

    result = gate(
        build,
        page,
        (EvidenceDocument(manifest=documents[0].manifest, path=changed),),
    )

    assert GateCode.DOCUMENT_HASH_MISMATCH in codes(result)


def test_an_unresolved_locator_is_refused(tmp_path: Path) -> None:
    build, page, documents, _ = make_case(tmp_path)
    replaced = build.facts[0].model_copy(
        update={"source_locator": "ixbrl:us-gaap:Missing|d-2022-01-01-2022-12-31|USD|1"}
    )
    ledger = (replaced, *build.facts[1:])

    result = gate_export(page, build=build, ledger=ledger, documents=documents)

    assert GateCode.LOCATOR_UNRESOLVED in codes(result)
    assert any(
        defect.fact_id == replaced.fact_id and defect.code is GateCode.LOCATOR_UNRESOLVED
        for defect in result.defects
    )


def test_a_tampered_comment_is_refused(tmp_path: Path) -> None:
    build, page, documents, _ = make_case(tmp_path)
    other = build.facts[1]
    book = load_workbook(page)
    book["Market"]["B6"].comment = Comment(
        f"fact_id: {other.fact_id}\nlocator: {other.source_locator}",
        "Integrals",
    )
    book.save(page)

    result = gate(build, page, documents)

    assert GateCode.COMMENT_FACT_MISMATCH in codes(result)
    assert any(
        defect.where == "Market!B6" and defect.code is GateCode.COMMENT_FACT_MISMATCH
        for defect in result.defects
    )


def test_a_missing_comment_is_refused(tmp_path: Path) -> None:
    build, page, documents, _ = make_case(tmp_path)
    book = load_workbook(page)
    book["Market"]["B6"].comment = None
    book.save(page)

    result = gate(build, page, documents)

    assert GateCode.COMMENT_MISSING in codes(result)


def test_a_missing_source_row_is_refused(tmp_path: Path) -> None:
    build, page, documents, _ = make_case(tmp_path)
    missing = build.facts[0]
    book = load_workbook(page)
    book["_Source_Ledger"].delete_rows(2)
    book.save(page)

    result = gate(build, page, documents)

    assert GateCode.MISSING_SOURCE_ROW in codes(result)
    assert any(
        defect.fact_id == missing.fact_id and defect.code is GateCode.MISSING_SOURCE_ROW
        for defect in result.defects
    )


def test_an_unreadable_source_row_is_refused(tmp_path: Path) -> None:
    build, page, documents, _ = make_case(tmp_path)
    book = load_workbook(page)
    book["_Source_Ledger"]["A2"] = "not-a-uuid"
    book.save(page)

    result = gate(build, page, documents)

    assert GateCode.SOURCE_ROW_UNREADABLE in codes(result)


def test_a_tampered_cell_value_is_refused(tmp_path: Path) -> None:
    build, page, documents, _ = make_case(tmp_path)
    book = load_workbook(page)
    book["Market"]["B6"] = 9_999
    book.save(page)

    result = gate(build, page, documents)

    assert GateCode.CELL_VALUE_MISMATCH in codes(result)


def test_a_missing_evidence_file_is_refused(tmp_path: Path) -> None:
    build, page, documents, _ = make_case(tmp_path)

    result = gate(
        build,
        page,
        (EvidenceDocument(manifest=documents[0].manifest, path=tmp_path / "gone.htm"),),
    )

    assert GateCode.DOCUMENT_MISSING in codes(result)


def test_an_unreadable_workbook_is_a_defect_not_an_exception(tmp_path: Path) -> None:
    build, _, documents, _ = make_case(tmp_path)

    result = gate(build, tmp_path / "missing.xlsx", documents)

    assert codes(result) == {GateCode.WORKBOOK_UNREADABLE}


def test_refusal_carries_the_full_list(tmp_path: Path) -> None:
    build, page, documents, _ = make_case(tmp_path)
    result = gate_export(
        page,
        build=build,
        ledger=build.facts[1:],
        documents=documents,
    )

    with pytest.raises(ExportRefused) as raised:
        result.require_exportable()

    assert raised.value.defects == result.defects
    assert raised.value.defects
