"""P4-19/P4-20 — one engagement's pack and its gated workbook, built from the ledger.

``build_run(company)`` reads the live fact table for one demo engagement,
builds its :class:`MarketPack`, renders the workbook and runs the export gate.
It returns the approved facts, the pack, the workbook bytes and the gate
result; nothing is written to the fact table, the action table or the journal.

Intuit and Workday take the full page path (``page_build_from_ledger``,
``build_pack``, ``render_page``, ``verify_page``, ``gate_export``); Sage takes
the partial path because its ledger stores no revenue fact.  The EDGAR loader
and the Sage rendition loader live here so scripts and the deck builder share
one copy of the ingestion code.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from uuid import NAMESPACE_URL, UUID, uuid5

from openpyxl.worksheet.worksheet import Worksheet

from ..analysis.entities import cik_entity_id
from ..analysis.registry import MetricRegistry
from ..analysis.seed import default_registry
from ..report_composer.charts import attach_charts
from ..report_composer.export_gate import EvidenceDocument, gate_export
from ..report_composer.sheet_page import render_page, render_partial, verify_page
from ..source_ledger.documents import (
    DocumentManifest,
    LicenceClass,
    hash_file,
    ingest_document,
)
from ..source_ledger.enums import Basis
from ..source_ledger.index import DocumentIndex, load_index
from ..source_ledger.models import Fact
from ..source_ledger.pgstore import PgFactStore
from .one_page import (
    LEDGER_SINGLES,
    PageBuild,
    PageError,
    SingleSelection,
    build_page,
    page_build_from_ledger,
)
from .pack import MarketPack, build_pack
from .partial import (
    PartialBuild,
    PartialPackError,
    build_partial_pack,
    partial_build_from_ledger,
)

ROOT = Path(__file__).resolve().parents[3]
OUT_DIR = ROOT / "eval" / "reports"
D2_MANIFEST = ROOT / "eval" / "source_ledger" / "d2" / "manifest.json"
D2 = ROOT / "eval" / "source_ledger" / "d2"
RENDITIONS = D2 / "renditions"
MANIFESTS = D2 / "manifests"
INDICES = D2 / "indices"

SAGE_ENGAGEMENT = uuid5(NAMESPACE_URL, "cddw:demo:engagement:sage-fy2025")
SAGE_PDF = "SAGE-AR-FY2025.pdf"
SAGE_ENTITY = "The Sage Group plc"
NO_REVENUE = "no revenue section: the ledger stores no revenue fact for this engagement"

TENTH_FACT = SingleSelection(
    metric_id="capex",
    label="Capital expenditure",
    concept="PaymentsToAcquirePropertyPlantAndEquipment",
    period_end=date(2026, 7, 31),
)


class MarketPackError(RuntimeError):
    """A company's ledger cannot supply its pack."""


@dataclass(frozen=True)
class EdgarCompany:
    """One D2 company and the page it gets: display name and extra facts."""

    company: str
    entity_name: str
    created_by: str
    singles: tuple[SingleSelection, ...]


COMPANIES: dict[str, EdgarCompany] = {
    "INTUIT": EdgarCompany(
        company="INTUIT",
        entity_name="Intuit Inc.",
        created_by="agent:intuit-one-page",
        singles=(TENTH_FACT,),
    ),
    "WORKDAY": EdgarCompany(
        company="WORKDAY",
        entity_name="Workday, Inc.",
        created_by="agent:workday-profile",
        singles=(),
    ),
    "VEEVA": EdgarCompany(
        company="VEEVA",
        entity_name="Veeva Systems Inc.",
        created_by="agent:p4-16-peers",
        singles=(),
    ),
    "TYLER": EdgarCompany(
        company="TYLER",
        entity_name="Tyler Technologies, Inc.",
        created_by="agent:p4-16-peers",
        singles=(),
    ),
}


@dataclass(frozen=True)
class EdgarSource:
    entry: dict[str, object]
    filing: Path
    manifest: DocumentManifest
    registry: MetricRegistry
    client_id: UUID
    engagement_id: UUID
    entity_id: UUID
    entity_name: str
    source_note: str
    build: PageBuild


@dataclass
class CompanyRun:
    slug: str
    name: str
    kind: str
    workbook: Path
    ledger_rows: int
    facts_cited: int
    sections: tuple[str, ...]
    statements: int
    gate_defects: tuple[str, ...]
    verify_problems: tuple[str, ...]
    charts: tuple[str, ...] = field(default_factory=tuple)
    error: str | None = None
    workbook_bytes: bytes | None = None
    facts: tuple[Fact, ...] = ()
    pack: MarketPack | None = None
    documents: tuple[DocumentManifest, ...] = ()

    @property
    def passed(self) -> bool:
        return self.error is None and not self.gate_defects and not self.verify_problems


def relative_to_root(path: Path) -> str:
    return str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else str(path)


