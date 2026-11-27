"""T5 - the DOCX annex: source list, methodology note and definitions.

The annex is written as a minimal WordprocessingML package by ``zipfile`` so the
repository keeps its first-party route and adds no dependency. It is emitted
only after the workbook has passed the export gate, which keeps the annex from
citing a document or fact the workbook would refuse.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from pathlib import Path
from xml.etree import ElementTree
from xml.sax.saxutils import escape
from zipfile import ZIP_DEFLATED, ZipFile

from ..analysis.registry import MetricRegistry, UnknownMetric
from ..market_pack.one_page import PageBuild
from ..market_pack.pack import MarketPack
from ..source_ledger.models import Fact
from .export_gate import EvidenceDocument, gate_export
from .staging import staged_export

ANNEX_TITLE = "Source and methodology annex"
SOURCE_HEADING = "Source list"
METHOD_HEADING = "Methodology note"
DEFINITIONS_HEADING = "Definitions"
SOURCE_HEADERS = ("Document", "SHA-256", "URL", "Retrieved", "Licence")
DEFINITION_HEADERS = ("Metric", "Definition")
EMPTY_URL = "not recorded"

_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_PACKAGE_RELS = "http://schemas.openxmlformats.org/package/2006/relationships"
_CONTENT_TYPES = "http://schemas.openxmlformats.org/package/2006/content-types"
_DOCUMENT_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_XML_DECL = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
_REQUIRED_PARTS = (
    "[Content_Types].xml",
    "_rels/.rels",
    "word/document.xml",
    "word/styles.xml",
    "word/_rels/document.xml.rels",
)
_PLACEHOLDERS = ("tbd", "todo", "lorem ipsum", "placeholder", "[insert", "{{", "}}")
_INVALID_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


class AnnexError(ValueError):
    """The annex cannot be assembled from the supplied records."""


def _text(value: object) -> str:
    return escape(_INVALID_XML.sub("", str(value)))


def _paragraph(text: str, style: str | None = None) -> str:
    properties = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style else ""
    return f'<w:p>{properties}<w:r><w:t xml:space="preserve">{_text(text)}</w:t></w:r></w:p>'


def _cell(text: str, width: int, *, bold: bool = False, shade: str | None = None) -> str:
    run = "<w:rPr><w:b/></w:rPr>" if bold else ""
    fill = f'<w:shd w:val="clear" w:color="auto" w:fill="{shade}"/>' if shade else ""
    return (
        f'<w:tc><w:tcPr><w:tcW w:w="{width}" w:type="dxa"/>{fill}</w:tcPr>'
        f'<w:p><w:r>{run}<w:t xml:space="preserve">{_text(text)}</w:t></w:r></w:p></w:tc>'
    )


def _table(
    headers: tuple[str, ...], rows: tuple[tuple[str, ...], ...], widths: tuple[int, ...]
) -> str:
    grid = "".join(f'<w:gridCol w:w="{width}"/>' for width in widths)
    header = (
        "<w:tr><w:trPr><w:tblHeader/></w:trPr>"
        + "".join(
            _cell(text, width, bold=True, shade="E7E6E6")
            for text, width in zip(headers, widths, strict=True)
        )
        + "</w:tr>"
    )
    body = "".join(
        "<w:tr>"
        + "".join(_cell(text, width) for text, width in zip(row, widths, strict=True))
        + "</w:tr>"
        for row in rows
    )
    borders = (
        "<w:tblBorders>"
        + "".join(
            f'<w:{side} w:val="single" w:sz="4" w:space="0" w:color="auto"/>'
            for side in ("top", "left", "bottom", "right", "insideH", "insideV")
        )
        + "</w:tblBorders>"
    )
    return (
        "<w:tbl><w:tblPr>"
        '<w:tblStyle w:val="TableGrid"/><w:tblW w:w="0" w:type="auto"/>'
        f"{borders}</w:tblPr>"
        f"<w:tblGrid>{grid}</w:tblGrid>{header}{body}</w:tbl>"
    )


def _styles_xml() -> str:
    border = (
        "<w:tblBorders>"
        + "".join(
            f'<w:{side} w:val="single" w:sz="4" w:space="0" w:color="auto"/>'
            for side in ("top", "left", "bottom", "right", "insideH", "insideV")
        )
        + "</w:tblBorders>"
    )
    return (
        _XML_DECL + f'<w:styles xmlns:w="{_W}">'
        "<w:docDefaults><w:rPrDefault><w:rPr>"
        '<w:rFonts w:ascii="Calibri" w:hAnsi="Calibri"/>'
        '<w:sz w:val="22"/><w:szCs w:val="22"/>'
        "</w:rPr></w:rPrDefault>"
        '<w:pPrDefault><w:pPr><w:spacing w:after="120"/></w:pPr></w:pPrDefault>'
        "</w:docDefaults>"
        '<w:style w:type="paragraph" w:default="1" w:styleId="Normal">'
        '<w:name w:val="Normal"/><w:qFormat/></w:style>'
        '<w:style w:type="paragraph" w:styleId="Title">'
        '<w:name w:val="Title"/><w:basedOn w:val="Normal"/>'
        '<w:next w:val="Normal"/><w:qFormat/><w:rPr>'
        '<w:b/><w:sz w:val="36"/><w:szCs w:val="36"/>'
        "</w:rPr></w:style>"
        '<w:style w:type="paragraph" w:styleId="Heading1">'
        '<w:name w:val="heading 1"/><w:basedOn w:val="Normal"/>'
        '<w:next w:val="Normal"/><w:qFormat/><w:pPr>'
        '<w:keepNext/><w:spacing w:before="240" w:after="120"/>'
        '<w:outlineLvl w:val="0"/></w:pPr><w:rPr>'
        '<w:b/><w:sz w:val="28"/><w:szCs w:val="28"/>'
        "</w:rPr></w:style>"
        '<w:style w:type="table" w:styleId="TableGrid">'
        '<w:name w:val="Table Grid"/><w:tblPr>'
        f"{border}</w:tblPr></w:style>"
        "</w:styles>"
    )


def _content_types_xml() -> str:
    return (
        _XML_DECL + f'<Types xmlns="{_CONTENT_TYPES}">'
        '<Default Extension="rels" '
        'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        '<Override PartName="/word/styles.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
        "</Types>"
    )


def _package_rels_xml() -> str:
    return (
        _XML_DECL + f'<Relationships xmlns="{_PACKAGE_RELS}">'
        f'<Relationship Id="rId1" Type="{_DOCUMENT_REL}/officeDocument" '
        'Target="word/document.xml"/>'
        "</Relationships>"
    )


def _document_rels_xml() -> str:
    return (
        _XML_DECL + f'<Relationships xmlns="{_PACKAGE_RELS}">'
        f'<Relationship Id="rId1" Type="{_DOCUMENT_REL}/styles" Target="styles.xml"/>'
        "</Relationships>"
    )


def _cited_metrics(build: PageBuild) -> tuple[str, ...]:
    return tuple(dict.fromkeys(fact.metric_id for fact in build.facts))


def _source_rows(
    build: PageBuild, documents: tuple[EvidenceDocument, ...]
) -> tuple[tuple[str, ...], ...]:
    by_id = {document.manifest.doc_id: document.manifest for document in documents}
    rows: list[tuple[str, ...]] = []
    seen: set[object] = set()
    for fact in build.facts:
        if fact.source_doc_id in seen:
            continue
        seen.add(fact.source_doc_id)
        manifest = by_id.get(fact.source_doc_id)
        if manifest is None:
            raise AnnexError(
                f"fact {fact.fact_id} cites document {fact.source_doc_id}, "
                "which was not supplied to the annex"
            )
        rows.append(
            (
                manifest.filename,
                manifest.sha256,
                manifest.source_url or EMPTY_URL,
                manifest.retrieved_at.date().isoformat(),
                manifest.licence_class.value,
            )
        )
    return tuple(rows)


def _definition_rows(
    registry: MetricRegistry, metric_ids: tuple[str, ...]
) -> tuple[tuple[str, str], ...]:
    rows: list[tuple[str, str]] = []
    for metric_id in metric_ids:
        try:
            metric = registry.get(metric_id)
        except UnknownMetric as error:
            raise AnnexError(
                f"{metric_id}: not defined in metric registry version {registry.version}"
            ) from error
        rows.append((metric.name, metric.definition))
    return tuple(rows)


def _document_xml(
    build: PageBuild,
    source_rows: tuple[tuple[str, ...], ...],
    definition_rows: tuple[tuple[str, str], ...],
    registry: MetricRegistry,
) -> str:
    first, last = build.periods[0], build.periods[-1]
    methodology = (
        "The pack reports only facts that were written through the source ledger. "
        "Each fact carries its metric, period, basis, value, source document and "
        "evidence record; no figure is computed or inserted by a language model.",
        "An iXBRL fact names its evidence with an ixbrl locator (concept, context, "
        "unit and occurrence). A fact taken from a filed page names its page, quoted "
        "text and bounding box instead. The export gate re-reads the artefact, resolves "
        "every locator against the hashed document, requires each fact to be approved, "
        "and refuses the export when any citation cannot be verified.",
        "This annex is written only after the workbook has passed that gate. It "
        "therefore cites only facts the workbook is allowed to export.",
    )
    parts = [
        _paragraph(ANNEX_TITLE, "Title"),
        _paragraph(f"{build.entity_name} - FY{first.year}-FY{last.year}"),
        _paragraph(SOURCE_HEADING, "Heading1"),
        _table(SOURCE_HEADERS, source_rows, (2_100, 3_300, 2_900, 1_200, 1_200)),
        _paragraph(METHOD_HEADING, "Heading1"),
        *(_paragraph(item) for item in methodology),
        _paragraph(DEFINITIONS_HEADING, "Heading1"),
        _paragraph(
            f"Definitions are read from metric registry version {registry.version}, "
            f"published {registry.published_at.date().isoformat()} by "
            f"{registry.published_by}."
        ),
        _table(DEFINITION_HEADERS, definition_rows, (2_200, 8_500)),
    ]
    body = "".join(parts)
    section = (
        "<w:sectPr>"
        '<w:pgSz w:w="12240" w:h="15840"/>'
        '<w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440" '
        'w:header="720" w:footer="720" w:gutter="0"/>'
        "</w:sectPr>"
    )
    return (
        _XML_DECL + f'<w:document xmlns:w="{_W}" xmlns:r="{_R}"><w:body>'
        f"{body}{section}</w:body></w:document>"
    )


def _write_package(target: Path, document: str) -> None:
    parts = {
        "[Content_Types].xml": _content_types_xml(),
        "_rels/.rels": _package_rels_xml(),
        "word/document.xml": document,
        "word/styles.xml": _styles_xml(),
        "word/_rels/document.xml.rels": _document_rels_xml(),
    }
    with ZipFile(target, "w", compression=ZIP_DEFLATED) as archive:
        for name, content in parts.items():
            archive.writestr(name, content)


def render_annex(
    build: PageBuild,
    out: Path,
    *,
    workbook: Path,
    ledger: Iterable[Fact],
    documents: Iterable[EvidenceDocument],
    registry: MetricRegistry,
    pack: MarketPack | None = None,
) -> Path:
    """Write the annex and return its path, refusing when either gate refuses.

    The export gate runs before any content is assembled. The package is staged
    beside the target and PII-scanned before it is moved into place, so a
    refused annex leaves neither a partial file nor a finding behind.
    """
    evidence = tuple(documents)
    entries = tuple(ledger)
    gate_export(
        workbook,
        build=build,
        ledger=entries,
        documents=evidence,
        pack=pack,
    ).require_exportable()
    source_rows = _source_rows(build, evidence)
    definition_rows = _definition_rows(registry, _cited_metrics(build))
    document = _document_xml(build, source_rows, definition_rows, registry)
    with staged_export(out) as temporary:
        _write_package(temporary, document)
    return out


def _tables(root: ElementTree.Element) -> tuple[tuple[tuple[str, ...], ...], ...]:
    tables: list[tuple[tuple[str, ...], ...]] = []
    for table in root.findall(f".//{{{_W}}}tbl"):
        rows: list[tuple[str, ...]] = []
        for row in table.findall(f"{{{_W}}}tr"):
            cells = tuple(
                "".join(text.text or "" for text in cell.findall(f".//{{{_W}}}t"))
                for cell in row.findall(f"{{{_W}}}tc")
            )
            rows.append(cells)
        tables.append(tuple(rows))
    return tuple(tables)


def verify_annex(
    annex: Path,
    build: PageBuild,
    *,
    documents: Iterable[EvidenceDocument],
    registry: MetricRegistry,
) -> tuple[str, ...]:
    """Read the package back and return every discrepancy.

    The check reads the emitted XML, not the in-memory strings: headings, source
    rows, definitions and the absence of placeholder text are all asserted from
    the file on disk.
    """
    problems: list[str] = []
    try:
        with ZipFile(annex) as archive:
            names = set(archive.namelist())
            missing = [name for name in _REQUIRED_PARTS if name not in names]
            if missing:
                return (f"missing package parts: {', '.join(missing)}",)
            try:
                root = ElementTree.fromstring(archive.read("word/document.xml"))
            except ElementTree.ParseError as error:
                return (f"word/document.xml does not parse: {error}",)
            try:
                ElementTree.fromstring(archive.read("word/styles.xml"))
            except ElementTree.ParseError as error:
                return (f"word/styles.xml does not parse: {error}",)
    except (OSError, ValueError) as error:
        return (f"the annex cannot be read: {error}",)

    texts = [node.text or "" for node in root.iter(f"{{{_W}}}t")]
    joined = "\n".join(texts)
    for heading in (ANNEX_TITLE, SOURCE_HEADING, METHOD_HEADING, DEFINITIONS_HEADING):
        if heading not in texts:
            problems.append(f"missing heading: {heading}")
    if build.entity_name not in joined:
        problems.append(f"the annex does not name {build.entity_name}")
    for marker in _PLACEHOLDERS:
        if marker in joined.casefold():
            problems.append(f"placeholder text remains: {marker!r}")

    tables = _tables(root)
    source_tables = [table for table in tables if table and table[0] == SOURCE_HEADERS]
    if len(source_tables) != 1:
        problems.append(f"{len(source_tables)} source tables; expected 1")
    else:
        try:
            expected_sources = _source_rows(build, tuple(documents))
        except AnnexError as error:
            problems.append(f"source list: {error}")
        else:
            if source_tables[0][1:] != expected_sources:
                problems.append("the source table does not list every cited document")

    definition_tables = [table for table in tables if table and table[0] == DEFINITION_HEADERS]
    if len(definition_tables) != 1:
        problems.append(f"{len(definition_tables)} definition tables; expected 1")
    else:
        try:
            expected_definitions = _definition_rows(registry, _cited_metrics(build))
        except AnnexError as error:
            problems.append(f"definitions: {error}")
        else:
            if definition_tables[0][1:] != expected_definitions:
                problems.append("the definitions table does not match the registry")
    return tuple(problems)

# Annex page automation
ANNEX_PAGE_START = 1
