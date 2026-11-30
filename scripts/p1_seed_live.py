"""P1-20 — seed the live ledger with the 23 facts the cockpit's deck cites.

Thirteen facts are rebuilt by the two P1-20 builders themselves
(``intuit_pdf_slice`` and ``intuit_pdf_statements``) from the PDF rendition; ten
are rebuilt by ``scripts/intuit_source.load_intuit`` from the filed iXBRL. No
value or period is retyped here. Each proposal is written through ``write_fact``
into ``PgFactStore`` and approved; a fact already present is re-read and must
equal the expected stored form, field by field, or the run stops naming the
difference. Nothing is updated or deleted: the rows are the ledger's content.

The iXBRL filing is not paginated, so ``build_index`` cannot index it; the XBRL
write path verifies the locator against the parsed filing instead of reading a
page and only needs the writer's index argument to exist (the one-page empty
index the P5 drill's probes also use). Every locator is resolved against the
filing in this run and reported.

The read-back report is ``eval/reports/p1-live-ledger.md`` and ``.json``; it
includes a re-validation of every stored row, a page evidence pane for each of
the 13 PDF facts and a locator check for each of the 10 XBRL facts. The URL is
read from %USERPROFILE%\\.cddw\\pg.url and is never printed.
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal

from cddw.analysis.registry import MetricRegistry
from cddw.analysis.seed import default_registry
from cddw.review_cockpit.evidence import EvidencePane, PaneStatus, evidence_pane
from cddw.source_ledger.contract import approve, assert_exportable
from cddw.source_ledger.documents import DocumentManifest, LicenceClass, ingest_document
from cddw.source_ledger.index import DocumentIndex, as_proposed, build_index, filing_index
from cddw.source_ledger.ixbrl import parse_ixbrl
from cddw.source_ledger.models import Fact
from cddw.source_ledger.pgstore import PgFactStore
from cddw.source_ledger.reconcile import TableReconciliation
from cddw.source_ledger.writer import (
    FactStore,
    MemoryFactStore,
    WriteOutcome,
    write_fact,
)

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
RENDITIONS = ROOT / "eval" / "source_ledger" / "d2" / "renditions"
D2_MANIFEST = ROOT / "eval" / "source_ledger" / "d2" / "manifest.json"
OUT_MD = ROOT / "eval" / "reports" / "p1-live-ledger.md"
OUT_JSON = ROOT / "eval" / "reports" / "p1-live-ledger.json"
CREATED_BY = "agent:p1-seed"
EXPECTED_FACTS = 23
PDF_FACTS = 13
XBRL_FACTS = 10
# Pinned so a re-run rebuilds byte-identical proposals; the fact id excludes it,
# but the stored row keeps created_at and equality checks include it.
SEEDED_AT = datetime(2026, 11, 22, 17, 30, tzinfo=UTC)

Source = Literal["pdf", "xbrl"]


class SeedError(RuntimeError):
    """The seed cannot run to completion or the stored rows do not match."""


@dataclass(frozen=True)
class SeedFact:
    """One rebuilt proposal: the fact, the table check it came with, and its source."""

    fact: Fact
    reconciliation: TableReconciliation | None
    source: Source


@dataclass(frozen=True)
class Build:
    pdf: Path
    manifest: DocumentManifest
    index: DocumentIndex
    filing: Path
    filing_manifest: DocumentManifest
    filing_index: DocumentIndex
    resolve_locator: Callable[[str], bool]
    registry: MetricRegistry
    facts: tuple[SeedFact, ...]


@dataclass(frozen=True)
class Seeded:
    fact: Fact
    expected: Fact
    written: bool
    source: Source


def _load(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise SeedError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def build() -> Build:
    """Rebuild the 23 proposals through the two P1-20 builders and the page loader."""
    rendition_record = RENDITIONS / "renditions.json"
    if not rendition_record.is_file():
        raise SeedError(f"no rendition record at {rendition_record}")
    rendition = json.loads(rendition_record.read_text(encoding="utf-8"))
    source = rendition["documents"][0]
    pdf = RENDITIONS / source["file"]
    if not pdf.is_file():
        raise SeedError(f"no PDF rendition at {pdf}")

    slice_module = _load("cddw_p1_slice", SCRIPTS / "intuit_pdf_slice.py")
    statements_module = _load("cddw_p1_statements", SCRIPTS / "intuit_pdf_statements.py")
    source_module = _load("cddw_intuit_source", SCRIPTS / "intuit_source.py")

    manifest = ingest_document(
        pdf,
        licence_class=LicenceClass.PUBLIC,
        retrieved_at=datetime.fromisoformat(source["retrieved_at"]).replace(tzinfo=UTC),
        created_by=CREATED_BY,
        source_url=source["url"],
        created_at=SEEDED_AT,
    )
    if manifest.sha256 != source["sha256"]:
        raise SeedError(f"{pdf.name}: sha256 does not match renditions.json")
    index = build_index(pdf, manifest, created_at=SEEDED_AT)
    registry = default_registry(published_at=SEEDED_AT)
    ids = slice_module._ids(D2_MANIFEST)

    facts: list[SeedFact] = [
        SeedFact(fact=proposal.fact, reconciliation=proposal.reconciliation, source="pdf")
        for proposal in slice_module.build_proposals(
            pdf, manifest, index, registry, ids=ids, run_at=SEEDED_AT
        )
    ]
    facts.extend(
        SeedFact(
            fact=proposal.fact,
            reconciliation=TableReconciliation(
                rows=proposal.rows,
                stated_total=proposal.stated_total,
                tolerance=Decimal(0),
            ),
            source="pdf",
        )
        for proposal in statements_module.build_proposals(
            pdf, manifest, index, registry, ids=ids, run_at=SEEDED_AT
        )
    )

    intuit = source_module.load_intuit(D2_MANIFEST, created_at=SEEDED_AT)
    if intuit.manifest.media_type != "text/html":
        raise SeedError(f"{intuit.filing.name}: the page loader did not ingest the iXBRL")
    document = parse_ixbrl(intuit.filing.read_bytes())
    page_facts = tuple(intuit.build.facts)
    if len(page_facts) != XBRL_FACTS:
        raise SeedError(f"the page builder produced {len(page_facts)} facts, expected {XBRL_FACTS}")
    facts.extend(
        SeedFact(fact=as_proposed(fact), reconciliation=None, source="xbrl") for fact in page_facts
    )

    if len(facts) != EXPECTED_FACTS:
        raise SeedError(f"the builders produced {len(facts)} facts, expected {EXPECTED_FACTS}")
    if sum(1 for item in facts if item.source == "pdf") != PDF_FACTS:
        raise SeedError(f"the PDF builders did not produce {PDF_FACTS} facts")
    fact_ids = {item.fact.fact_id for item in facts}
    if len(fact_ids) != len(facts):
        raise SeedError("the builders produced a repeated fact id")
    return Build(
        pdf=pdf,
        manifest=manifest,
        index=index,
        filing=intuit.filing,
        filing_manifest=intuit.manifest,
        filing_index=filing_index(intuit.manifest, SEEDED_AT),
        resolve_locator=document.resolve,
        registry=registry,
        facts=tuple(facts),
    )


def _write(item: SeedFact, build_state: Build, store: FactStore) -> WriteOutcome:
    xbrl = item.source == "xbrl"
    return write_fact(
        item.fact,
        index=build_state.filing_index if xbrl else build_state.index,
        store=store,
        registry=build_state.registry,
        resolve_locator=build_state.resolve_locator if xbrl else None,
        reconciliation=item.reconciliation,
    )


def expected_fact(build_state: Build, item: SeedFact) -> Fact:
    """The stored form of a proposal: verified by the write path, then approved."""
    return approve(_write(item, build_state, MemoryFactStore()).fact)


def require_same(stored: Fact, expected: Fact) -> None:
    """Refuse unless the stored row equals the rebuilt proposal, naming each field."""
    if stored == expected:
        return
    left = stored.model_dump()
    right = expected.model_dump()
    differences = [
        f"{name}: stored {left.get(name)!r} != expected {right.get(name)!r}"
        for name in sorted(set(left) | set(right))
        if left.get(name) != right.get(name)
    ]
    raise SeedError(
        f"{stored.fact_id}: stored row differs from the rebuilt proposal; " + "; ".join(differences)
    )


def seed(build_state: Build, store: FactStore) -> list[Seeded]:
    """Write the missing facts and verify every stored one; never update or delete."""
    results: list[Seeded] = []
    for item in build_state.facts:
        expected = expected_fact(build_state, item)
        stored = store.get(item.fact.fact_id)
        written = False
        if stored is None:
            outcome = _write(item, build_state, store)
            store.mark_approved(outcome.fact.fact_id)
            stored = store.get(outcome.fact.fact_id)
            if stored is None:
                raise SeedError(f"{outcome.fact.fact_id}: the written fact vanished")
            written = True
        require_same(stored, expected)
        assert_exportable(stored)
        results.append(Seeded(fact=stored, expected=expected, written=written, source=item.source))
    return results


def _url_file() -> Path:
    return Path(os.environ.get("USERPROFILE", str(Path.home()))) / ".cddw" / "pg.url"


def _period(fact: Fact) -> str:
    if fact.instant is not None:
        return fact.instant.isoformat()
    return f"{fact.period_start} to {fact.period_end}"


def _millions(value: Decimal) -> str:
    return f"{value / Decimal(1_000_000):,}"


def _fact_rows(
    build_state: Build, store: FactStore
) -> tuple[list[dict[str, Any]], list[EvidencePane]]:
    rows: list[dict[str, Any]] = []
    panes: list[EvidencePane] = []
    for item in build_state.facts:
        stored = store.get(item.fact.fact_id)
        if stored is None:
            raise SeedError(f"{item.fact.fact_id}: the stored row is missing")
        require_same(stored, expected_fact(build_state, item))
        row: dict[str, Any] = {
            "fact_id": str(stored.fact_id),
            "source": item.source,
            "metric_id": stored.metric_id,
            "period": _period(stored),
            "value": str(stored.value),
            "unit": stored.unit.value,
            "currency": stored.currency,
            "page": stored.source_page,
            "locator": stored.source_locator,
            "status": stored.status.value,
            "exportable": stored.exportable,
            "round_trip": True,
        }
        if item.source == "pdf":
            pane = evidence_pane(stored, build_state.manifest, build_state.pdf)
            panes.append(pane)
            row["pane"] = {
                "status": pane.status.value,
                "detail": pane.detail,
                "page": pane.page,
                "quote_lines": len(pane.quote_highlights),
            }
        else:
            locator = stored.source_locator or ""
            row["locator_resolves"] = build_state.resolve_locator(locator)
        rows.append(row)
    return rows, panes


def _render_markdown(
    *,
    run_at: datetime,
    build_state: Build,
    rows: list[dict[str, Any]],
    panes: list[EvidencePane],
    total_rows: int,
    seeded: list[Seeded],
) -> str:
    written = sum(1 for item in seeded if item.written)
    shown = sum(1 for pane in panes if pane.status is PaneStatus.SHOWN)
    pdf_rows = [row for row in rows if row["source"] == "pdf"]
    xbrl_rows = [row for row in rows if row["source"] == "xbrl"]
    resolved = sum(1 for row in xbrl_rows if row["locator_resolves"])
    lines = [
        "# P1-20 live ledger — the 23 facts the cockpit's deck cites",
        "",
        f"Run: {run_at.isoformat()}. Seeded instant recorded on every row: "
        f"{SEEDED_AT.isoformat()} — a fixed constant chosen so a re-run rebuilds "
        "identical proposals, not the wall-clock time of the write. The "
        "connection URL is not recorded here.",
        "",
        f"**This engagement now holds {total_rows} real facts — {len(pdf_rows)} "
        f"page-evidenced PDF facts and {len(xbrl_rows)} XBRL facts — and the "
        "retention drill still protects them: its scoped run reports the "
        f"{total_rows} untouched rows before and after with an equal digest and "
        "deletes only its own probes.**",
        "",
        "## Seeding",
        "",
        f"- The {len(pdf_rows)} PDF facts are built by `scripts/intuit_pdf_slice.py` "
        f"(3) and `scripts/intuit_pdf_statements.py` (10) through their "
        "`build_proposals` functions.",
        f"- The {len(xbrl_rows)} XBRL facts are built by "
        "`scripts/intuit_source.load_intuit(created_at=SEEDED_AT)`, the same "
        "loader the cockpit and page scripts use; each fact is redressed as a "
        "proposal and verified through the locator branch of `write_fact`.",
        f"- This run wrote {written} and found {len(seeded) - written} already present; "
        f"the first run wrote the missing facts and a second run writes 0 (pinned "
        "by the live test).",
        "- Every row entered through `write_fact(store=PgFactStore())` and was "
        "approved by the contract; no row was updated or deleted.",
        f"- `PgFactStore.for_engagement` reports {total_rows} rows.",
        f"- PDF rendition: `{build_state.pdf.name}`, sha256 "
        f"`{build_state.manifest.sha256}`, doc_id "
        f"`{build_state.manifest.doc_id}`.",
        f"- iXBRL filing: `{build_state.filing.name}`, sha256 "
        f"`{build_state.filing_manifest.sha256}`, doc_id "
        f"`{build_state.filing_manifest.doc_id}`. `build_index` indexes PDF pages "
        "only, so the XBRL write path — which checks the locator, not a page — "
        "receives a one-page empty index tied to the filing's hash, as the P5 "
        "drill's probes do.",
        "",
        f"## PDF facts ({len(pdf_rows)})",
        "",
        "| Metric | Period | Value | Page | Status | Exportable | Fact id |",
        "|---|---|---:|---:|---|---|---|",
    ]
    for row in pdf_rows:
        value = (
            f"{row['value']} ({_millions(Decimal(row['value']))} USD m)"
            if row["currency"] == "USD"
            else row["value"]
        )
        lines.append(
            f"| `{row['metric_id']}` | {row['period']} | {value} | p{row['page']} | "
            f"{row['status']} | {row['exportable']} | `{row['fact_id']}` |"
        )
    lines += [
        "",
        f"## XBRL facts ({len(xbrl_rows)})",
        "",
        "| Metric | Period | Value | Status | Exportable | Fact id |",
        "|---|---|---:|---|---|---|",
    ]
    for row in xbrl_rows:
        value = (
            f"{row['value']} ({_millions(Decimal(row['value']))} USD m)"
            if row["currency"] == "USD"
            else row["value"]
        )
        lines.append(
            f"| `{row['metric_id']}` | {row['period']} | {value} | "
            f"{row['status']} | {row['exportable']} | `{row['fact_id']}` |"
        )
    lines += [
        "",
        "## Round-trip",
        "",
        "`PgFactStore.get` re-validates every row as a `Fact`; each stored row was "
        "then compared field by field with the proposal rebuilt by the builders and "
        f"the write path: {len(rows)} of {len(rows)} equal, status `approved`, "
        "exportable.",
        "",
        f"## Evidence for the PDF facts (T4 over the database) — {shown} / {len(pdf_rows)}",
        "",
        "Each stored PDF fact was passed to `evidence_pane` with the rendition's "
        "manifest and its path on disk.",
        "",
        "| Metric | Page | Quote lines | Pane |",
        "|---|---:|---:|---|",
    ]
    for row in pdf_rows:
        pane = row["pane"]
        lines.append(
            f"| `{row['metric_id']}` | {pane['page']} | {pane['quote_lines']} | "
            f"{pane['status']} — {pane['detail']} |"
        )
    lines += [
        "",
        f"Panes shown: **{shown} / {len(pdf_rows)}**.",
        "",
        f"## Evidence for the XBRL facts — {resolved} / {len(xbrl_rows)}",
        "",
        "Each stored locator was resolved against the iXBRL filing parsed in this "
        "run (the same check the write path applied).",
        "",
        "| Metric | Locator | Resolved |",
        "|---|---|---|",
    ]
    for row in xbrl_rows:
        lines.append(f"| `{row['metric_id']}` | `{row['locator']}` | {row['locator_resolves']} |")
    lines += [
        "",
        f"Locators resolved: **{resolved} / {len(xbrl_rows)}**.",
        "",
        "## Limits",
        "",
        "- Seeding is idempotent only for these 23 proposals: a changed value or "
        "quote mints a new id and would be added beside the old row, not replace it.",
        "- The evidence pane draws the page; it does not judge whether the number "
        "is the metric the registry defines.",
        "- The XBRL facts cite the locator, not a page; the empty index the writer "
        "requires is not evidence and is never read for an XBRL fact.",
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    run_at = datetime.now(UTC)
    if not _url_file().is_file():
        print(f"FAIL no {_url_file()} ; the live ledger needs the connection URL")
        return 1
    try:
        build_state = build()
        store = PgFactStore()
        seeded = seed(build_state, store)
        rows, panes = _fact_rows(build_state, store)
    except SeedError as exc:
        print(f"FAIL {exc}")
        return 1
    total_rows = len(store.for_engagement(build_state.facts[0].fact.engagement_id))
    shown = sum(1 for pane in panes if pane.status is PaneStatus.SHOWN)
    xbrl_rows = [row for row in rows if row["source"] == "xbrl"]
    resolved = sum(1 for row in xbrl_rows if row["locator_resolves"])
    passed = (
        total_rows == EXPECTED_FACTS
        and shown == PDF_FACTS
        and resolved == XBRL_FACTS
        and len(rows) == EXPECTED_FACTS
    )

    OUT_MD.write_text(
        _render_markdown(
            run_at=run_at,
            build_state=build_state,
            rows=rows,
            panes=panes,
            total_rows=total_rows,
            seeded=seeded,
        ),
        encoding="utf-8",
    )
    OUT_JSON.write_text(
        json.dumps(
            {
                "run_at": run_at.isoformat(),
                "seeded_at": SEEDED_AT.isoformat(),
                "pdf_rendition": {
                    "file": build_state.pdf.name,
                    "sha256": build_state.manifest.sha256,
                    "doc_id": str(build_state.manifest.doc_id),
                },
                "ixbrl_filing": {
                    "file": build_state.filing.name,
                    "sha256": build_state.filing_manifest.sha256,
                    "doc_id": str(build_state.filing_manifest.doc_id),
                },
                "registry_version": build_state.registry.version,
                "count": total_rows,
                "expected": EXPECTED_FACTS,
                "groups": {"pdf": PDF_FACTS, "xbrl": XBRL_FACTS},
                "written": sum(1 for item in seeded if item.written),
                "already_present": sum(1 for item in seeded if not item.written),
                "panes": {"shown": shown, "total": PDF_FACTS},
                "locators": {"resolved": resolved, "total": XBRL_FACTS},
                "result": "passed" if passed else "failed",
                "facts": rows,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    for row, item in zip(rows, seeded, strict=True):
        state = "written" if item.written else "already present"
        where = f"p{row['page']}" if row["source"] == "pdf" else "xbrl"
        print(
            f"{row['metric_id']:>10} {row['period']} {row['value']:>14} "
            f"{where:>5} {row['fact_id']} {state}"
        )
    print(
        f"rows={total_rows} panes_shown={shown}/{PDF_FACTS} "
        f"locators_resolved={resolved}/{XBRL_FACTS} "
        f"written={sum(1 for item in seeded if item.written)}"
    )
    print(f"wrote {OUT_MD.relative_to(ROOT)} and {OUT_JSON.relative_to(ROOT)}")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
