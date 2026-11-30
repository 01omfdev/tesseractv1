"""P6-07 — pages/hour and tagged facts/hour over the D2 corpus.

One command runs the production ingestion callables: every PDF rendition is
indexed from scratch with ``build_index`` (which re-hashes the file and reads
every page's words), and every iXBRL filing is parsed with ``load_ixbrl``. The
time of each call is measured once, cold, with no cached index and no database.
A filing the reader cannot parse is recorded with its reason and left out of the
totals; it is not silently dropped and not counted as zero work.

The rates are per rung: page-index seconds divide page counts, iXBRL-parse
seconds divide tagged-fact counts. ``facts`` here is every tagged fact the
parser produced, not only the thirteen registry metrics, and the quote-driven
page-fact slice is excluded because it is authored per quote, not parseable
generally. Tokens/page and model latency are not measured: no local weights
exist on this machine, so the VLM route is absent from this run.

``eval/reports/p6-throughput.md`` and ``.json`` are the artefact. This run
writes no index, fact, action or journal row and never opens the database.
"""

from __future__ import annotations

import json
import os
import platform
import time
from datetime import UTC, datetime
from pathlib import Path

from pydantic import ValidationError

from cddw.evaluation import (
    Counts,
    Job,
    Refused,
    RungKind,
    Throughput,
    ThroughputError,
    measure,
)
from cddw.source_ledger.documents import DocumentManifest
from cddw.source_ledger.index import IndexBuildError, IndexIntegrityError, build_index
from cddw.source_ledger.ixbrl import IxbrlFormatError, load_ixbrl

ROOT = Path(__file__).resolve().parents[1]
D2 = ROOT / "eval" / "source_ledger" / "d2"
RENDITIONS = D2 / "renditions"
MANIFESTS = D2 / "manifests"
EDGAR = D2 / "edgar"
COMPANIES_HOUSE = D2 / "companies-house"
REPORT_MD = ROOT / "eval" / "reports" / "p6-throughput.md"
REPORT_JSON = ROOT / "eval" / "reports" / "p6-throughput.json"


def _manifests() -> dict[str, DocumentManifest]:
    """Every manifest that parses, keyed by the file it describes."""
    loaded: dict[str, DocumentManifest] = {}
    for path in sorted(MANIFESTS.glob("*.json")):
        try:
            manifest = DocumentManifest.model_validate_json(path.read_text(encoding="utf-8"))
        except (OSError, ValidationError):
            continue
        loaded[manifest.filename] = manifest
    return loaded


def _manifest_jobs(manifests: dict[str, DocumentManifest]) -> dict[str, Job]:
    """One indexing job per rendition, refused when its manifest is unusable."""
    jobs: dict[str, Job] = {}
    for pdf in sorted(RENDITIONS.glob("*.pdf")):
        manifest = manifests.get(pdf.name)
        if manifest is None:
            jobs[pdf.name] = Job(pdf.name, RungKind.PAGE_INDEX, _refuse("manifest_missing"))
            continue
        jobs[pdf.name] = Job(pdf.name, RungKind.PAGE_INDEX, _index_run(pdf, manifest))
    return jobs


def _index_run(path: Path, manifest: DocumentManifest):
    def run() -> Counts | Refused:
        try:
            index = build_index(path, manifest)
        except IndexIntegrityError:
            return Refused("index_integrity_error")
        except IndexBuildError:
            return Refused("no_text_layer")
        except OSError:
            return Refused("unreadable")
        return Counts(pages=index.page_count)

    return run


def _ixbrl_run(path: Path):
    def run() -> Counts | Refused:
        try:
            document = load_ixbrl(path)
        except IxbrlFormatError:
            return Refused("ixbrl_format_error")
        except OSError:
            return Refused("unreadable")
        return Counts(facts=len(document.facts))

    return run


def _refuse(reason: str):
    def run() -> Counts | Refused:
        return Refused(reason)

    return run


def _jobs() -> tuple[Job, ...]:
    jobs = _manifest_jobs(_manifests())
    for path in sorted(EDGAR.glob("*.htm")) + sorted(COMPANIES_HOUSE.glob("*.html")):
        jobs[path.name] = Job(path.name, RungKind.IXBRL_PARSE, _ixbrl_run(path))
    return tuple(jobs[name] for name in sorted(jobs))


def _rate(value: float | None) -> str:
    return "not measured" if value is None else f"{value:,.0f}"


