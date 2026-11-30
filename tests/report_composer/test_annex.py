"""T5 - the DOCX annex is read back from the package it writes."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID
from xml.etree import ElementTree
from zipfile import ZipFile

import pytest
from openpyxl import load_workbook

from cddw.analysis.registry import MetricRegistry, publish
from cddw.analysis.seed import default_registry
from cddw.market_pack.one_page import PageBuild, build_page
from cddw.market_pack.pack import MarketPack, build_pack
from cddw.report_composer.annex import (
    ANNEX_TITLE,
    DEFINITIONS_HEADING,
    METHOD_HEADING,
    SOURCE_HEADING,
    AnnexError,
    render_annex,
    verify_annex,
)
from cddw.report_composer.export_gate import EvidenceDocument, ExportRefused
from cddw.report_composer.sheet_page import render_page
from cddw.source_ledger.documents import DocumentManifest, LicenceClass, ingest_document

CLIENT = UUID(int=1)
ENGAGEMENT = UUID(int=2)
ENTITY = UUID(int=3)
CREATED_AT = datetime(2026, 11, 21, 9, 0, tzinfo=UTC)
URL = "https://www.sec.gov/synthetic.htm"
_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def annual_filing() -> bytes:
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
</body>
</html>
""".encode()


def make_case(
    tmp_path: Path, *, source_url: str | None = URL
) -> tuple[PageBuild, MarketPack, DocumentManifest, Path, Path]:
    filing = tmp_path / "filing.htm"
    filing.write_bytes(annual_filing())
    manifest = ingest_document(
        filing,
        licence_class=LicenceClass.PUBLIC,
        retrieved_at=CREATED_AT,
        created_by="test",
        source_url=source_url,
        created_at=CREATED_AT,
    )
    registry = default_registry(published_at=CREATED_AT)
    build = build_page(
        filing=filing,
        entity_name="Synthetic plc",
        manifest=manifest,
        client_id=CLIENT,
        engagement_id=ENGAGEMENT,
        entity_id=ENTITY,
        registry_version=registry.version,
        created_at=CREATED_AT,
        created_by="test",
        source_note="Synthetic source",
    )
    pack = build_pack(build)
    workbook = render_page(build, tmp_path / "page.xlsx", pack=pack)
    return build, pack, manifest, filing, workbook


def render_case(
    tmp_path: Path, *, registry: MetricRegistry | None = None
) -> tuple[Path, PageBuild, DocumentManifest, Path]:
    build, pack, manifest, filing, workbook = make_case(tmp_path)
    chosen = registry or default_registry(published_at=CREATED_AT)
    annex = render_annex(
        build,
        tmp_path / "annex.docx",
        workbook=workbook,
        ledger=build.facts,
        documents=(EvidenceDocument(manifest=manifest, path=filing),),
        registry=chosen,
        pack=pack,
    )
    return annex, build, manifest, filing


def document_texts(annex: Path) -> list[str]:
    with ZipFile(annex) as archive:
        root = ElementTree.fromstring(archive.read("word/document.xml"))
    return [node.text or "" for node in root.iter(f"{{{_W}}}t")]


def rewrite_part(annex: Path, target: Path, *, old: bytes, new: bytes) -> None:
    with ZipFile(annex) as source, ZipFile(target, "w") as destination:
        for item in source.infolist():
            data = source.read(item.filename)
            if item.filename == "word/document.xml":
                data = data.replace(old, new)
            destination.writestr(item, data)


def test_the_annex_has_the_three_parts_and_reads_back_cleanly(tmp_path: Path) -> None:
    annex, build, manifest, filing = render_case(tmp_path)
    with ZipFile(annex) as archive:
        assert {
            "[Content_Types].xml",
            "_rels/.rels",
            "word/document.xml",
            "word/styles.xml",
            "word/_rels/document.xml.rels",
        } <= set(archive.namelist())

    registry = default_registry(published_at=CREATED_AT)
    problems = verify_annex(
        annex,
        build,
        documents=(EvidenceDocument(manifest=manifest, path=filing),),
        registry=registry,
    )

    assert problems == ()
    texts = document_texts(annex)
    assert ANNEX_TITLE in texts
    assert SOURCE_HEADING in texts
    assert METHOD_HEADING in texts
    assert DEFINITIONS_HEADING in texts
    assert "Synthetic plc - FY2022-FY2024" in texts


