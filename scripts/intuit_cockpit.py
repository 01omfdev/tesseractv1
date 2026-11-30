"""Serve the real Intuit claims on the T4 review cockpit.

Demo inputs only: the cutoff and the materiality threshold are supplied on the
command line, not read from an engagement policy.
"""

from __future__ import annotations

import argparse
import json
import re
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

from intuit_source import D2_MANIFEST, ROOT, load_intuit
from openpyxl import load_workbook

from cddw.governance.rbac import ActorRegistry, Role
from cddw.market_pack.pack import build_pack
from cddw.review_cockpit import (
    ActionLog,
    JournalError,
    MaterialityPolicy,
    PgActionJournal,
    ProposedAction,
    TimingLog,
    build_claims,
    build_deck,
)
from cddw.review_cockpit.api import EvidenceSources, serve
from cddw.review_cockpit.builder import ClaimBuildError
from cddw.review_cockpit.oidc import IdentityProvider, OidcConfigError, OidcSettings
from cddw.source_ledger.models import Fact
from cddw.source_ledger.pgstore import PgFactStore, PgStoreError

DEFAULT_PAGE = ROOT / "eval" / "reports" / "intuit-one-page.xlsx"
DEFAULT_OUT = ROOT / "eval" / "reports" / "intuit-cards.json"
DEFAULT_ACTIONS = ROOT / "eval" / "reports" / "intuit-actions.jsonl"
LEDGER_MD = ROOT / "eval" / "reports" / "p3-cockpit-ledger.md"
LEDGER_JSON = ROOT / "eval" / "reports" / "p3-cockpit-ledger.json"
CREATED_BY = "agent:intuit-cockpit"
_CURRENCY = re.compile(r"^[A-Z]{3}$")


def _iso_date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError(f"{value!r} is not an ISO date") from error


def _positive_decimal(value: str) -> Decimal:
    try:
        number = Decimal(value)
    except InvalidOperation as error:
        raise argparse.ArgumentTypeError(f"{value!r} is not a decimal") from error
    if not number.is_finite() or number <= 0:
        raise argparse.ArgumentTypeError(f"{value!r} must be a positive decimal")
    return number


def _iso_currency(value: str) -> str:
    if not _CURRENCY.fullmatch(value):
        raise argparse.ArgumentTypeError(f"{value!r} is not a three-letter ISO code")
    return value


def _reviewer(value: str) -> tuple[str, Role]:
    name, separator, role = value.rpartition(":")
    if not separator or not name.strip() or not role:
        raise argparse.ArgumentTypeError("expected NAME:ROLE")
    try:
        return name.strip(), Role(role)
    except ValueError as error:
        roles = ", ".join(item.value for item in Role)
        raise argparse.ArgumentTypeError(f"role must be one of {roles}") from error


def _actions_backend(value: str) -> str | Path:
    return "postgres" if value == "postgres" else Path(value)


def _workbook_fact_ids(page: Path) -> set[str]:
    workbook = load_workbook(page, data_only=True, read_only=True)
    sheet = workbook["_Source_Ledger"]
    rows = sheet.iter_rows(min_row=2, values_only=True)
    return {str(row[0]) for row in rows if row[0] is not None}


def _payload(cards, manifests) -> list[dict[str, object]]:
    return [
        {
            "claim_id": str(card.claim_id),
            "section": card.section_id,
            "assertion": card.assertion,
            "proposed_action": card.proposed_action.value,
            "flags": [
                {
                    "flag_id": str(flag.flag_id),
                    "kind": flag.kind.value,
                    "severity": flag.severity.value,
                    "detail": flag.detail,
                }
                for flag in card.flags
            ],
            "evidence": [
                {
                    "fact_id": str(line.fact_id),
                    "metric_id": line.metric_id,
                    "value": format(line.value, "f"),
                    "period_end": None if line.period_end is None else line.period_end.isoformat(),
                    "document": (
                        None
                        if line.source_doc_id not in manifests
                        else manifests[line.source_doc_id].filename
                    ),
                    "retrieved_at": (
                        None
                        if line.source_doc_id not in manifests
                        else manifests[line.source_doc_id].retrieved_at.isoformat()
                    ),
                }
                for line in card.evidence
            ],
        }
        for card in cards
    ]