def facts_digest(facts: tuple[Fact, ...]) -> str:
    lines = sorted(f"{fact.fact_id}|{fact.value}" for fact in facts)
    return hashlib.sha256("\n".join(lines).encode()).hexdigest()


def demo_ids(entry: dict[str, object]) -> tuple[UUID, UUID, UUID]:
    client = uuid5(NAMESPACE_URL, "cddw:demo:client:integrals")
    # Intuit's engagement string predates this loader and must not move.
    slug = str(entry["company"]).lower()
    engagement = uuid5(NAMESPACE_URL, f"cddw:demo:engagement:{slug}-fy2026")
    cik = entry["cik"]
    if isinstance(cik, bool) or not isinstance(cik, (int, str)):
        raise PageError(f"manifest CIK {cik!r} is not a CIK")
    entity = cik_entity_id(cik)
    return client, engagement, entity


def load_edgar(
    company: str,
    d2_manifest: Path = D2_MANIFEST,
    *,
    created_at: datetime | None = None,
) -> EdgarSource:
    """Ingest one D2 EDGAR filing and build its one-page facts.

    ``created_at`` pins the facts' recorded instant; by default it is the wall
    clock, which keeps the committed page artefacts unchanged.
    """
    config = COMPANIES.get(company)
    if config is None:
        raise PageError(f"{company}: no D2 page is configured for this company")
    d2 = json.loads(d2_manifest.read_text(encoding="utf-8"))
    entry = next((item for item in d2["edgar"] if item["company"] == company), None)
    if entry is None:
        raise PageError(f"{company}: the D2 manifest has no such company")
    filing = d2_manifest.parent / str(entry["file"])
    manifest = ingest_document(
        filing,
        licence_class=LicenceClass.PUBLIC,
        retrieved_at=datetime.fromisoformat(str(entry.get("retrieved_at", d2["retrieved_at"]))),
        created_by=config.created_by,
        source_url=str(entry["url"]),
    )
    if manifest.sha256 != entry["sha256"]:
        raise PageError(f"{filing.name}: the file changed since D2 was recorded")

    registry = default_registry(published_at=datetime(2026, 11, 21, tzinfo=UTC))
    client_id, engagement_id, entity_id = demo_ids(entry)
    note = (
        f"Source: {entry['entity_name']} Form {entry['form']}, filed {entry['filing_date']}, "
        f"SEC accession {entry['accession']}. {entry['url']}"
    )
    build = build_page(
        filing=filing,
        entity_name=config.entity_name,
        manifest=manifest,
        client_id=client_id,
        engagement_id=engagement_id,
        entity_id=entity_id,
        registry_version=registry.version,
        created_at=created_at or datetime.now(UTC),
        created_by=config.created_by,
        source_note=note,
        singles=config.singles,
    )
    return EdgarSource(
        entry=entry,
        filing=filing,
        manifest=manifest,
        registry=registry,
        client_id=client_id,
        engagement_id=engagement_id,
        entity_id=entity_id,
        entity_name=config.entity_name,
        source_note=note,
        build=build,
    )


def load_intuit(
    d2_manifest: Path = D2_MANIFEST, *, created_at: datetime | None = None
) -> EdgarSource:
    return load_edgar("INTUIT", d2_manifest, created_at=created_at)


def _tmp(path: Path) -> Path:
    return path.with_name(f"{path.stem}.build{path.suffix}")


def _full(
    *,
    slug: str,
    source: EdgarSource,
    rows: tuple[Fact, ...],
    singles: tuple[tuple[str, str, str], ...],
) -> CompanyRun:
    out = OUT_DIR / f"market-pack-{slug}.xlsx"
    page_rows = tuple(fact for fact in rows if fact.source_doc_id == source.manifest.doc_id)
    try:
        build: PageBuild = page_build_from_ledger(
            page_rows,
            engagement_id=source.engagement_id,
            doc_id=source.manifest.doc_id,
            manifest=source.manifest,
            source_note=source.source_note,
            entity_name=source.entity_name,
            basis=Basis.REPORTED,
            filing=source.filing,
            singles=singles,
        )
    except PageError as error:
        return CompanyRun(
            slug=slug,
            name=source.entity_name,
            kind="full",
            workbook=out,
            ledger_rows=len(rows),
            facts_cited=0,
            sections=(),
            statements=0,
            gate_defects=(),
            verify_problems=(),
            error=str(error),
            documents=(source.manifest,),
        )
    pack = build_pack(build)
    charts: list[str] = []

    def attach(sheet: Worksheet) -> None:
        charts.extend(attach_charts(sheet, build, source.registry))

    temporary = _tmp(out)
    render_page(build, temporary, pack=pack, after_write=attach)
    problems = verify_page(temporary, build, pack=pack)
    gate = gate_export(
        temporary,
        build=build,
        ledger=build.facts,
        documents=(EvidenceDocument(manifest=source.manifest, path=source.filing),),
        pack=pack,
    )
    run = CompanyRun(
        slug=slug,
        name=source.entity_name,
        kind="full",
        workbook=out,
        ledger_rows=len(rows),
        facts_cited=len(build.facts),
        sections=tuple(section.title for section in pack.sections),
        statements=len(pack.statements),
        gate_defects=tuple(
            f"{defect.code.value} {defect.where}: {defect.detail}" for defect in gate.defects
        ),
        verify_problems=tuple(problems),
        charts=tuple(charts),
        facts=tuple(build.facts),
        pack=pack,
        documents=(source.manifest,),
    )
    if run.passed:
        temporary.replace(out)
        run.workbook_bytes = out.read_bytes()
    else:
        temporary.unlink(missing_ok=True)
        out.unlink(missing_ok=True)
    return run


