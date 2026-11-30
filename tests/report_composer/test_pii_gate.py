"""P5-12 — every composer artefact passes the PII scan before it lands.

The page and the annex are staged beside their target and scanned with no
allowlist. A finding leaves no file at the caller's path and no temporary file
behind. The Intuit pair is re-rendered and its package parts compared with the
artefacts already in ``eval/reports``: identical bytes, except the workbook's
``docProps/core.xml``, whose timestamps are the render time, and the zip-level
headers, which carry the write time in both files.
"""

from __future__ import annotations

import re
import runpy
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID
from zipfile import ZipFile

import pytest
from openpyxl.worksheet.worksheet import Worksheet

from cddw.analysis.registry import publish
from cddw.analysis.seed import default_registry
from cddw.governance.pii import PiiBlocked, PiiKind
from cddw.market_pack.one_page import PageBuild, build_page
from cddw.market_pack.pack import MarketPack, build_pack
from cddw.report_composer.annex import render_annex
from cddw.report_composer.charts import attach_charts
from cddw.report_composer.export_gate import EvidenceDocument
from cddw.report_composer.sheet_page import render_page
from cddw.source_ledger.documents import DocumentManifest, LicenceClass, ingest_document

ROOT = Path(__file__).resolve().parents[2]
CREATED_AT = datetime(2026, 11, 21, 9, 0, tzinfo=UTC)
URL = "https://www.sec.gov/synthetic.htm"
CLIENT = UUID(int=1)
ENGAGEMENT = UUID(int=2)
ENTITY = UUID(int=3)
_TIMESTAMP = re.compile(rb"(<dcterms:(?:created|modified)\b[^>]*>)[^<]*")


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
    tmp_path: Path, *, document_name: str = "filing.htm"
) -> tuple[PageBuild, MarketPack, DocumentManifest, Path]:
    filing = tmp_path / document_name
    filing.write_bytes(annual_filing())
    manifest = ingest_document(
        filing,
        licence_class=LicenceClass.PUBLIC,
        retrieved_at=CREATED_AT,
        created_by="test",
        source_url=URL,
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
    return build, build_pack(build), manifest, filing


def same_parts(fresh: Path, committed: Path, *, volatile: frozenset[str] = frozenset()) -> None:
    with ZipFile(fresh) as left, ZipFile(committed) as right:
        assert sorted(left.namelist()) == sorted(right.namelist())
        for name in left.namelist():
            found, wanted = left.read(name), right.read(name)
            if name in volatile:
                found, wanted = _TIMESTAMP.sub(rb"\1", found), _TIMESTAMP.sub(rb"\1", wanted)
            assert found == wanted, f"{fresh.name}: {name} differs"


def test_a_page_footnote_carrying_an_email_is_refused(tmp_path: Path) -> None:
    # The document name is the one free string the footnote renders, so an
    # address there lands in the Sections footnote cell.
    build, pack, _, _ = make_case(tmp_path, document_name="alice@example.com.htm")
    out = tmp_path / "page.xlsx"

    with pytest.raises(PiiBlocked) as caught:
        render_page(build, out, pack=pack)

    assert PiiKind.EMAIL in [finding.kind for finding in caught.value.findings]
    assert caught.value.path.parent == tmp_path
    assert not out.exists()
    assert sorted(path.name for path in tmp_path.iterdir()) == ["alice@example.com.htm"]


def test_an_annex_definition_carrying_a_card_number_is_refused(tmp_path: Path) -> None:
    build, pack, manifest, filing = make_case(tmp_path)
    workbook = render_page(build, tmp_path / "page.xlsx", pack=pack)
    base = default_registry(published_at=CREATED_AT)
    revenue = base.get("revenue").model_copy(
        update={"definition": "Card on file: 4111 1111 1111 1111."}
    )
    changed = publish(
        base,
        (revenue,),
        note="PII probe definition",
        published_by="test",
        published_at=CREATED_AT,
    )
    out = tmp_path / "annex.docx"

    with pytest.raises(PiiBlocked) as caught:
        render_annex(
            build,
            out,
            workbook=workbook,
            ledger=build.facts,
            documents=(EvidenceDocument(manifest=manifest, path=filing),),
            registry=changed,
            pack=pack,
        )

    assert PiiKind.CARD in [finding.kind for finding in caught.value.findings]
    assert caught.value.path.parent == tmp_path
    assert not out.exists()
    assert not any(path.suffix == ".docx" for path in tmp_path.iterdir())


def test_the_intuit_page_and_annex_export_their_committed_content(tmp_path: Path) -> None:
    committed_page = ROOT / "eval" / "reports" / "intuit-one-page.xlsx"
    committed_annex = ROOT / "eval" / "reports" / "intuit-one-page-annex.docx"
    if not committed_page.is_file() or not committed_annex.is_file():
        pytest.skip("the P4-19 artefacts are absent; a regeneration has nothing to compare")

    source = runpy.run_path(str(ROOT / "scripts" / "intuit_source.py"))["load_intuit"]()
    build = source.build
    pack = build_pack(build)
    charts: list[str] = []

    def attach(sheet: Worksheet) -> None:
        charts.extend(attach_charts(sheet, build, source.registry))

    page = render_page(build, tmp_path / "intuit-one-page.xlsx", pack=pack, after_write=attach)
    annex = render_annex(
        build,
        tmp_path / "intuit-one-page-annex.docx",
        workbook=page,
        ledger=build.facts,
        documents=(EvidenceDocument(manifest=source.manifest, path=source.filing),),
        registry=source.registry,
        pack=pack,
    )

    assert len(charts) == 2
    same_parts(page, committed_page, volatile=frozenset({"docProps/core.xml"}))
    same_parts(annex, committed_annex)
