"""Build T4 claims from the Intuit one-page Market Pack and write their JSON."""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

from intuit_source import D2_MANIFEST, ROOT, load_intuit
from openpyxl import load_workbook

from cddw.market_pack.pack import build_pack
from cddw.review_cockpit.builder import ClaimBuildError, build_claims

DEFAULT_PAGE = ROOT / "eval" / "reports" / "intuit-one-page.xlsx"
DEFAULT_OUT = ROOT / "eval" / "reports" / "intuit-claims.json"
CREATED_BY = "agent:intuit-claims"


def _workbook_fact_ids(page: Path) -> set[str]:
    workbook = load_workbook(page, data_only=True, read_only=True)
    sheet = workbook["_Source_Ledger"]
    rows = sheet.iter_rows(min_row=2, values_only=True)
    return {str(row[0]) for row in rows if row[0] is not None}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--d2", type=Path, default=D2_MANIFEST)
    parser.add_argument("--page", type=Path, default=DEFAULT_PAGE)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args(argv)

    source = load_intuit(args.d2)

    try:
        claims = build_claims(
            build_pack(source.build),
            client_id=source.client_id,
            engagement_id=source.engagement_id,
            entity_id=source.entity_id,
            ledger=source.build.facts,
            created_at=datetime.now(UTC),
            created_by=CREATED_BY,
        )
    except ClaimBuildError as error:
        print(f"FAIL {error}")
        return 2

    by_id = {fact.fact_id: fact for fact in source.build.facts}
    payload = [
        {
            "claim_id": str(claim.claim_id),
            "section": claim.section_id,
            "assertion": claim.assertion,
            "facts": [
                {
                    "fact_id": str(fact_id),
                    "metric_id": by_id[fact_id].metric_id,
                    "period_end": by_id[fact_id].period_end.isoformat(),
                    "value": format(by_id[fact_id].value, "f"),
                }
                for fact_id in claim.fact_ids
            ],
        }
        for claim in claims
    ]

    cited = {fact["fact_id"] for claim in payload for fact in claim["facts"]}
    if len(claims) != 3 or len(cited) != 10:
        print(f"FAIL expected 3 claims and 10 distinct facts, got {len(claims)} and {len(cited)}")
        return 2
    try:
        workbook_ids = _workbook_fact_ids(args.page)
    except (OSError, KeyError) as error:
        print(f"FAIL {args.page}: {error}")
        return 2
    if workbook_ids != cited:
        print(
            f"FAIL cited facts differ from {args.page} _Source_Ledger: "
            f"{len(cited - workbook_ids)} extra, {len(workbook_ids - cited)} missing"
        )
        return 2

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    target = args.out.relative_to(ROOT) if args.out.is_relative_to(ROOT) else args.out
    print(
        f"claims {len(claims)}, {len(cited)} distinct fact ids, all on _Source_Ledger -> {target}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
