"""P1-22 — the Phase 1 report: M1 provenance, M2 quote-on-page, M3 bbox.

Reads every stored fact from the live ledger, measures the three benchmark
numbers against the saved page indices, and writes ``eval/reports/p1.md``.
M1 counts an XBRL fact as complete when it carries a document, a locator and
``verified_locator_resolves``, because an iXBRL fact has no page; M2 and M3
apply to page-derived facts only and say so. Any metric below its floor, or a
fact count below the phase's recorded count, exits non-zero after the report is
written.

This script writes no fact, action or journal row.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from uuid import NAMESPACE_URL, UUID, uuid5

from cddw.source_ledger.contract import PUBLISHED_STATUSES
from cddw.source_ledger.documents import doc_id_for
from cddw.source_ledger.enums import ExtractionMethod
from cddw.source_ledger.index import DocumentIndex, load_index
from cddw.source_ledger.models import Fact
from cddw.source_ledger.pgstore import PgFactStore
from cddw.source_ledger.verify import verify_fact

ROOT = Path(__file__).resolve().parents[1]
D2 = ROOT / "eval" / "source_ledger" / "d2"
INDICES = D2 / "indices"
RENDITIONS = D2 / "renditions" / "renditions.json"
D2_MANIFEST = D2 / "manifest.json"
OUT = ROOT / "eval" / "reports" / "p1.md"

EXPECTED_APPROVED = 50
EXPECTED_PAGE = 31
EXPECTED_XBRL = 19
FLOOR = Decimal("1.0")

COMPANIES = {
    uuid5(NAMESPACE_URL, "cddw:demo:engagement:intuit-fy2026"): "Intuit",
    uuid5(NAMESPACE_URL, "cddw:demo:engagement:workday-fy2026"): "Workday",
    uuid5(NAMESPACE_URL, "cddw:demo:engagement:sage-fy2025"): "Sage",
}


@dataclass(frozen=True)
class Metric:
    code: str
    measure: str
    numerator: int
    denominator: int
    target: str

    @property
    def rate(self) -> Decimal | None:
        if self.denominator == 0:
            return None
        return Decimal(self.numerator) / Decimal(self.denominator)

    @property
    def passed(self) -> bool:
        return self.rate is not None and self.rate >= FLOOR

    def rate_text(self) -> str:
        rate = self.rate
        return "n/a" if rate is None else f"{rate * 100:.2f}%"


@dataclass(frozen=True)
class Failure:
    fact_id: UUID
    document: str
    page: int
    check: str
    detail: str


@dataclass(frozen=True)
class Defect:
    code: str
    defect: str
    evidence: str
    owner: str
    status: str
    effect: str


@dataclass(frozen=True)
class PhaseReport:
    approved_total: int
    page_total: int
    xbrl_total: int
    m1: Metric
    m2: Metric
    m3: Metric
    failures: tuple[Failure, ...]
    by_document: tuple[tuple[str, str, int, int], ...]


DEFECTS = (
    Defect(
        code="P1-D01",
        defect="Workday PDF p2 has no text layer: two vector rectangles and no words.",
        evidence=(
            "`renditions.json` lists `pages_without_word_boxes: [2]`; "
            "the saved index page 2 has empty text."
        ),
        owner="T1 extraction (build)",
        status="Accepted",
        effect=(
            "No fact cites p2. The page stays in the index for paging but cannot carry "
            "evidence; the golden set pins its empty text."
        ),
    ),
    Defect(
        code="P1-D02",
        defect=(
            "Sage's Companies House filing of record is a 268-page, 0%-text-layer image-only scan."
        ),
        evidence=(
            "`02231246-AA-2026-02-17.manifest.json` records `pages_with_text: 0`; "
            "OCR is blocked on D1."
        ),
        owner="Founder (Companies House API key); T1 ingestion",
        status="Open",
        effect=(
            "The issuer Annual Report FY25 supplies the nine Sage facts. "
            "The UK tagged-document leg still needs the API key or OCR."
        ),
    ),
    Defect(
        code="P1-D03",
        defect=(
            "Sage prints income tax in brackets; `net income = pretax - tax` "
            "adds the tax instead of subtracting it."
        ),
        evidence=(
            "The first reconciliation refused: rows summed to 599,000,000 "
            "against a stated 369,000,000."
        ),
        owner="T1 page parser (build)",
        status="Fixed",
        effect=(
            "The parser stores the signed cell and reconciles `pretax + tax`; "
            "all 17 new table facts close at difference 0."
        ),
    ),
    Defect(
        code="P1-D04",
        defect="Intuit's page evidence is the issuer IR PDF, not the SEC HTM filing of record.",
        evidence=(
            "`renditions.json`: Intuit IR PDF of accession 0000896878-26-000037; "
            "the HTM remains the filing of record."
        ),
        owner="Founder (D2 decision); T1 ingestion",
        status="Accepted",
        effect=(
            "Page facts cite the PDF's sha256; the HTM facts keep their own document id. "
            "The two sets corroborate, they are not duplicates."
        ),
    ),
    Defect(
        code="P1-D05",
        defect=(
            "Workday's page evidence is the issuer IR PDF because EDGAR accession "
            "0001327811-26-000014 carries only HTMs."
        ),
        evidence=(
            "`renditions.json`: PDF linked from Workday's SEC-filings page; "
            "the accession has no paginated document."
        ),
        owner="Founder (D2 decision); T1 ingestion",
        status="Accepted",
        effect=(
            "As P1-D04: page facts cite the PDF, tagged facts cite the HTM, "
            "and the figures agree period by period."
        ),
    ),
)


class PhaseReportError(RuntimeError):
    """The phase report cannot be produced."""


def load_indices(directory: Path = INDICES) -> dict[UUID, DocumentIndex]:
    indices: dict[UUID, DocumentIndex] = {}
    for path in sorted(directory.glob("*.json")):
        index = load_index(path)
        indices[index.doc_id] = index
    if not indices:
        raise PhaseReportError(f"no saved page indices under {directory}")
    return indices


def document_labels() -> dict[UUID, str]:
    """One short label per sha256 the facts cite, read from the D2 records."""
    labels: dict[UUID, str] = {}
    for doc in json.loads(RENDITIONS.read_text(encoding="utf-8"))["documents"]:
        labels[doc_id_for(doc["sha256"])] = f"{Path(doc['file']).stem} (issuer PDF)"
    manifest = json.loads(D2_MANIFEST.read_text(encoding="utf-8"))
    for doc in manifest.get("edgar", []):
        labels[doc_id_for(doc["sha256"])] = f"{Path(doc['file']).stem} (10-K iXBRL)"
    return labels


def company(engagement_id: UUID) -> str:
    return COMPANIES.get(engagement_id, f"engagement {str(engagement_id)[:8]}")


def provenance_complete(fact: Fact) -> bool:
    if fact.extraction_method is ExtractionMethod.XBRL:
        return fact.source_locator is not None and fact.verified_locator_resolves is True
    return fact.source_page is not None and fact.quote is not None and fact.quote.strip() != ""


def measure(
    facts: tuple[Fact, ...],
    indices: dict[UUID, DocumentIndex],
    labels: dict[UUID, str] | None = None,
) -> PhaseReport:
    labels = {} if labels is None else labels
    approved = tuple(fact for fact in facts if fact.status in PUBLISHED_STATUSES)
    page_facts = tuple(
        fact for fact in approved if fact.extraction_method is not ExtractionMethod.XBRL
    )
    xbrl_facts = tuple(fact for fact in approved if fact.extraction_method is ExtractionMethod.XBRL)

    complete = sum(1 for fact in approved if provenance_complete(fact))
    quote_ok = 0
    bbox_ok = 0
    failures: list[Failure] = []
    for fact in approved:
        label = labels.get(fact.source_doc_id, f"document {str(fact.source_doc_id)[:8]}")
        if fact.extraction_method is ExtractionMethod.XBRL:
            continue
        page = fact.source_page or 0
        index = indices.get(fact.source_doc_id)
        if index is None:
            failures.append(
                Failure(fact.fact_id, label, page, "index", "no saved index for the document")
            )
            continue
        result = verify_fact(fact, index)
        quote_ok += result.quote_on_page
        bbox_ok += result.bbox_contains
        if not result.quote_on_page:
            failures.append(
                Failure(fact.fact_id, label, page, "quote_on_page", "quote check failed")
            )
        if not result.bbox_contains:
            failures.append(
                Failure(fact.fact_id, label, page, "bbox_contains", "bbox check failed")
            )
        for defect in result.defects:
            failures.append(Failure(fact.fact_id, label, page, defect.check.value, defect.detail))

    by_document_counter: Counter[tuple[str, str, str]] = Counter()
    for fact in page_facts:
        label = labels.get(fact.source_doc_id, f"document {str(fact.source_doc_id)[:8]}")
        by_document_counter[(company(fact.engagement_id), label, "page")] += 1
    for fact in xbrl_facts:
        label = labels.get(fact.source_doc_id, f"document {str(fact.source_doc_id)[:8]}")
        by_document_counter[(company(fact.engagement_id), label, "xbrl")] += 1
    documents: dict[tuple[str, str], list[int]] = {}
    for (entity, label, kind), count in by_document_counter.items():
        row = documents.setdefault((entity, label), [0, 0])
        row[0 if kind == "page" else 1] += count
    by_document = tuple(
        (entity, label, page_count, xbrl_count)
        for (entity, label), (page_count, xbrl_count) in sorted(documents.items())
    )

    return PhaseReport(
        approved_total=len(approved),
        page_total=len(page_facts),
        xbrl_total=len(xbrl_facts),
        m1=Metric(
            "M1",
            "Provenance completeness",
            complete,
            len(approved),
            "100%",
        ),
        m2=Metric("M2", "Quote-on-page pass rate", quote_ok, len(page_facts), "100%"),
        m3=Metric("M3", "Bbox containment", bbox_ok, len(page_facts), "100%"),
        failures=tuple(failures),
        by_document=by_document,
    )


def metric_regressions(report: PhaseReport) -> tuple[str, ...]:
    problems: list[str] = []
    for metric in (report.m1, report.m2, report.m3):
        if metric.rate is None:
            problems.append(f"{metric.code}: the denominator is 0")
        elif metric.rate < FLOOR:
            problems.append(
                f"{metric.code}: {metric.numerator}/{metric.denominator} "
                f"({metric.rate_text()}) is below the floor {FLOOR * 100:.2f}%"
            )
    return tuple(problems)


def count_regressions(report: PhaseReport) -> tuple[str, ...]:
    problems: list[str] = []
    pairs = (
        ("approved facts", report.approved_total, EXPECTED_APPROVED),
        ("page facts", report.page_total, EXPECTED_PAGE),
        ("xbrl facts", report.xbrl_total, EXPECTED_XBRL),
    )
    for name, measured, expected in pairs:
        if measured < expected:
            problems.append(f"{name}: {measured} < {expected}")
    return tuple(problems)


def _cell(text: str) -> str:
    return text.replace("|", r"\|")


def render(report: PhaseReport, problems: tuple[str, ...]) -> str:
    generated = datetime.now(UTC).isoformat()
    lines = [
        "# P1-22 — Phase 1 report: provenance, quote and bbox",
        "",
        f"Generated {generated} by `scripts/p1_phase_report.py`. Source: every row in the live",
        "`cddw_dev` fact table, re-checked against the saved page indices under",
        "`eval/source_ledger/d2/indices/`. The connection URL is not recorded. This run wrote",
        "no fact, action or journal row.",
        "",
        "## M1-M3",
        "",
        "| ID | Measure | Numerator | Denominator | Rate | Target | Result |",
        "|---|---|---:|---:|---:|---:|---|",
    ]
    for metric in (report.m1, report.m2, report.m3):
        result = "PASS" if metric.passed else "FAIL"
        lines.append(
            f"| {metric.code} | {metric.measure} | {metric.numerator} | "
            f"{metric.denominator} | {metric.rate_text()} | {metric.target} | {result} |"
        )
    lines += [
        "",
        "**How each number is counted.**",
        "",
        "- **M1** is approved facts with a source document and their method's evidence ÷ approved",
        "  facts. An XBRL fact has no page, so it counts as complete when it carries a",
        "  `source_locator` and `verified_locator_resolves` is true — the rule the write path",
        "  recorded. It is not dropped from the denominator.",
        "- **M2** and **M3** are code checks on approved page-derived facts. The XBRL facts are",
        "  not applicable to a page check and are excluded from these denominators; they are",
        f"  not counted as passes ({report.xbrl_total} XBRL facts).",
        "- M2 re-verifies each fact's quote at its claimed offsets on the indexed page; M3",
        "  re-verifies that the claimed bbox contains the quote's first and last word boxes.",
        "",
        "## Approved facts by document",
        "",
        "| Company | Document | Page facts | XBRL facts | Total |",
        "|---|---|---:|---:|---:|",
    ]
    for entity, label, page_count, xbrl_count in report.by_document:
        lines.append(
            f"| {entity} | {_cell(label)} | {page_count} | {xbrl_count} | "
            f"{page_count + xbrl_count} |"
        )
    lines.append(
        f"| **Total** | | **{report.page_total}** | **{report.xbrl_total}** | "
        f"**{report.approved_total}** |"
    )

    lines += ["", "## Code-check failures", ""]
    if report.failures:
        lines += [
            "| Fact | Document | Page | Check | Detail |",
            "|---|---|---:|---|---|",
        ]
        for failure in report.failures:
            lines.append(
                f"| `{failure.fact_id}` | {_cell(failure.document)} | {failure.page} | "
                f"{failure.check} | {_cell(failure.detail)} |"
            )
    else:
        lines.append("None. Every page fact passes both checks.")

    if problems:
        lines += ["", "## Regressions", ""]
        lines += [f"- {problem}" for problem in problems]

    lines += [
        "",
        "## Phase-1 defect table",
        "",
        "Every defect found while building the Phase 1 ledger, with its owner and status.",
        "",
        "| ID | Defect | Evidence | Owner | Status | Effect on M1-M3 |",
        "|---|---|---|---|---|---|",
    ]
    for defect in DEFECTS:
        lines.append(
            f"| {defect.code} | {_cell(defect.defect)} | {_cell(defect.evidence)} | "
            f"{_cell(defect.owner)} | {defect.status} | {_cell(defect.effect)} |"
        )

    lines += [
        "",
        "## What these numbers do not prove",
        "",
        "- M1 is partly structural: the fact contract refuses an approved fact that lacks its",
        "  method's evidence shape, so M1 also acts as a stored-row conformance check. It does",
        "  not prove a value is correct, only that its evidence is present and recorded.",
        "- M2 and M3 re-run verification against the saved indices, not against freshly parsed",
        "  PDFs. A changed rendition is caught by the manifest sha256 at build time, not here.",
        "- The XBRL side counts the recorded `verified_locator_resolves` flag; this script does",
        "  not reparse the filings to resolve the locators again.",
        "- These numbers cover one demo engagement set (three companies), not the 200-page",
        "  reference set; D1 remains open.",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args(argv)

    facts = PgFactStore().all()
    report = measure(facts, load_indices(), document_labels())
    problems = metric_regressions(report) + count_regressions(report)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(render(report, problems), encoding="utf-8")

    try:
        target = args.out.relative_to(ROOT).as_posix()
    except ValueError:
        target = args.out.as_posix()
    print(
        f"M1 {report.m1.numerator}/{report.m1.denominator} {report.m1.rate_text()} | "
        f"M2 {report.m2.numerator}/{report.m2.denominator} {report.m2.rate_text()} | "
        f"M3 {report.m3.numerator}/{report.m3.denominator} {report.m3.rate_text()} | "
        f"defects {len(DEFECTS)} -> {target}"
    )
    for problem in problems:
        print(f"REGRESSION: {problem}")
    return 0 if not problems else 1


if __name__ == "__main__":
    raise SystemExit(main())