def _json_record(
    run_at: datetime, throughput: Throughput, jobs: tuple[Job, ...]
) -> dict[str, object]:
    samples = {(sample.name, sample.kind): sample for sample in throughput.samples}
    documents: list[dict[str, object]] = []
    for job in jobs:
        path = RENDITIONS / job.name
        if not path.is_file():
            path = EDGAR / job.name
        if not path.is_file():
            path = COMPANIES_HOUSE / job.name
        sample = samples.get((job.name, job.kind))
        documents.append(
            {
                "name": job.name,
                "rung": job.kind.value,
                "bytes": path.stat().st_size if path.is_file() else None,
                "pages": sample.pages if sample else 0,
                "facts": sample.facts if sample else 0,
                "seconds": round(sample.seconds, 4) if sample else None,
            }
        )
    return {
        "run_at": run_at.isoformat(),
        "command": "uv run python scripts/p6_throughput.py",
        "scope": (
            "D2 corpus: every PDF rendition indexed from scratch, every iXBRL "
            "filing parsed; one cold pass; no cached index; no database"
        ),
        "machine": {
            "platform": platform.platform(),
            "python": platform.python_version(),
            "cpu_count": os.cpu_count(),
        },
        "documents": documents,
        "refusals": [
            {"name": refusal.name, "rung": refusal.kind.value, "reason": refusal.reason}
            for refusal in throughput.refusals
        ],
        "totals": {
            "pages": throughput.pages,
            "facts": throughput.facts,
            "page_index_seconds": round(throughput.seconds(RungKind.PAGE_INDEX), 4),
            "ixbrl_parse_seconds": round(throughput.seconds(RungKind.IXBRL_PARSE), 4),
        },
        "rates": {
            "pages_per_hour": (
                None if throughput.pages_per_hour is None else round(throughput.pages_per_hour, 1)
            ),
            "facts_per_hour": (
                None if throughput.facts_per_hour is None else round(throughput.facts_per_hour, 1)
            ),
        },
        "database_opened": False,
        "wrote": {"index": False, "fact": False, "action": False, "journal": False},
    }


def _render(record: dict[str, object]) -> str:
    documents = record["documents"]
    refusals = record["refusals"]
    totals = record["totals"]
    rates = record["rates"]
    machine = record["machine"]
    assert isinstance(documents, list) and isinstance(refusals, list)
    assert isinstance(totals, dict) and isinstance(rates, dict) and isinstance(machine, dict)
    lines = [
        "# P6-07 — throughput: pages and tagged facts per hour",
        "",
        f"**Run {record['run_at']}.** Command: `{record['command']}`.",
        f"Machine: {machine['platform']} (Python {machine['python']}, "
        f"{machine['cpu_count']} CPUs). {record['scope']}.",
        "",
        "| Document | Rung | Bytes | Pages | Facts | Seconds |",
        "| --- | --- | ---: | ---: | ---: | ---: |",
    ]
    for document in documents:
        assert isinstance(document, dict)
        seconds = "not run" if document["seconds"] is None else f"{document['seconds']:.2f}"
        lines.append(
            f"| `{document['name']}` | {document['rung']} | {document['bytes']} | "
            f"{document['pages']} | {document['facts']} | {seconds} |"
        )
    lines += [
        "",
        "## Rates",
        "",
        f"- Page indexing: {totals['pages']} pages in {totals['page_index_seconds']} s "
        f"→ **{_rate(rates['pages_per_hour'])} pages/hour**.",
        f"- iXBRL parsing: {totals['facts']} tagged facts in "
        f"{totals['ixbrl_parse_seconds']} s → "
        f"**{_rate(rates['facts_per_hour'])} facts/hour**.",
        "",
    ]
    if refusals:
        lines += ["## Refused documents", ""]
        for refusal in refusals:
            assert isinstance(refusal, dict)
            lines.append(
                f"- `{refusal['name']}` ({refusal['rung']}): {refusal['reason']} — "
                "excluded from the totals, not timed."
            )
        lines.append("")
    lines += [
        "## What these numbers mean",
        "",
        "- A page is a physical PDF page; a fact is every tagged fact the iXBRL "
        "parser produced, not only the thirteen registry metrics. The quote-driven "
        "page-fact slice is excluded because it is authored per quote, not a "
        "general parser.",
        "- One cold pass, no cached index, single-threaded, on the D2 corpus only. "
        "A second pass would be faster because the operating system caches the "
        "files; this run does not claim a warm-cache figure.",
        "- Tokens/page and model latency are **not measured**: no local-vLLM "
        "weights exist on this machine, so the VLM route never ran. M10 stays "
        "partly unmeasured for that reason.",
        "- The run proves the rate at which the stated functions processed these "
        "files. It does not prove accuracy, cost, or behaviour on another corpus.",
        "",
        "No index, fact, action or journal row was written and the database was not opened.",
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    run_at = datetime.now(UTC)
    started = time.perf_counter()
    jobs = _jobs()
    try:
        throughput = measure(jobs)
    except ThroughputError as error:
        print(f"FAIL {error}")
        return 2
    record = _json_record(run_at, throughput, jobs)
    REPORT_MD.parent.mkdir(parents=True, exist_ok=True)
    REPORT_MD.write_text(_render(record), encoding="utf-8")
    REPORT_JSON.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    elapsed = time.perf_counter() - started
    rates = record["rates"]
    totals = record["totals"]
    assert isinstance(rates, dict) and isinstance(totals, dict)
    print(
        f"pages {totals['pages']} in {totals['page_index_seconds']} s -> "
        f"{_rate(rates['pages_per_hour'])}/hour; tagged facts {totals['facts']} in "
        f"{totals['ixbrl_parse_seconds']} s -> {_rate(rates['facts_per_hour'])}/hour; "
        f"refused {len(throughput.refusals)}; wall {elapsed:.1f} s"
    )
    for refusal in throughput.refusals:
        print(f"  refused: {refusal.name} ({refusal.reason})")
    print(f"reports: {REPORT_MD.relative_to(ROOT)}, {REPORT_JSON.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