def _sage_source() -> tuple[Path, DocumentManifest, DocumentIndex]:
    path = RENDITIONS / SAGE_PDF
    manifest_path = MANIFESTS / f"{path.stem}.manifest.json"
    if not path.is_file() or not manifest_path.is_file():
        raise MarketPackError(f"{SAGE_PDF}: the rendition or its manifest is missing")
    manifest = DocumentManifest.model_validate_json(manifest_path.read_text(encoding="utf-8"))
    sha256, byte_size = hash_file(path)
    if sha256 != manifest.sha256 or byte_size != manifest.byte_size:
        raise MarketPackError(f"{SAGE_PDF}: the file changed since its manifest was recorded")
    index_path = INDICES / f"{manifest.sha256}.json"
    if not index_path.is_file():
        raise MarketPackError(f"{SAGE_PDF}: no saved index at {index_path.name}")
    index = load_index(index_path)
    if index.sha256 != manifest.sha256 or index.doc_id != manifest.doc_id:
        raise MarketPackError(f"{SAGE_PDF}: the index is not the manifest's document")
    if manifest.text_layer is None or index.page_count != manifest.text_layer.page_count:
        raise MarketPackError(f"{SAGE_PDF}: the index page count is not the manifest's")
    return path, manifest, index


def _partial(*, rows: tuple[Fact, ...]) -> CompanyRun:
    out = OUT_DIR / "market-pack-sage.xlsx"
    path, manifest, index = _sage_source()
    note = (
        "Source: The Sage Group plc, Annual Report and Accounts FY25, company number "
        f"02231246. {manifest.source_url}"
    )
    try:
        build: PartialBuild = partial_build_from_ledger(
            rows,
            engagement_id=SAGE_ENGAGEMENT,
            manifest=manifest,
            source_note=note,
            entity_name=SAGE_ENTITY,
            basis=Basis.REPORTED,
            filing=path,
        )
    except PartialPackError as error:
        return CompanyRun(
            slug="sage",
            name=SAGE_ENTITY,
            kind="partial",
            workbook=out,
            ledger_rows=len(rows),
            facts_cited=0,
            sections=(),
            statements=0,
            gate_defects=(),
            verify_problems=(),
            error=str(error),
            documents=(manifest,),
        )
    pack = build_partial_pack(build)
    temporary = _tmp(out)
    render_partial(build, temporary, pack=pack)
    problems = verify_page(temporary, build, pack=pack, index=index)
    gate = gate_export(
        temporary,
        build=build,
        ledger=build.facts,
        documents=(EvidenceDocument(manifest=manifest, path=path, index=index),),
        pack=pack,
    )
    run = CompanyRun(
        slug="sage",
        name=SAGE_ENTITY,
        kind="partial",
        workbook=out,
        ledger_rows=len(rows),
        facts_cited=len(build.facts),
        sections=tuple(section.title for section in pack.sections),
        statements=len(pack.statements),
        gate_defects=tuple(
            f"{defect.code.value} {defect.where}: {defect.detail}" for defect in gate.defects
        ),
        verify_problems=tuple(problems),
        facts=tuple(build.facts),
        pack=pack,
        documents=(manifest,),
    )
    if run.passed:
        temporary.replace(out)
        run.workbook_bytes = out.read_bytes()
    else:
        temporary.unlink(missing_ok=True)
        out.unlink(missing_ok=True)
    return run


def build_run(company: str) -> CompanyRun:
    """Build one engagement's pack and gated workbook from the live ledger.

    The returned run carries the approved facts, the :class:`MarketPack` and
    the workbook bytes when the gate passes.  A refusal carries the reason and
    leaves no workbook on disk.
    """
    name = company.strip().upper()
    store = PgFactStore()
    if name == "SAGE":
        return _partial(rows=store.for_engagement(SAGE_ENGAGEMENT))
    if name not in COMPANIES:
        raise MarketPackError(f"unknown_company: {company!r} is not a demo engagement")
    source = load_edgar(name)
    rows = store.for_engagement(source.engagement_id)
    singles = LEDGER_SINGLES if name == "INTUIT" else ()
    return _full(slug=name.lower(), source=source, rows=rows, singles=singles)
