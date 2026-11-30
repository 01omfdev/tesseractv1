"""P4-20 — the Market Pack deck for one engagement, from the gated workbook run.

``build_run`` reads the ledger and builds the pack and the workbook; this
command refuses to write a deck unless that run passed the export gate with no
defect.  It then plans the slides against the template's own layouts and
appends them through ``write_deck`` (which delegates to ``append_sections``).

Prints the slide plan with each slide's fact ids, the gate result and both
file sha256s.  Exits 1 on any refusal or gate defect.
"""

from __future__ import annotations

import argparse
import hashlib
from pathlib import Path

from cddw.market_pack.deck import DeckPlanError, plan_deck, write_deck
from cddw.market_pack.one_page import PageError
from cddw.market_pack.run import MarketPackError, build_run, relative_to_root
from cddw.report_composer.deck_sections import DeckSectionError
from cddw.report_composer.presentation import PresentationError, inspect_presentation
from cddw.source_ledger.models import Fact
from cddw.source_ledger.pgstore import PgStoreError


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _period(run_facts: tuple[Fact, ...]) -> str:
    ends = [fact.period_end for fact in run_facts if fact.period_end is not None]
    if not ends:
        raise MarketPackError("period: the approved facts carry no period end")
    return f"FY{max(ends).year}"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--company", default="INTUIT")
    parser.add_argument("--template", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()

    try:
        run = build_run(args.company)
    except (MarketPackError, PgStoreError, PageError) as error:
        print(f"REFUSED {error}")
        return 1
    if run.error is not None or not run.passed or run.pack is None:
        print(f"REFUSED {run.name}: the workbook did not pass the gate")
        print(f"  refused: {run.error}")
        for defect in run.gate_defects:
            print(f"  gate: {defect}")
        for problem in run.verify_problems:
            print(f"  verify: {problem}")
        return 1

    template = args.template
    before = _sha256(template)
    try:
        inspection = inspect_presentation(template)
        plan = plan_deck(
            run.pack,
            run.facts,
            company=run.name,
            period=_period(run.facts),
            layouts=tuple(layout.name for layout in inspection.layouts),
            documents=run.documents,
        )
        receipt = write_deck(template, args.out, plan)
    except (DeckPlanError, DeckSectionError, PresentationError, MarketPackError) as error:
        print(f"REFUSED {error}")
        return 1

    print(f"company: {plan.company}; period: {plan.period}")
    print(f"gate: {len(run.gate_defects)} defect(s); read-back: {len(run.verify_problems)}")
    print(f"slides before: {receipt.slides_before}; after: {receipt.slides_after}")
    title_slide = receipt.appended[0]
    print(f"slide {title_slide.position}: {plan.company} — {plan.period} [{title_slide.layout}]")
    for spec, slide in zip(plan.sections, receipt.appended[1:-1], strict=True):
        ids = ", ".join(str(fact_id) for fact_id in spec.fact_ids)
        print(f"slide {slide.position}: {spec.title} [{slide.layout}] facts: {ids}")
    sources_slide = receipt.appended[-1]
    print(
        f"slide {sources_slide.position}: Sources [{sources_slide.layout}] "
        f"{len(plan.sources)} document(s)"
    )
    for line in plan.sources:
        print(f"  source: {line}")
    print(f"template sha256: {before}")
    print(f"deck sha256: {receipt.output_sha256}")
    print(f"template unchanged: {_sha256(template) == before}")
    print(f"workbook: {relative_to_root(run.workbook)} sha256: {_sha256(run.workbook)}")
    print(f"deck: {relative_to_root(args.out)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
