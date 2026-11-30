"""P4-20 — the Market Pack deck plan: verbatim statements, sources, refusals."""

from __future__ import annotations

import hashlib
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4
from zipfile import ZIP_DEFLATED, ZipFile

import pytest

from cddw.market_pack.deck import (
    CONTENT_LAYOUT,
    TITLE_LAYOUT,
    DeckPlan,
    DeckPlanError,
    plan_deck,
    write_deck,
)
from cddw.market_pack.pack import (
    DraftStatement,
    FactRef,
    MarketPack,
    PackSection,
)
from cddw.report_composer.deck_sections import DeckSectionError
from cddw.report_composer.footnotes import footnote_text, footnotes
from cddw.report_composer.presentation import inspect_presentation
from cddw.source_ledger.documents import DocumentManifest, LicenceClass
from cddw.source_ledger.enums import Basis, ExtractionMethod, FactStatus, Unit
from cddw.source_ledger.models import Fact

NOW = datetime(2026, 11, 25, 9, 0, tzinfo=UTC)
CLIENT = UUID(int=1)
ENGAGEMENT = UUID(int=2)
ENTITY = UUID(int=3)
END = date(2025, 7, 31)
START = date(2024, 8, 1)
DOC_A = UUID(int=101)
DOC_B = UUID(int=102)
SHA_A = "a" * 64
SHA_B = "b" * 64
LAYOUTS = (TITLE_LAYOUT, CONTENT_LAYOUT)

P = "http://schemas.openxmlformats.org/presentationml/2006/main"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
CT = "http://schemas.openxmlformats.org/package/2006/content-types"
REL = "http://schemas.openxmlformats.org/package/2006/relationships"
NS = f'xmlns:p="{P}" xmlns:a="{A}" xmlns:r="{R}"'


def _manifest(doc_id: UUID, sha256: str, filename: str) -> DocumentManifest:
    return DocumentManifest(
        doc_id=doc_id,
        sha256=sha256,
        filename=filename,
        media_type="text/html",
        byte_size=100,
        retrieved_at=NOW,
        licence_class=LicenceClass.PUBLIC,
        created_at=NOW,
        created_by="tester",
    )


DOC_A_MANIFEST = _manifest(DOC_A, SHA_A, "intuit-10k.htm")
DOC_B_MANIFEST = _manifest(DOC_B, SHA_B, "intuit-8k.htm")


def _fact(
    metric_id: str,
    value: str,
    *,
    doc_id: UUID = DOC_A,
    locator: str = "ixbrl:us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax|2025|USD",
    status: FactStatus = FactStatus.APPROVED,
) -> Fact:
    return Fact.model_validate(
        {
            "fact_id": uuid4(),
            "client_id": CLIENT,
            "engagement_id": ENGAGEMENT,
            "entity_id": ENTITY,
            "metric_id": metric_id,
            "registry_version": 1,
            "period_start": START,
            "period_end": END,
            "value": Decimal(value),
            "unit": Unit.CURRENCY,
            "scale": 1,
            "currency": "USD",
            "basis": Basis.REPORTED,
            "source_doc_id": doc_id,
            "source_locator": locator,
            "extraction_method": ExtractionMethod.XBRL,
            "extractor_version": "test-0",
            "verified_locator_resolves": True,
            "status": status,
            "created_at": NOW,
            "created_by": "tester",
        }
    )


REVENUE = _fact("revenue", "1000000")
MARGIN = _fact("operating_income", "250000", locator="ixbrl:us-gaap:OperatingIncomeLoss|2025|USD")
OTHER_DOC = _fact(
    "capex",
    "50000",
    doc_id=DOC_B,
    locator="ixbrl:us-gaap:PaymentsToAcquirePropertyPlantAndEquipment|2025|USD",
)


def _section(section_id: str, title: str, text: str, refs: tuple[FactRef, ...]) -> PackSection:
    return PackSection(
        section_id=section_id,
        title=title,
        statements=(DraftStatement(section_id=section_id, text=text, facts=refs),),
    )


