"""T5 — the partial workbook passes the same gate; a foreign citation still fails."""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path
from uuid import UUID, uuid4

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter

from cddw.market_pack.pack import DraftStatement, FactRef, MarketPack, PackSection
from cddw.market_pack.partial import PartialBuild, build_partial_pack, partial_build_from_ledger
from cddw.report_composer.export_gate import EvidenceDocument, GateCode, gate_export
from cddw.report_composer.sheet_page import DEFAULT_COLUMN_WIDTH, render_partial
from cddw.source_ledger.documents import DocumentManifest, LicenceClass, ingest_document
from cddw.source_ledger.enums import Basis, ExtractionMethod, FactStatus, Unit
from cddw.source_ledger.ixbrl import parse_ixbrl
from cddw.source_ledger.models import Fact

CLIENT = UUID(int=1)
ENGAGEMENT = UUID(int=2)
ENTITY = UUID(int=3)
CREATED_AT = datetime(2026, 11, 21, 9, 0, tzinfo=UTC)
MAPPING = {
    "gb:GrossProfit": "gross_profit",
    "gb:OperatingProfit": "ebit",
    "gb:ProfitForTheYear": "net_income",
    "gb:CapitalExpenditure": "capex",
    "gb:NetDebt": "net_debt",
}
DURATION_VALUES = {
    "gb:GrossProfit": ("2164", "2330"),
    "gb:OperatingProfit": ("451", "492"),
    "gb:ProfitForTheYear": ("314", "361"),
    "gb:CapitalExpenditure": ("169", "183"),
}


def sage_filing() -> bytes:
    def duration(concept: str, values: tuple[str, str]) -> str:
        return "".join(
            f'<ix:nonFraction name="{concept}" contextRef="{context}" unitRef="gbp"'
            f' decimals="-6" scale="6">{value}</ix:nonFraction>'
            for context, value in zip(("d2024", "d2025"), values, strict=True)
        )

    facts = "".join(duration(concept, values) for concept, values in DURATION_VALUES.items())
    facts += (
        '<ix:nonFraction name="gb:NetDebt" contextRef="i2025" unitRef="gbp"'
        ' decimals="-6" scale="6">1189</ix:nonFraction>'
    )
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<html xmlns="http://www.w3.org/1999/xhtml"
      xmlns:ix="http://www.xbrl.org/2013/inlineXBRL"
      xmlns:xbrli="http://www.xbrl.org/2003/instance"
      xmlns:gb="http://xbrl.frc.org.uk/gb/2025">
<head><title>Synthetic Sage filing</title></head>
<body>
<ix:header>
<ix:resources>
<xbrli:context id="d2024">
  <xbrli:entity>
    <xbrli:identifier scheme="http://www.companieshouse.gov.uk">02231246</xbrli:identifier>
  </xbrli:entity>
  <xbrli:period>
    <xbrli:startDate>2023-10-01</xbrli:startDate>
    <xbrli:endDate>2024-09-30</xbrli:endDate>
  </xbrli:period>
</xbrli:context>
<xbrli:context id="d2025">
  <xbrli:entity>
    <xbrli:identifier scheme="http://www.companieshouse.gov.uk">02231246</xbrli:identifier>
  </xbrli:entity>
  <xbrli:period>
    <xbrli:startDate>2024-10-01</xbrli:startDate>
    <xbrli:endDate>2025-09-30</xbrli:endDate>
  </xbrli:period>
</xbrli:context>
<xbrli:context id="i2025">
  <xbrli:entity>
    <xbrli:identifier scheme="http://www.companieshouse.gov.uk">02231246</xbrli:identifier>
  </xbrli:entity>
  <xbrli:period>
    <xbrli:instant>2025-09-30</xbrli:instant>
  </xbrli:period>