def _claims(source, ledger: tuple[Fact, ...], created_at: datetime):
    return build_claims(
        build_pack(source.build),
        client_id=source.client_id,
        engagement_id=source.engagement_id,
        entity_id=source.entity_id,
        ledger=ledger,
        created_at=created_at,
        created_by=CREATED_BY,
    )


def _dumps(items) -> list[dict[str, object]]:
    """Python-mode dumps: Decimals compare by value, not by their stored scale."""
    return [item.model_dump(mode="python") for item in items]


def _ledger_report(
    *,
    run_at: datetime,
    source,
    cutoff: date,
    policy: MaterialityPolicy,
    engagement_rows: tuple[Fact, ...],
    ledger: tuple[Fact, ...],
    deck,
    memory_deck,
) -> bool:
    """Write the ledger read-back and the in-memory parity; True when identical."""
    evidence = sorted(
        {line.fact_id: line for card in deck.cards for line in card.evidence}.values(),
        key=lambda line: str(line.fact_id),
    )
    evidence_ids = {line.fact_id for line in evidence}
    memory_ids = {line.fact_id for card in memory_deck.cards for line in card.evidence}
    claims_equal = _dumps(deck.claims) == _dumps(memory_deck.claims)
    flags_equal = _dumps(deck.flags) == _dumps(memory_deck.flags)
    cards_equal = _dumps(deck.cards) == _dumps(memory_deck.cards)
    ids_equal = evidence_ids == memory_ids
    parity = deck == memory_deck and ids_equal

    lines = [
        "# P3-19 cockpit off the live ledger — 23 rows, 10 cited",
        "",
        f"Run: {run_at.isoformat()}. Inputs are the demo values "
        f"`--cutoff {cutoff.isoformat()}`, `--materiality {policy.threshold}`, "
        f"`--currency {policy.currency}`; they are not an engagement policy.",
        "",
        "| Reading | Value |",
        "|---|---|",
        f"| engagement rows read from PostgreSQL | {len(engagement_rows)} |",
        f"| rows cited by the deck (the filing's document) | {len(ledger)} |",
        f"| cards | {len(deck.cards)} |",
        f"| evidence fact ids | {len(evidence_ids)} |",
        f"| flags | {len(deck.flags)} |",
        f"| parity with the in-memory run | {'identical' if parity else 'DIFFERS'} |",
        "",
        "## Evidence ids",
        "",
        "| Fact id | Metric | Value |",
        "|---|---|---:|",
    ]
    for line in evidence:
        lines.append(f"| `{line.fact_id}` | `{line.metric_id}` | {line.value} |")
    lines += [
        "",
        "## Why the deck cites 10 of the 23 rows",
        "",
        "The draft's references name metric, period end and basis only. The 13 PDF "
        "facts and the 10 XBRL facts report the same series, so handing all 23 rows "
        "to the claim builder would make every shared reference ambiguous and it "
        "would refuse by name; that refusal was not relaxed. The deck is the "
        "filing's page, so it is built from the filing's rows "
        f"(`source_doc_id = {source.manifest.doc_id}`); the 13 PDF rows stay in the "
        "ledger, untouched, and are not cited by this deck.",
        "",
        "## Parity with the in-memory run",
        "",
        f"- Claims: {len(deck.claims)} vs {len(memory_deck.claims)} — "
        f"{'identical' if claims_equal else 'DIFFER'}.",
        f"- Flags: {len(deck.flags)} vs {len(memory_deck.flags)} — "
        f"{'identical' if flags_equal else 'DIFFER'}.",
        f"- Cards: {len(deck.cards)} vs {len(memory_deck.cards)} — "
        f"{'identical' if cards_equal else 'DIFFER'}.",
        f"- Evidence ids: {len(evidence_ids)} vs {len(memory_ids)} — "
        f"{'identical' if ids_equal else 'DIFFER'}.",
        "",
        "Each cited id was read from the `fact` table through "
        "`PgFactStore.for_engagement`, re-validated as a `Fact`, and carries the "
        "same id, value, period, document and locator as the in-memory fact.",
        "",
    ]
    LEDGER_MD.write_text("\n".join(lines), encoding="utf-8")
    LEDGER_JSON.write_text(
        json.dumps(
            {
                "run_at": run_at.isoformat(),
                "cutoff": cutoff.isoformat(),
                "materiality": str(policy.threshold),
                "currency": policy.currency,
                "engagement_id": str(source.engagement_id),
                "document_id": str(source.manifest.doc_id),
                "rows_in_ledger": len(engagement_rows),
                "cited_rows": len(ledger),
                "cards": len(deck.cards),
                "flags": len(deck.flags),
                "evidence_ids": sorted(str(fact_id) for fact_id in evidence_ids),
                "parity": {
                    "deck_equal": deck == memory_deck,
                    "claims_equal": claims_equal,
                    "flags_equal": flags_equal,
                    "cards_equal": cards_equal,
                    "evidence_ids_equal": ids_equal,
                },
                "result": "passed" if parity else "failed",
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return parity


def main(argv: list[str] | None = None, *, store: PgFactStore | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--d2", type=Path, default=D2_MANIFEST)
    parser.add_argument("--page", type=Path, default=DEFAULT_PAGE)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--cutoff", type=_iso_date, required=True)
    parser.add_argument("--materiality", type=_positive_decimal, required=True)
    parser.add_argument("--currency", type=_iso_currency, required=True)
    parser.add_argument("--serve", action="store_true")
    parser.add_argument("--port", type=int, default=8001)
    parser.add_argument(
        "--actions",
        type=_actions_backend,
        default=DEFAULT_ACTIONS,
        metavar="postgres|PATH",
        help="journal the reviewer's decisions to the audit table or to this JSONL path",
    )
    parser.add_argument(
        "--ledger",
        choices=("memory", "postgres"),
        default="memory",
        help="build the deck from the in-memory page facts or from the live fact table",
    )
    parser.add_argument(
        "--reviewer",
        action="append",
        type=_reviewer,
        default=[],
        metavar="NAME:ROLE",
        help="actor and role for the cockpit; repeatable and required with --serve unless --sso",
    )
    parser.add_argument(
        "--sso",
        action="store_true",
        help="sign reviewers in through the OIDC issuer named by CDDW_OIDC_* (with --serve)",
    )
    args = parser.parse_args(argv)

    identity: IdentityProvider | None = None
    settings: OidcSettings | None = None
    if args.sso:
        if not args.serve:
            print("FAIL --sso needs --serve")
            return 2
        if args.reviewer:
            print("FAIL --sso and --reviewer cannot be combined; roles come from the IdP group map")
            return 2
        try:
            settings = OidcSettings.from_env()
            identity = IdentityProvider(settings)
        except OidcConfigError as error:
            print(f"FAIL {error}")
            return 2

    source = load_intuit(args.d2)
    created_at = datetime.now(UTC)
    engagement_rows: tuple[Fact, ...] = ()
    ledger: tuple[Fact, ...]
    if args.ledger == "postgres":
        try:
            engagement_rows = (store or PgFactStore()).for_engagement(source.engagement_id)
        except PgStoreError as error:
            print(f"FAIL the ledger could not be read: {error}")
            return 2
        if not engagement_rows:
            print(
                f"FAIL no facts in the ledger for engagement {source.engagement_id}; "
                "no card was built"
            )
            return 2
        ledger = tuple(
            fact for fact in engagement_rows if fact.source_doc_id == source.manifest.doc_id
        )
        if not ledger:
            print(
                f"FAIL engagement {source.engagement_id} holds {len(engagement_rows)} row(s) "
                f"but none from document {source.manifest.doc_id}; no card was built"
            )
            return 2
    else:
        ledger = source.build.facts

    try:
        claims = _claims(source, ledger, created_at)
    except ClaimBuildError as error:
        print(f"FAIL {error}")
        return 2

    policy = MaterialityPolicy(threshold=args.materiality, currency=args.currency)
    deck = build_deck(
        claims,
        facts={fact.fact_id: fact for fact in ledger},
        manifests={source.manifest.doc_id: source.manifest},
        registry=source.registry,
        policy=policy,
        cutoff=args.cutoff,
    )

    page_ids = {fact.fact_id for fact in source.build.facts}
    evidence_ids = {line.fact_id for card in deck.cards for line in card.evidence}
    problems: list[str] = []
    if len(deck.cards) != 3:
        problems.append(f"expected 3 cards, got {len(deck.cards)}")
    if len(evidence_ids) != 10 or evidence_ids != page_ids:
        problems.append(
            f"expected the page's 10 facts, got {len(evidence_ids)} "
            f"({len(evidence_ids - page_ids)} not on the page, "
            f"{len(page_ids - evidence_ids)} unused)"
        )
    if deck.flags:
        problems.append(f"expected 0 flags, got {len(deck.flags)}")
    manifests = {source.manifest.doc_id: source.manifest}
    documents = {source.manifest.doc_id: source.filing}
    for card in deck.cards:
        if card.proposed_action is not ProposedAction.APPROVE:
            problems.append(f"{card.claim_id}: proposed {card.proposed_action.value}")
        for line in card.evidence:
            if line.source_doc_id not in manifests:
                problems.append(f"{line.fact_id}: no manifest for {line.source_doc_id}")
            path = documents.get(line.source_doc_id)
            if path is None or not path.is_file():
                problems.append(f"{line.fact_id}: no file on disk for {line.source_doc_id}")
    try:
        workbook_ids = _workbook_fact_ids(args.page)
    except (OSError, KeyError) as error:
        problems.append(f"{args.page}: {error}")
    else:
        if {str(fact_id) for fact_id in evidence_ids} != workbook_ids:
            problems.append(f"evidence facts differ from {args.page} _Source_Ledger")
    if problems:
        for problem in problems:
            print(f"FAIL {problem}")
        return 2

    payload = _payload(deck.cards, manifests)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    target = args.out.relative_to(ROOT) if args.out.is_relative_to(ROOT) else args.out
    print(
        f"cards {len(deck.cards)}, {len(evidence_ids)} evidence facts, "
        f"{len(deck.flags)} flags, all approve -> {target}"
    )

    if args.ledger == "postgres":
        try:
            memory_claims = _claims(source, source.build.facts, created_at)
        except ClaimBuildError as error:
            print(f"FAIL the in-memory comparison could not be built: {error}")
            return 2
        memory_deck = build_deck(
            memory_claims,
            facts={fact.fact_id: fact for fact in source.build.facts},
            manifests={source.manifest.doc_id: source.manifest},
            registry=source.registry,
            policy=policy,
            cutoff=args.cutoff,
        )
        parity = _ledger_report(
            run_at=created_at,
            source=source,
            cutoff=args.cutoff,
            policy=policy,
            engagement_rows=engagement_rows,
            ledger=ledger,
            deck=deck,
            memory_deck=memory_deck,
        )
        print(
            f"ledger rows {len(engagement_rows)}, cited {len(ledger)}, "
            f"parity {'identical' if parity else 'DIFFERS'} -> "
            f"{LEDGER_MD.relative_to(ROOT)}"
        )
        if not parity:
            print("FAIL the ledger deck differs from the in-memory run")
            return 2

    if args.serve:
        if identity is None:
            if not args.reviewer:
                print("FAIL --serve needs at least one --reviewer NAME:ROLE")
                return 2
            if len({name for name, _ in args.reviewer}) != len(args.reviewer):
                print("FAIL each --reviewer name must be unique")
                return 2
            try:
                registry = ActorRegistry(dict(args.reviewer))
            except ValueError as error:
                print(f"FAIL {error}")
                return 2
        else:
            registry = ActorRegistry.empty()
        if args.actions == "postgres":
            try:
                journal: ActionLog | PgActionJournal = PgActionJournal(
                    card.claim_id for card in deck.cards
                )
            except JournalError as error:
                print(f"FAIL the audit journal could not be read: {error.detail}")
                return 2
            backend = f"postgres ({len(journal.actions())} stored action(s))"
        else:
            journal = ActionLog(args.actions)
            backend = str(args.actions)
        sources = EvidenceSources(
            facts={fact.fact_id: fact for fact in ledger},
            documents={source.manifest.doc_id: source.filing},
            manifests={source.manifest.doc_id: source.manifest},
        )
        reviewers = ", ".join(f"{name} ({role.value})" for name, role in args.reviewer)
        print(f"cockpit: http://127.0.0.1:{args.port}/ ({len(deck.cards)} cards, loopback)")
        if identity is not None and settings is not None:
            print(f"issuer: {settings.issuer}")
            print(f"audience: {settings.audience}")
            print(f"redirect: {settings.redirect_uri}")
            print(f"role map: {settings.role_map_path}")
            print("identity: signed OIDC sessions; X-Actor and ?actor= are refused")
        else:
            print(f"reviewers: {reviewers}")
        print(f"actions: {backend}")
        serve(
            deck.cards,
            sources=sources,
            log=journal,
            port=args.port,
            timings=TimingLog(),
            rbac=registry,
            identity=identity,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