def _pack(*sections: PackSection) -> MarketPack:
    return MarketPack(sections=sections)


def _revenue_ref() -> FactRef:
    return FactRef(metric_id="revenue", period_end=END)


def _income_ref() -> FactRef:
    return FactRef(metric_id="operating_income", period_end=END)


ONE_DOC_PACK = _pack(
    _section(
        "revenue_trend",
        "Revenue trend",
        "Revenue was 1 million US dollars in FY2025.",
        (_revenue_ref(),),
    ),
    _section(
        "profitability",
        "Profitability",
        "Operating income was 0.25 million US dollars in FY2025.",
        (_income_ref(),),
    ),
)
ONE_DOC_FACTS = (REVENUE, MARGIN)
ONE_DOC_DOCS = (DOC_A_MANIFEST,)

TWO_DOC_PACK = _pack(
    _section(
        "revenue_trend",
        "Revenue trend",
        "Revenue was 1 million US dollars in FY2025.",
        (_revenue_ref(),),
    ),
    _section(
        "capex",
        "Capital expenditure",
        "Capital expenditure was 0.05 million US dollars in FY2025.",
        (FactRef(metric_id="capex", period_end=END),),
    ),
)
TWO_DOC_FACTS = (REVENUE, OTHER_DOC)
TWO_DOC_DOCS = (DOC_A_MANIFEST, DOC_B_MANIFEST)


def _plan(pack: MarketPack = ONE_DOC_PACK, facts: tuple[Fact, ...] = ONE_DOC_FACTS) -> DeckPlan:
    return plan_deck(
        pack,
        facts,
        company="Intuit Inc.",
        period="FY2025",
        layouts=LAYOUTS,
        documents=(DOC_A_MANIFEST,),
    )


def _code(error: pytest.ExceptionInfo[Exception]) -> str:
    return str(error.value).split(":", 1)[0]


def _ph(shape_id: int, kind: str, geometry: tuple[int, int, int, int] | None = None) -> str:
    if geometry is None:
        properties = "<p:spPr/>"
    else:
        properties = (
            f'<p:spPr><a:xfrm><a:off x="{geometry[0]}" y="{geometry[1]}"/>'
            f'<a:ext cx="{geometry[2]}" cy="{geometry[3]}"/></a:xfrm></p:spPr>'
        )
    return (
        f'<p:sp><p:nvSpPr><p:cNvPr id="{shape_id}" name="Placeholder {shape_id}"/>'
        f'<p:cNvSpPr/><p:nvPr><p:ph type="{kind}"/></p:nvPr></p:nvSpPr>'
        f"{properties}<p:txBody><a:bodyPr/><a:lstStyle/><a:p/></p:txBody></p:sp>"
    )


def _layout(name: str, shapes: str) -> str:
    return (
        f'<p:sldLayout {NS}><p:cSld name="{name}"><p:spTree>'
        '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
        f"<p:grpSpPr/>{shapes}"
        "</p:spTree></p:cSld></p:sldLayout>"
    )


LAYOUTS_XML = (
    _layout(
        "Title Slide", _ph(1, "ctrTitle", (5, 6, 310, 50)) + _ph(2, "subTitle", (5, 60, 310, 120))
    ),
    _layout("Title and Content", _ph(1, "title") + _ph(2, "obj")),
)

MASTER = (
    f'<p:sldMaster {NS}><p:cSld name="Office Theme"><p:spTree>'
    '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
    f"<p:grpSpPr/>{_ph(1, 'title', (10, 20, 300, 40))}{_ph(2, 'body', (10, 100, 300, 200))}"
    "</p:spTree></p:cSld></p:sldMaster>"
)