def test_the_source_row_definitions_and_methodology_are_present(tmp_path: Path) -> None:
    annex, _build, manifest, _ = render_case(tmp_path)
    texts = document_texts(annex)
    joined = "\n".join(texts)
    registry = default_registry(published_at=CREATED_AT)

    assert manifest.filename in texts
    assert manifest.sha256 in texts
    assert URL in texts
    assert manifest.retrieved_at.date().isoformat() in texts
    assert manifest.licence_class.value in texts
    for metric_id in ("revenue", "ebit", "net_income"):
        definition = registry.get(metric_id)
        assert definition.name in texts
        assert definition.definition in texts
    assert "facts that were written through the source ledger" in joined
    assert "ixbrl locator" in joined
    assert "passed that gate" in joined
    for marker in ("tbd", "todo", "lorem ipsum", "placeholder", "{{"):
        assert marker not in joined.casefold()


def test_definitions_are_read_from_the_registry(tmp_path: Path) -> None:
    base = default_registry(published_at=CREATED_AT)
    revenue = base.get("revenue").model_copy(
        update={"definition": "Revenue as defined by the test registry snapshot."}
    )
    changed = publish(
        base,
        (revenue,),
        note="test definition",
        published_by="test",
        published_at=CREATED_AT,
    )
    annex, _, _, _ = render_case(tmp_path, registry=changed)

    texts = document_texts(annex)

    assert "Revenue as defined by the test registry snapshot." in texts
    assert base.get("revenue").definition not in texts
    assert "version 2" in "\n".join(texts)


def test_the_annex_refuses_when_the_workbook_fails_the_gate(tmp_path: Path) -> None:
    build, pack, manifest, filing, workbook = make_case(tmp_path)
    book = load_workbook(workbook)
    book["_Source_Ledger"].sheet_state = "visible"
    book.save(workbook)
    out = tmp_path / "annex.docx"

    with pytest.raises(ExportRefused) as refused:
        render_annex(
            build,
            out,
            workbook=workbook,
            ledger=build.facts,
            documents=(EvidenceDocument(manifest=manifest, path=filing),),
            registry=default_registry(published_at=CREATED_AT),
            pack=pack,
        )

    assert any(defect.code.value == "source_sheet_visible" for defect in refused.value.defects)
    assert not out.exists()


def test_the_annex_refuses_a_metric_the_registry_does_not_define(tmp_path: Path) -> None:
    build, pack, manifest, filing, workbook = make_case(tmp_path)
    base = default_registry(published_at=CREATED_AT)
    without_revenue = base.model_copy(
        update={"metrics": tuple(m for m in base.metrics if m.metric_id != "revenue")}
    )
    out = tmp_path / "annex.docx"

    with pytest.raises(AnnexError, match="revenue: not defined"):
        render_annex(
            build,
            out,
            workbook=workbook,
            ledger=build.facts,
            documents=(EvidenceDocument(manifest=manifest, path=filing),),
            registry=without_revenue,
            pack=pack,
        )

    assert not out.exists()


def test_the_read_back_catches_a_placeholder(tmp_path: Path) -> None:
    annex, build, manifest, filing = render_case(tmp_path)
    tampered = tmp_path / "tampered.docx"
    rewrite_part(
        annex,
        tampered,
        old=b"</w:body>",
        new=b"<w:p><w:r><w:t>TBD</w:t></w:r></w:p></w:body>",
    )

    problems = verify_annex(
        tampered,
        build,
        documents=(EvidenceDocument(manifest=manifest, path=filing),),
        registry=default_registry(published_at=CREATED_AT),
    )

    assert any("placeholder text remains" in problem for problem in problems)


def test_the_read_back_catches_a_changed_source_row(tmp_path: Path) -> None:
    annex, build, manifest, filing = render_case(tmp_path)
    tampered = tmp_path / "tampered.docx"
    rewrite_part(
        annex,
        tampered,
        old=b"filing.htm",
        new=b"other.htm",
    )

    problems = verify_annex(
        tampered,
        build,
        documents=(EvidenceDocument(manifest=manifest, path=filing),),
        registry=default_registry(published_at=CREATED_AT),
    )

    assert any("source table" in problem for problem in problems)


def test_the_read_back_catches_a_changed_definition(tmp_path: Path) -> None:
    annex, build, manifest, filing = render_case(tmp_path)
    definition = default_registry(published_at=CREATED_AT).get("revenue").definition
    tampered = tmp_path / "tampered.docx"
    rewrite_part(
        annex,
        tampered,
        old=definition.encode(),
        new=b"Revenue as a hand-written sentence.",
    )

    problems = verify_annex(
        tampered,
        build,
        documents=(EvidenceDocument(manifest=manifest, path=filing),),
        registry=default_registry(published_at=CREATED_AT),
    )

    assert any("definitions table" in problem for problem in problems)
