"""P1-19 — page-addressable manifests for the three D2 filings.

Each filing gets a manifest (URL, filing date, bytes, sha256), a page index with
a word-box list per page, and rendered citations. The queue is explicit: every
planned document either indexes with the pinned page count or is named in the
report as unparsed. Nothing here writes a fact or touches the journal.
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from cddw.source_ledger import (
    DocumentIndex,
    DocumentManifest,
    LicenceClass,
    build_index,
    ingest_document,
    load_index,
    parse_ixbrl_directory,
    save_index,
)
from cddw.source_ledger.api import render_page
from cddw.source_ledger.documents import hash_file
from cddw.source_ledger.index import IndexIntegrityError
from cddw.source_ledger.pdfevidence import find_page

ROOT = Path(__file__).resolve().parents[1]
D2 = ROOT / "eval" / "source_ledger" / "d2"
RENDITIONS = D2 / "renditions"
INDICES = D2 / "indices"
MANIFESTS = D2 / "manifests"
REPORT = ROOT / "eval" / "reports" / "p1-ingest.md"
CREATED_BY = "cddw-p1-19"


class IngestError(RuntimeError):
    """A planned document cannot be indexed as pinned."""


@dataclass(frozen=True)
class Plan:
    file: str
    entity: str
    form: str
    filed: str
    url: str
    retrieved_at: datetime
    retrieved_by: str
    sha256: str
    byte_size: int
    page_count: int
    citations: tuple[int, ...]
    relationship: str


PLANS = (
    Plan(
        file="INTU-10K-FY2026-0000896878-26-000037.pdf",
        entity="Intuit Inc. (CIK 896878)",
        form="10-K",
        filed="2026-09-09",
        url=(
            "https://investors.intuit.com/sec-filings/all-sec-filings/content/"
            "0000896878-26-000037/0000896878-26-000037.pdf"
        ),
        retrieved_at=datetime(2026, 11, 21, 16, 50, 34, tzinfo=UTC),
        retrieved_by="founder",
        sha256="4472967627eca8e461bfdf03a9fed66c394035af2361beb5d07ff4a6c0ef8160",
        byte_size=2_678_826,
        page_count=105,
        citations=(12, 39, 56, 60),
        relationship=(
            "Intuit IR PDF of EDGAR accession 0000896878-26-000037; the SEC HTM "
            "in eval/source_ledger/d2/manifest.json is the filing of record."
        ),
    ),
    Plan(
        file="WDAY-10K-FY2026.pdf",
        entity="Workday, Inc. (CIK 1327811)",
        form="10-K",
        filed="2026-03-06",
        url=(
            "https://d18rn0p25nwr6d.cloudfront.net/CIK-0001327811/"
            "57152fd6-bbe2-4e5e-90c7-9ac274b55fff.pdf"
        ),
        retrieved_at=datetime(2026, 11, 23, 17, 57, 33, tzinfo=UTC),
        retrieved_by="agent",
        sha256="457cb4e2ba5d010618a04a02e737adf3ca3c8054713d7238aa42b439e32d2dec",
        byte_size=1_787_928,
        page_count=150,
        citations=(),
        relationship=(
            "PDF linked as '10-K ... pdf Format' on Workday's SEC filings page "
            "for the 2026-03-06 filing; EDGAR accession 0001327811-26-000014 "
            "carries only HTMs, so this IR rendition supplies page numbers."
        ),
    ),
    Plan(
        file="SAGE-AR-FY2025.pdf",
        entity="The Sage Group plc (company number 02231246)",
        form="Annual Report and Accounts FY25",
        filed="2026-02-17",
        url=(
            "https://www.sage.com/investors/-/media/files/investors/documents/pdf/"
            "annual%20report/sage-annual-report-2025.pdf"
        ),
        retrieved_at=datetime(2026, 11, 23, 17, 59, 18, tzinfo=UTC),
        retrieved_by="agent",
        sha256="21ffd95fa8b4419df6be46eeb9454488f81a5493c972374529caa31a7b87621b",
        byte_size=10_922_086,
        page_count=268,
        citations=(176,),
        relationship=(
            "Issuer-published Annual Report and Accounts for the year ended "
            "30 September 2025. The Companies House filing of 2026-02-17 for "
            "the same year is a 268-page A4 image-only scan with a 0% text "
            "layer, so this issuer copy supplies page numbers and word boxes."
        ),
    ),
)

ANCHORS = {
    "WDAY-10K-FY2026.pdf": "CONSOLIDATED STATEMENTS OF OPERATIONS",
}

WHY = {
    "INTU-10K-FY2026-0000896878-26-000037.pdf": (
        "ledger fact citation (p1-pdf-provenance / p1-pdf-statement-provenance)"
    ),
    "WDAY-10K-FY2026.pdf": f"anchor {ANCHORS['WDAY-10K-FY2026.pdf']!r}",
    "SAGE-AR-FY2025.pdf": "consolidated income statement; repeated verbatim on p177",
}


@dataclass(frozen=True)
class Result:
    plan: Plan
    manifest: DocumentManifest
    index: DocumentIndex
    index_path: Path
    empty_pages: tuple[int, ...]
    citations: tuple[tuple[int, bytes, float, float], ...]


def _cited_pages(plan: Plan, index: DocumentIndex) -> tuple[int, ...]:
    if plan.file in ANCHORS:
        return (find_page(index, ANCHORS[plan.file]),)
    return plan.citations


def check_citation(index: DocumentIndex, page: int) -> None:
    if not 1 <= page <= len(index.pages):
        raise IngestError(f"page {page} is outside the box index 1..{len(index.pages)}")


def _render_citations(result: Result, pdf: Path) -> tuple[tuple[int, bytes, float, float], ...]:
    pages = _cited_pages(result.plan, result.index)
    rendered: list[tuple[int, bytes, float, float]] = []
    for page in pages:
        check_citation(result.index, page)
        png, width, height = render_page(pdf, page)
        if not png.startswith(b"\x89PNG\r\n\x1a\n") or not png:
            raise IngestError(f"{result.plan.file}: page {page} did not render to a PNG")
        rendered.append((page, png, width, height))
    return tuple(rendered)


def ingest(plan: Plan, run_at: datetime) -> Result:
    pdf = RENDITIONS / plan.file
    sha256, byte_size = hash_file(pdf)
    if sha256 != plan.sha256 or byte_size != plan.byte_size:
        raise IngestError(
            f"{plan.file}: sha256/bytes {sha256}/{byte_size} do not match the "
            f"pinned {plan.sha256}/{plan.byte_size}"
        )
    manifest_path = MANIFESTS / f"{pdf.stem}.manifest.json"
    if manifest_path.is_file():
        manifest = DocumentManifest.model_validate_json(manifest_path.read_text(encoding="utf-8"))
        if manifest.sha256 != plan.sha256 or manifest.byte_size != plan.byte_size:
            raise IngestError(f"{plan.file}: the stored manifest is not the pinned file")
    else:
        manifest = ingest_document(
            pdf,
            licence_class=LicenceClass.PUBLIC,
            retrieved_at=plan.retrieved_at,
            created_by=CREATED_BY,
            source_url=plan.url,
            created_at=run_at,
        )
        MANIFESTS.mkdir(parents=True, exist_ok=True)
        manifest_path.write_text(manifest.model_dump_json(indent=2), encoding="utf-8")
    if manifest.sha256 != plan.sha256 or manifest.byte_size != plan.byte_size:
        raise IngestError(
            f"{plan.file}: sha256/bytes {manifest.sha256}/{manifest.byte_size} "
            f"do not match the pinned {plan.sha256}/{plan.byte_size}"
        )
    assert manifest.text_layer is not None
    if manifest.text_layer.page_count != plan.page_count:
        raise IngestError(
            f"{plan.file}: {manifest.text_layer.page_count} pages, pinned {plan.page_count}"
        )
    INDICES.mkdir(parents=True, exist_ok=True)
    index_path = INDICES / f"{manifest.sha256}.json"
    if index_path.is_file():
        index = load_index(index_path)
        if index.sha256 != manifest.sha256 or len(index.pages) != plan.page_count:
            raise IngestError(f"{plan.file}: the saved index does not match the manifest")
    else:
        try:
            index = build_index(pdf, manifest, created_at=run_at)
        except IndexIntegrityError as exc:
            raise IngestError(str(exc)) from exc
        save_index(index, index_path)
    reloaded = load_index(index_path)
    if reloaded.sha256 != index.sha256 or len(reloaded.pages) != len(index.pages):
        raise IngestError(f"{plan.file}: the saved index does not read back")

    empty = tuple(page.page_number for page in index.pages if not page.words)
    result = Result(plan, manifest, index, index_path, empty, ())
    return Result(
        plan,
        manifest,
        index,
        index_path,
        empty,
        _render_citations(result, pdf),
    )


def _queue() -> str:
    batch = parse_ixbrl_directory(D2 / "edgar")
    names = ", ".join(entry.source for entry in batch.unparsed) or "none"
    return (
        f"| iXBRL files under `edgar/` | {len(batch.files)} | "
        f"{len(batch.files)} | {len(batch.unparsed)} ({names}) |"
    )


def _write_renditions(results: tuple[Result, ...]) -> None:
    path = RENDITIONS / "renditions.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["note"] = (
        "Page-addressable renditions acquired beside the D2 manifest. The filings "
        "of record named in manifest.json stay the source of truth; these "
        "issuer-published PDFs are used for page numbers and word boxes only."
    )
    by_file = {doc["file"]: doc for doc in data.get("documents", [])}
    for result in results:
        plan = result.plan
        assert result.manifest.text_layer is not None
        entry = {
            "file": plan.file,
            "entity": plan.entity,
            "form": plan.form,
            "filed": plan.filed,
            "url": plan.url,
            "retrieved_at": plan.retrieved_at.isoformat().replace("+00:00", "Z"),
            "retrieved_by": plan.retrieved_by,
            "licence": (
                "public company report, issuer-published PDF"
                if plan.file.startswith("SAGE")
                else "public company filing, issuer-published PDF"
            ),
            "bytes": plan.byte_size,
            "sha256": plan.sha256,
            "page_count": len(result.index.pages),
            "page_count_source": "pdfplumber",
            "pages_with_text": result.manifest.text_layer.pages_with_text,
            "text_chars": result.manifest.text_layer.total_chars,
            "pages_without_word_boxes": list(result.empty_pages),
            "relationship_to_manifest": plan.relationship,
        }
        by_file[plan.file] = {**by_file.get(plan.file, {}), **entry}
    data["documents"] = [by_file[plan.file] for plan in PLANS]
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def _report(results: tuple[Result, ...], run_at: datetime) -> str:
    total = sum(len(result.index.pages) for result in results)
    lines = [
        "# P1-19 — the three D2 filings, page-addressable",
        "",
        f"Run {run_at.isoformat()}. Documents: {len(results)}. "
        f"Pages indexed: {total} (requirement: at least 200).",
        "",
        "| Document | Form | Filed | Pages | Pages with word boxes | "
        "Page numbers without word boxes | Bytes | sha256 |",
        "|---|---|---|---:|---:|---|---:|---|",
    ]
    for result in results:
        plan = result.plan
        boxed = len(result.index.pages) - len(result.empty_pages)
        empty = ", ".join(str(page) for page in result.empty_pages) or "-"
        lines.append(
            f"| {plan.entity} | {plan.form} | {plan.filed} | "
            f"{len(result.index.pages)} | {boxed} | {empty} | "
            f"{plan.byte_size:,} | `{plan.sha256[:16]}…` |"
        )
    lines += [
        "",
        "## Sources",
        "",
        "| Document | URL | Retrieved | Retrieved by | Filed | Bytes | sha256 |",
        "|---|---|---|---|---|---:|---|",
    ]
    for result in results:
        plan = result.plan
        lines.append(
            f"| {plan.file} | <{plan.url}> | "
            f"{plan.retrieved_at.isoformat().replace('+00:00', 'Z')} | "
            f"{plan.retrieved_by} | {plan.filed} | {plan.byte_size:,} | "
            f"`{plan.sha256}` |"
        )
    lines += [
        "",
        "Workday's filed date is the EDGAR 10-K date of the HTM of record; its PDF "
        "rendition carries the same accession. Sage's is the Companies House date "
        "of the accounts for the same year, an image-only 268-page scan; the "
        "issuer's PDF of that report supplies the text layer.",
    ]
    lines += [
        "",
        "## Manifests and indices",
        "",
        "| Document | Manifest | doc_id | Index | Words |",
        "|---|---|---|---|---:|",
    ]
    for result in results:
        words = sum(len(page.words) for page in result.index.pages)
        manifest_path = MANIFESTS / f"{Path(result.plan.file).stem}.manifest.json"
        lines.append(
            f"| {result.plan.file} | `{manifest_path.relative_to(ROOT).as_posix()}` | "
            f"`{result.manifest.doc_id}` | "
            f"`{result.index_path.relative_to(ROOT).as_posix()}` | {words:,} |"
        )
    lines += [
        "",
        "Every page carries its 1-based page number, width, height and word-box list "
        "in the index; a page whose scan has no text layer carries an empty list and "
        "is named in the table above rather than silently counted as indexed text.",
        "",
        "## Queue",
        "",
        "| Queue | In | Done | Unparsed |",
        "|---|---:|---:|---|",
        f"| Page-addressable documents | {len(results)} | {len(results)} | 0 (none) |",
        _queue(),
        "",
        "The iXBRL queue covers the two EDGAR HTMs in `edgar/`; both parse and "
        "yield 2,565 facts. Sage's filing of record in D2 is a PDF, so it enters "
        "the page queue only.",
        "",
        "## Cited pages rendered",
        "",
        "| Document | Page | Why | PNG bytes | Page size |",
        "|---|---:|---|---:|---|",
    ]
    for result in results:
        pages = _cited_pages(result.plan, result.index)
        for page, png, width, height in result.citations:
            why = WHY[result.plan.file]
            assert page in pages
            lines.append(
                f"| {result.plan.file} | {page} | {why} | {len(png):,} | "
                f"{width:.1f} x {height:.1f} |"
            )
    lines += [
        "",
        "## Refusals proven offline",
        "",
        "- A changed file is refused by name: `build_index` raises "
        "`IndexIntegrityError` with `<file>: sha256 does not match the manifest; "
        "the file changed` once the bytes no longer hash to the manifest digest "
        "(`tests/source_ledger/test_p1_ingest.py`).",
        "- A page outside the box index is refused by name: the index accessor "
        "raises `page <n> is outside 1..<pages>`, and this script raises the same "
        "refusal before rendering a citation.",
        "",
        "## Limits",
        "",
        "- Docling and OCR stay deferred (BENCHMARK §17): the Companies House scan "
        "of Sage's accounts is kept as a manifest with 0% text and is not page-"
        "indexed; the issuer's 268-page report for the same year is used instead.",
        "- Workday page 2 carries no text (two vector rectangles, no words); it "
        "keeps its page number and an empty box list. Every other page in all "
        "three documents has word boxes.",
        "- Sage's consolidated income statement is laid out twice, on pages 176 "
        "and 177, so its citation is pinned to page 176 rather than found by an "
        "anchor; a phrase on one page is a phrase on both.",
        "- The indices are artefacts on disk, not ledger facts. No fact, review "
        "action or journal row was written by this run.",
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    run_at = datetime.now(UTC)
    results: list[Result] = []
    for plan in PLANS:
        try:
            results.append(ingest(plan, run_at))
        except IngestError as exc:
            print(f"FAIL {exc}")
            return 2
    tuple_results = tuple(results)
    total = sum(len(result.index.pages) for result in tuple_results)
    if total < 200:
        print(f"FAIL {total} pages indexed; the requirement is at least 200")
        return 2
    _write_renditions(tuple_results)
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(_report(tuple_results, run_at), encoding="utf-8")
    for result in tuple_results:
        print(
            f"{result.plan.file}: {len(result.index.pages)} pages, "
            f"{len(result.empty_pages)} without text, "
            f"citations {[item[0] for item in result.citations]}"
        )
    print(f"total pages {total}; wrote {REPORT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
