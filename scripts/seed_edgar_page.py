"""P4-17 / P4-16 — seed the live ledger with an EDGAR company's page facts.

The three series and any configured singles are rebuilt by
``scripts/intuit_source.load_edgar`` from the D2 filing with a pinned
``created_at``; no value or period is retyped. Each one is
redressed as a proposal and written through ``write_fact`` with the parsed
filing's ``resolve`` as the locator resolver, then approved through the
contract. A fact already present is re-read and compared field by field with
the rebuilt proposal; a second run writes 0. Nothing is updated or deleted, and
the URL is read from %USERPROFILE%\\.cddw\\pg.url and never printed.
"""

from __future__ import annotations

import argparse
import os
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from intuit_source import COMPANIES, EdgarSource, load_edgar

from cddw.market_pack.one_page import annual_facts, ledger_fact_from_ixbrl
from cddw.source_ledger.contract import approve, assert_exportable
from cddw.source_ledger.index import DocumentIndex, as_proposed, filing_index
from cddw.source_ledger.ixbrl import IxbrlDocument, parse_ixbrl
from cddw.source_ledger.models import Fact
from cddw.source_ledger.pgstore import PgFactStore, PgStoreError
from cddw.source_ledger.writer import (
    FactStore,
    MemoryFactStore,
    WriteOutcome,
    write_fact,
)

ROOT = Path(__file__).resolve().parents[1]
SERIES_FACTS = 9
# Extra metrics the matrix needs, selected at the latest annual period. They go
# through the same XBRL-to-ledger conversion as the page, but not the page's
# whole-million presentation rule: the ledger stores the tagged figure exactly.
EXTRAS: dict[str, tuple[tuple[str, str], ...]] = {
    "VEEVA": (("gross_profit", "GrossProfit"),),
    "TYLER": (
        ("gross_profit", "GrossProfit"),
        ("capex", "PaymentsToAcquirePropertyPlantAndEquipment"),
    ),
}
# Pinned so a re-run rebuilds byte-identical proposals; the fact id excludes it,
# but the stored row keeps created_at and equality checks include it.
SEEDED_AT = datetime(2026, 11, 22, 17, 30, tzinfo=UTC)


class SeedError(RuntimeError):
    """The seed cannot run to completion or the stored rows do not match."""


@dataclass(frozen=True)
class Build:
    source: EdgarSource
    index: DocumentIndex
    resolve_locator: Callable[[str], bool]
    proposals: tuple[Fact, ...]


def expected_facts(company: str) -> int:
    return SERIES_FACTS + len(COMPANIES[company].singles) + len(EXTRAS.get(company, ()))


def _extras(source: EdgarSource, document: IxbrlDocument, company: str) -> tuple[Fact, ...]:
    facts: list[Fact] = []
    for metric_id, concept in EXTRAS.get(company, ()):
        chosen = annual_facts(document, concept)
        end = max(chosen)
        facts.append(
            ledger_fact_from_ixbrl(
                chosen[end],
                metric_id=metric_id,
                manifest=source.manifest,
                client_id=source.client_id,
                engagement_id=source.engagement_id,
                entity_id=source.entity_id,
                registry_version=source.registry.version,
                created_at=SEEDED_AT,
                created_by=COMPANIES[company].created_by,
            )
        )
    return tuple(facts)


def build(company: str) -> Build:
    source = load_edgar(company, created_at=SEEDED_AT)
    document = parse_ixbrl(source.filing.read_bytes())
    facts = (*source.build.facts, *_extras(source, document, company))
    expected = expected_facts(company)
    if len(facts) != expected or len(source.build.singles) != len(COMPANIES[company].singles):
        raise SeedError(
            f"{company}: the builder produced {len(facts)} facts and "
            f"{len(source.build.singles)} singles, expected {expected}"
        )
    if any(fact.engagement_id != source.engagement_id for fact in facts):
        raise SeedError(f"{company}: a page fact carries another engagement")
    if any(fact.source_doc_id != source.manifest.doc_id for fact in facts):
        raise SeedError(f"{company}: a page fact carries another document")
    return Build(
        source=source,
        index=filing_index(source.manifest, SEEDED_AT),
        resolve_locator=document.resolve,
        proposals=tuple(as_proposed(fact) for fact in facts),
    )


def _write(fact: Fact, state: Build, store: FactStore) -> WriteOutcome:
    return write_fact(
        fact,
        index=state.index,
        store=store,
        registry=state.source.registry,
        resolve_locator=state.resolve_locator,
    )


def expected_fact(state: Build, fact: Fact) -> Fact:
    """The stored form of a proposal: verified by the write path, then approved."""
    return approve(_write(fact, state, MemoryFactStore()).fact)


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


def seed(state: Build, store: FactStore) -> list[tuple[Fact, bool]]:
    """Write the missing facts and verify every stored one; never update or delete."""
    results: list[tuple[Fact, bool]] = []
    for proposal in state.proposals:
        expected = expected_fact(state, proposal)
        stored = store.get(proposal.fact_id)
        written = False
        if stored is None:
            outcome = _write(proposal, state, store)
            store.mark_approved(outcome.fact.fact_id)
            stored = store.get(outcome.fact.fact_id)
            if stored is None:
                raise SeedError(f"{outcome.fact.fact_id}: the written fact vanished")
            written = True
        require_same(stored, expected)
        assert_exportable(stored)
        results.append((stored, written))
    return results


def _url_file() -> Path:
    return Path(os.environ.get("USERPROFILE", str(Path.home()))) / ".cddw" / "pg.url"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--company", required=True, choices=sorted(COMPANIES))
    args = parser.parse_args(argv)

    if not _url_file().is_file():
        print(f"FAIL no {_url_file()}; the live ledger needs the connection URL")
        return 1
    try:
        state = build(args.company)
        store = PgFactStore()
        results = seed(state, store)
    except SeedError as exc:
        print(f"FAIL {exc}")
        return 1
    except PgStoreError as exc:
        print(f"FAIL the live ledger is unavailable: {exc.detail}")
        return 1

    written = sum(1 for _, was_written in results if was_written)
    in_engagement = len(store.for_engagement(state.source.engagement_id))
    expected = expected_facts(args.company)
    passed = in_engagement == expected and len(results) == expected
    for fact, was_written in results:
        print(
            f"{fact.metric_id:>10} {fact.period_start}..{fact.period_end} "
            f"{fact.value:>16} {fact.fact_id} "
            f"{'written' if was_written else 'already present'}"
        )
    print(
        f"{args.company}: written={written} already_present={len(results) - written} "
        f"engagement_rows={in_engagement}/{expected}"
    )
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