PRESENTATION = (
    f"<p:presentation {NS}>"
    '<p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId1"/></p:sldMasterIdLst>'
    '<p:sldIdLst><p:sldId id="256" r:id="rId2"/></p:sldIdLst>'
    '<p:sldSz cx="12192000" cy="6858000"/>'
    '<p:notesSz cx="6858000" cy="9144000"/>'
    "</p:presentation>"
)

PRESENTATION_RELS = (
    f'<Relationships xmlns="{REL}">'
    '<Relationship Id="rId1" '
    'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster" '
    'Target="slideMasters/slideMaster1.xml"/>'
    '<Relationship Id="rId2" '
    'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" '
    'Target="slides/slide1.xml"/>'
    "</Relationships>"
)

SLIDE = (
    f"<p:sld {NS}><p:cSld><p:spTree>"
    '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
    "<p:grpSpPr/>"
    "</p:spTree></p:cSld></p:sld>"
)

SLIDE_RELS = (
    f'<Relationships xmlns="{REL}">'
    '<Relationship Id="rId1" '
    'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout" '
    'Target="../slideLayouts/slideLayout2.xml"/>'
    "</Relationships>"
)

LAYOUT_RELS = (
    f'<Relationships xmlns="{REL}">'
    '<Relationship Id="rId1" '
    'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster" '
    'Target="../slideMasters/slideMaster1.xml"/>'
    "</Relationships>"
)

PACKAGE_RELS = (
    f'<Relationships xmlns="{REL}">'
    '<Relationship Id="rId1" '
    'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
    'Target="ppt/presentation.xml"/>'
    "</Relationships>"
)

CONTENT_TYPES = (
    f'<Types xmlns="{CT}">'
    '<Default Extension="rels" '
    'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="xml" ContentType="application/xml"/>'
    '<Override PartName="/ppt/presentation.xml" '
    'ContentType="application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"/>'
    '<Override PartName="/ppt/slideMasters/slideMaster1.xml" '
    'ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideMaster+xml"/>'
    '<Override PartName="/ppt/slideLayouts/slideLayout1.xml" '
    'ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideLayout+xml"/>'
    '<Override PartName="/ppt/slideLayouts/slideLayout2.xml" '
    'ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideLayout+xml"/>'
    '<Override PartName="/ppt/slides/slide1.xml" '
    'ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>'
    '<Override PartName="/docProps/app.xml" '
    'ContentType="application/vnd.openxmlformats-officedocument.extended-properties+xml"/>'
    "</Types>"
)