</xbrli:context>
<xbrli:unit id="gbp"><xbrli:measure>iso4217:GBP</xbrli:measure></xbrli:unit>
</ix:resources>
</ix:header>
<p>{facts}</p>
</body>
</html>
""".encode()


def make_case(
    tmp_path: Path,
) -> tuple[PartialBuild, MarketPack, Path, DocumentManifest, Path]:
    filing = tmp_path / "sage.htm"
    filing.write_bytes(sage_filing())
    manifest = ingest_document(
        filing,
        licence_class=LicenceClass.PUBLIC,
        retrieved_at=CREATED_AT,
        created_by="test",
        source_url="https://find-and-update.company-information.service.gov.uk/synthetic.htm",
    )
    facts = tuple(
        Fact(
            fact_id=uuid4(),
            client_id=CLIENT,
            engagement_id=ENGAGEMENT,
            entity_id=ENTITY,
            metric_id=MAPPING[item.concept],
            registry_version=1,
            period_start=item.period_start,
            period_end=item.period_end,
            instant=item.instant,
            value=item.value,
            unit=Unit.CURRENCY,
            scale=1_000_000,
            currency="GBP",
            basis=Basis.REPORTED,
            source_doc_id=manifest.doc_id,
            source_locator=item.locator,
            extraction_method=ExtractionMethod.XBRL,
            extractor_version="test",
            verified_locator_resolves=True,
            status=FactStatus.APPROVED,
            created_at=CREATED_AT,
            created_by="test",
        )
        for item in parse_ixbrl(filing.read_bytes()).facts
    )
    build = partial_build_from_ledger(
        facts,
        engagement_id=ENGAGEMENT,
        manifest=manifest,
        source_note="Synthetic Sage",
        entity_name="The Sage Group plc",
        filing=filing,
    )
    pack = build_partial_pack(build)
    page = render_partial(build, tmp_path / "sage.xlsx", pack=pack)
    return build, pack, page, manifest, filing


def test_the_partial_workbook_passes_the_gate(tmp_path: Path) -> None:
    build, pack, page, manifest, filing = make_case(tmp_path)

    result = gate_export(
        page,
        build=build,
        ledger=build.facts,
        documents=(EvidenceDocument(manifest=manifest, path=filing),),
        pack=pack,
    )

    assert result.ok, result.defects


def test_the_partial_sources_sheet_sets_an_explicit_width_on_every_column(
    tmp_path: Path,
) -> None:
    _, _, page, _, _ = make_case(tmp_path)
    sources = load_workbook(page)["_Source_Ledger"]
    letters = [get_column_letter(index) for index in range(1, sources.max_column + 1)]
    unset = "GHIJKLNOPQS"

    assert sources.max_column == 19
    assert all(sources.column_dimensions[letter].width is not None for letter in letters)
    assert {letter: sources.column_dimensions[letter].width for letter in unset} == (
        dict.fromkeys(unset, DEFAULT_COLUMN_WIDTH)
    )


def test_a_statement_citing_a_fact_outside_the_engagement_is_refused(tmp_path: Path) -> None:
    build, pack, page, manifest, filing = make_case(tmp_path)
    # The revenue fact exists in another engagement's ledger, not this one.
    revenue = FactRef(metric_id="revenue", period_end=date(2025, 9, 30))
    broken = MarketPack(
        sections=(
            PackSection(
                section_id="gross_profit",
                title="Gross profit",
                statements=(
                    DraftStatement(
                        section_id="gross_profit",
                        text="Revenue was 1,200 million GBP in FY2025.",
                        facts=(revenue,),
                    ),
                ),
            ),
            *pack.sections[1:],
        )
    )

    result = gate_export(
        page,
        build=build,
        ledger=build.facts,
        documents=(EvidenceDocument(manifest=manifest, path=filing),),
        pack=broken,
    )

    codes = {defect.code for defect in result.defects}
    assert GateCode.STATEMENT_UNRESOLVED in codes
    assert any(
        defect.where == "Sections row 2" and defect.code is GateCode.STATEMENT_UNRESOLVED
        for defect in result.defects
    )