def _deck(path: Path, *, layouts: int = 2) -> Path:
    with ZipFile(path, "w", ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", CONTENT_TYPES)
        archive.writestr("_rels/.rels", PACKAGE_RELS)
        archive.writestr("docProps/app.xml", "<Properties><Slides>1</Slides></Properties>")
        archive.writestr("ppt/presentation.xml", PRESENTATION)
        archive.writestr("ppt/_rels/presentation.xml.rels", PRESENTATION_RELS)
        archive.writestr("ppt/slideMasters/slideMaster1.xml", MASTER)
        for index in range(1, layouts + 1):
            archive.writestr(f"ppt/slideLayouts/slideLayout{index}.xml", LAYOUTS_XML[index - 1])
            archive.writestr(f"ppt/slideLayouts/_rels/slideLayout{index}.xml.rels", LAYOUT_RELS)
        archive.writestr("ppt/slides/slide1.xml", SLIDE)
        archive.writestr("ppt/slides/_rels/slide1.xml.rels", SLIDE_RELS)
    return path


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_the_plan_is_a_title_one_slide_per_section_and_sources() -> None:
    plan = _plan()
    assert (plan.company, plan.period) == ("Intuit Inc.", "FY2025")
    assert [spec.section_id for spec in plan.sections] == ["revenue_trend", "profitability"]
    assert [spec.title for spec in plan.sections] == ["Revenue trend", "Profitability"]
    assert len(plan.sources) == 1


def test_bullet_text_is_the_statement_text_verbatim() -> None:
    plan = _plan()
    spec = plan.sections[0]
    statement = ONE_DOC_PACK.sections[0].statements[0]
    assert spec.bullets[0] == statement.text
    assert spec.bullets[1] == footnote_text((REVENUE,), document_name=DOC_A_MANIFEST.filename)


def test_the_footnote_line_is_the_last_bullet_and_matches_the_citations() -> None:
    plan = _plan()
    for spec in plan.sections:
        assert spec.bullets[-1] == " ".join(spec.citations)
        assert spec.citations[0].startswith("[Source: intuit-10k.htm, XBRL ")


def test_each_section_lists_its_resolved_fact_ids_in_citation_order() -> None:
    plan = _plan()
    assert plan.sections[0].fact_ids == (REVENUE.fact_id,)
    assert plan.sections[1].fact_ids == (MARGIN.fact_id,)


def test_citations_come_from_the_document_name_not_the_fact() -> None:
    plan = _plan()
    expected = footnotes((REVENUE,), document_name=DOC_A_MANIFEST.filename)
    assert plan.sections[0].citations == expected


def test_sources_name_each_document_once_with_the_first_twelve_hex() -> None:
    plan = _plan()
    assert plan.sources == (f"intuit-10k.htm — sha256 {SHA_A[:12]}",)


def test_sources_follow_first_appearance_and_dedupe_documents() -> None:
    plan = plan_deck(
        TWO_DOC_PACK,
        TWO_DOC_FACTS,
        company="Intuit Inc.",
        period="FY2025",
        layouts=LAYOUTS,
        documents=TWO_DOC_DOCS,
    )
    assert plan.sources == (
        f"intuit-10k.htm — sha256 {SHA_A[:12]}",
        f"intuit-8k.htm — sha256 {SHA_B[:12]}",
    )


def test_the_same_pack_and_facts_plan_the_same_deck() -> None:
    assert _plan() == _plan()


def test_a_blank_company_or_period_is_refused() -> None:
    with pytest.raises(DeckPlanError) as error:
        plan_deck(
            ONE_DOC_PACK,
            ONE_DOC_FACTS,
            company="  ",
            period="FY2025",
            layouts=LAYOUTS,
            documents=ONE_DOC_DOCS,
        )
    assert _code(error) == "empty_heading"
    with pytest.raises(DeckPlanError) as period_error:
        plan_deck(
            ONE_DOC_PACK,
            ONE_DOC_FACTS,
            company="Intuit Inc.",
            period=" ",
            layouts=LAYOUTS,
            documents=ONE_DOC_DOCS,
        )
    assert _code(period_error) == "empty_heading"


def test_a_template_without_the_two_layouts_is_refused() -> None:
    with pytest.raises(DeckPlanError) as error:
        plan_deck(
            ONE_DOC_PACK,
            ONE_DOC_FACTS,
            company="Intuit Inc.",
            period="FY2025",
            layouts=(CONTENT_LAYOUT,),
            documents=ONE_DOC_DOCS,
        )
    assert _code(error) == "missing_layout"


def test_an_empty_pack_is_refused() -> None:
    empty = MarketPack.model_construct(sections=())
    with pytest.raises(DeckPlanError) as error:
        plan_deck(
            empty,
            ONE_DOC_FACTS,
            company="Intuit Inc.",
            period="FY2025",
            layouts=LAYOUTS,
            documents=ONE_DOC_DOCS,
        )
    assert _code(error) == "empty_pack"


def test_a_statement_without_citations_is_refused() -> None:
    pack = _pack(
        PackSection(
            section_id="revenue_trend",
            title="Revenue trend",
            statements=(
                DraftStatement(
                    section_id="revenue_trend",
                    text="Revenue was 1 million US dollars in FY2025.",
                    facts=(),
                ),
            ),
        )
    )
    with pytest.raises(DeckPlanError) as error:
        plan_deck(
            pack,
            ONE_DOC_FACTS,
            company="Intuit Inc.",
            period="FY2025",
            layouts=LAYOUTS,
            documents=ONE_DOC_DOCS,
        )
    assert _code(error) == "uncited_statement"


def test_a_statement_citing_a_fact_outside_the_supplied_facts_is_refused() -> None:
    with pytest.raises(DeckPlanError) as error:
        plan_deck(
            ONE_DOC_PACK,
            (REVENUE,),
            company="Intuit Inc.",
            period="FY2025",
            layouts=LAYOUTS,
            documents=ONE_DOC_DOCS,
        )
    assert _code(error) == "foreign_fact"


def test_an_unapproved_fact_is_refused() -> None:
    proposed = Fact.model_validate(REVENUE.model_dump() | {"status": FactStatus.PROPOSED})
    with pytest.raises(DeckPlanError) as error:
        plan_deck(
            ONE_DOC_PACK,
            (proposed, MARGIN),
            company="Intuit Inc.",
            period="FY2025",
            layouts=LAYOUTS,
            documents=ONE_DOC_DOCS,
        )
    assert _code(error) == "unapproved_fact"


def test_a_section_whose_statements_span_two_documents_is_refused() -> None:
    pack = _pack(
        _section(
            "mixed",
            "Mixed",
            "Revenue was 1 million US dollars and capex 0.05 million US dollars in FY2025.",
            (_revenue_ref(), FactRef(metric_id="capex", period_end=END)),
        )
    )
    with pytest.raises(DeckPlanError) as error:
        plan_deck(
            pack,
            (REVENUE, OTHER_DOC),
            company="Intuit Inc.",
            period="FY2025",
            layouts=LAYOUTS,
            documents=TWO_DOC_DOCS,
        )
    assert _code(error) == "section_spans_documents"


def test_a_cited_document_that_was_not_supplied_is_refused() -> None:
    with pytest.raises(DeckPlanError) as error:
        plan_deck(
            ONE_DOC_PACK,
            ONE_DOC_FACTS,
            company="Intuit Inc.",
            period="FY2025",
            layouts=LAYOUTS,
        )
    assert _code(error) == "unknown_document"


def test_a_refusal_on_the_second_section_leaves_no_output_and_the_template_alone(
    tmp_path: Path,
) -> None:
    template = _deck(tmp_path / "buyer.pptx")
    before = _sha256(template)
    bad = _pack(
        ONE_DOC_PACK.sections[0],
        _section(
            "profitability",
            "Profitability",
            "Operating income was 0.25 million US dollars in FY2025.",
            (_income_ref(),),
        ),
    )
    with pytest.raises(DeckPlanError) as error:
        plan_deck(
            bad,
            (REVENUE,),
            company="Intuit Inc.",
            period="FY2025",
            layouts=LAYOUTS,
            documents=ONE_DOC_DOCS,
        )
    assert _code(error) == "foreign_fact"
    assert not (tmp_path / "out.pptx").exists()
    assert _sha256(template) == before


def test_write_deck_appends_the_title_sections_and_sources(tmp_path: Path) -> None:
    template = _deck(tmp_path / "buyer.pptx")
    out = tmp_path / "pack.pptx"
    receipt = write_deck(template, out, _plan())
    assert (receipt.slides_before, receipt.slides_after) == (1, 5)
    assert [slide.layout for slide in receipt.appended] == [
        TITLE_LAYOUT,
        CONTENT_LAYOUT,
        CONTENT_LAYOUT,
        CONTENT_LAYOUT,
    ]
    assert len(inspect_presentation(out).slides) == 5
    assert receipt.output_sha256 == _sha256(out)


def test_write_deck_refuses_a_template_missing_the_content_layout(tmp_path: Path) -> None:
    template = _deck(tmp_path / "one-layout.pptx", layouts=1)
    out = tmp_path / "out.pptx"
    with pytest.raises(DeckSectionError) as error:
        write_deck(template, out, _plan())
    assert str(error.value).split(":", 1)[0] == "unknown_layout"
    assert not out.exists()
