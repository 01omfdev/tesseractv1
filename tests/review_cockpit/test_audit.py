from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4

import pytest

from cddw.review_cockpit import (
    ActionKind,
    ActionLog,
    AuditLogError,
    MaterialityPolicy,
    OverrideReason,
    TimingLog,
    actions_csv,
    build_cards,
    new_claim,
    record_action,
    stale_source_flags,
)
from cddw.review_cockpit.api import Request, handle_request
from cddw.source_ledger import (
    Basis,
    DocumentManifest,
    ExtractionMethod,
    Fact,
    LicenceClass,
    TextLayerStats,
    Unit,
)

NOW = datetime(2026, 11, 21, 9, 0, tzinfo=UTC)
CLIENT = UUID(int=2)
ENGAGEMENT = UUID(int=3)
CUTOFF = date(2025, 1, 1)
DOC = UUID(int=301)
POLICY = MaterialityPolicy(threshold=Decimal("2000"), currency="USD")
OLD = datetime(2024, 6, 1, tzinfo=UTC)
REASON = OverrideReason.WRONG_EXTRACTION
COMMENT = "the extractor read the wrong column"


def manifest(retrieved: datetime = datetime(2025, 6, 1, tzinfo=UTC)) -> DocumentManifest:
    return DocumentManifest(
        doc_id=DOC,
        sha256="a" * 64,
        filename="report.pdf",
        media_type="application/pdf",
        byte_size=100,
        text_layer=TextLayerStats(
            page_count=1, pages_with_text=1, total_chars=100, threshold_chars=10
        ),
        retrieved_at=retrieved,
        licence_class=LicenceClass.PUBLIC,
        created_at=NOW,
        created_by="tester",
    )


def fact(value: str) -> Fact:
    return Fact.model_validate(
        {
            "fact_id": uuid4(),
            "client_id": CLIENT,
            "engagement_id": ENGAGEMENT,
            "entity_id": UUID(int=4),
            "metric_id": "revenue",
            "registry_version": 1,
            "period_start": date(2024, 1, 1),
            "period_end": date(2024, 12, 31),
            "value": Decimal(value),
            "unit": Unit.CURRENCY,
            "scale": 1,
            "currency": "USD",
            "basis": Basis.REPORTED,
            "source_doc_id": DOC,
            "source_locator": "ixbrl:test:Revenue|2024|USD",
            "extraction_method": ExtractionMethod.XBRL,
            "extractor_version": "test-0",
            "created_at": NOW,
            "created_by": "tester",
        }
    )


def make_claim(sentence: str, *sources: Fact):
    return new_claim(
        client_id=CLIENT,
        engagement_id=ENGAGEMENT,
        section_id="market_overview",
        assertion=sentence,
        fact_ids=[source.fact_id for source in sources],
        created_at=NOW,
        created_by="analyst",
    )


class Deck:
    def __init__(self) -> None:
        fresh, old = fact("1500"), fact("5000")
        self.clean_claim = make_claim("The company operates in industrial software.", fresh)
        self.warning_claim = make_claim("Revenue was recorded for the year.", old)
        facts = {fresh.fact_id: fresh, old.fact_id: old}
        flags = stale_source_flags([self.warning_claim], facts, {DOC: manifest(OLD)}, CUTOFF)
        cards = build_cards(
            [self.clean_claim, self.warning_claim], flags, facts, {DOC: manifest()}, POLICY
        )
        self.cards = cards
        by_claim = {card.claim_id: card for card in cards}
        self.clean = by_claim[self.clean_claim.claim_id]
        self.warning = by_claim[self.warning_claim.claim_id]


@pytest.fixture
def deck() -> Deck:
    return Deck()


def override_action(deck: Deck, comment: str = COMMENT):
    return record_action(
        deck.warning, ActionKind.OVERRIDE, "alice", NOW, reason=REASON, comment=comment
    )


def test_an_action_survives_a_reopen(deck: Deck, tmp_path: Path) -> None:
    path = tmp_path / "actions.jsonl"
    action = override_action(deck)
    ActionLog(path).append(action)
    reopened = ActionLog(path)
    assert reopened.actions() == (action,)
    assert reopened.for_claim(deck.warning.claim_id) == (action,)


def test_each_append_adds_exactly_one_line(deck: Deck, tmp_path: Path) -> None:
    path = tmp_path / "actions.jsonl"
    log = ActionLog(path)
    log.append(override_action(deck))
    first = path.read_bytes()
    assert first.endswith(b"\n")
    assert first.count(b"\n") == 1
    log.append(record_action(deck.clean, ActionKind.APPROVE, "alice", NOW))
    second = path.read_bytes()
    assert second.startswith(first)
    assert second.count(b"\n") == 2


def test_reappending_after_a_reopen_does_not_duplicate(deck: Deck, tmp_path: Path) -> None:
    path = tmp_path / "actions.jsonl"
    action = override_action(deck)
    ActionLog(path).append(action)
    reopened = ActionLog(path)
    reopened.append(action)
    assert len(reopened.actions()) == 1
    assert path.read_bytes().count(b"\n") == 1


def test_a_missing_parent_directory_is_created(deck: Deck, tmp_path: Path) -> None:
    path = tmp_path / "nested" / "deeper" / "actions.jsonl"
    ActionLog(path).append(override_action(deck))
    assert path.is_file()
    assert len(ActionLog(path).actions()) == 1


def test_a_non_json_line_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "actions.jsonl"
    path.write_text("not json\n", encoding="utf-8")
    with pytest.raises(AuditLogError, match="line 1"):
        ActionLog(path)


def test_a_json_line_that_is_not_an_action_is_refused(deck: Deck, tmp_path: Path) -> None:
    path = tmp_path / "actions.jsonl"
    path.write_text(json.dumps({"claim_id": str(deck.clean.claim_id)}) + "\n", encoding="utf-8")
    with pytest.raises(AuditLogError, match="line 1"):
        ActionLog(path)


def test_a_blank_line_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "actions.jsonl"
    path.write_text("\n", encoding="utf-8")
    with pytest.raises(AuditLogError, match="blank line"):
        ActionLog(path)


def test_a_duplicate_id_on_disk_is_refused(deck: Deck, tmp_path: Path) -> None:
    path = tmp_path / "actions.jsonl"
    action = override_action(deck)
    line = json.dumps(action.model_dump(mode="json"), separators=(",", ":"))
    path.write_text(line + "\n" + line + "\n", encoding="utf-8")
    with pytest.raises(AuditLogError, match="duplicate action id"):
        ActionLog(path)


def test_the_journal_has_no_mutation_methods(deck: Deck, tmp_path: Path) -> None:
    log = ActionLog(tmp_path / "actions.jsonl")
    for name in ("update", "delete", "remove", "clear", "pop", "truncate"):
        assert not hasattr(log, name)


def test_the_csv_has_a_header_and_the_override_fields(deck: Deck) -> None:
    action = override_action(deck)
    lines = actions_csv([action]).splitlines()
    assert lines[0] == (
        "action_id,claim_id,action,proposed,actor,at,reason,comment,evidence_fact_ids,flag_ids"
    )
    fields = lines[1].split(",")
    assert fields[0] == str(action.action_id)
    assert fields[1] == str(deck.warning.claim_id)
    assert fields[2] == "override"
    assert fields[3] == "override"
    assert fields[4] == "alice"
    assert fields[5] == NOW.isoformat()
    assert fields[6] == "wrong_extraction"
    assert fields[7] == COMMENT
    assert fields[8] == " ".join(str(item) for item in action.evidence_fact_ids)
    assert fields[9] == " ".join(str(item) for item in action.flag_ids)


def test_the_csv_leaves_approve_reason_and_comment_empty(deck: Deck) -> None:
    action = record_action(deck.clean, ActionKind.APPROVE, "bob", NOW)
    fields = actions_csv([action]).splitlines()[1].split(",")
    assert fields[6] == ""
    assert fields[7] == ""
    assert fields[9] == ""


def test_the_csv_is_only_a_header_without_actions() -> None:
    assert len(actions_csv(()).splitlines()) == 1


def test_the_route_journals_the_action_and_a_restart_replays_it(deck: Deck, tmp_path: Path) -> None:
    path = tmp_path / "actions.jsonl"
    log = ActionLog(path)
    payload = {
        "action": "override",
        "actor": "alice",
        "reason": REASON.value,
        "comment": COMMENT,
    }
    response = handle_request(
        Request("POST", f"/cards/{deck.warning.claim_id}/actions", json.dumps(payload).encode()),
        deck.cards,
        None,
        log,
    )
    assert response.status == 201
    assert path.read_bytes().count(b"\n") == 1

    restarted = ActionLog(path)
    listed = handle_request(Request("GET", "/actions"), deck.cards, None, restarted)
    assert [item["action_id"] for item in listed.body["actions"]] == [
        response.body["action"]["action_id"]
    ]


def test_the_csv_route_exports_the_journals_rows(deck: Deck, tmp_path: Path) -> None:
    path = tmp_path / "actions.jsonl"
    log = ActionLog(path)
    log.append(override_action(deck))
    response = handle_request(Request("GET", "/actions.csv"), deck.cards, None, log)
    assert response.status == 200
    assert response.content_type == "text/csv; charset=utf-8"
    lines = response.body.decode().splitlines()
    assert len(lines) == 2
    assert lines[1].split(",")[2] == "override"


def test_the_csv_route_without_a_log_is_a_header_only(deck: Deck) -> None:
    response = handle_request(Request("GET", "/actions.csv"), deck.cards)
    assert response.status == 200
    assert len(response.body.decode().splitlines()) == 1


def test_the_audit_page_is_read_only_and_links_the_csv_exports(deck: Deck) -> None:
    response = handle_request(
        Request("GET", "/audit"),
        deck.cards,
        log=ActionLog(),
        timings=TimingLog(),
    )

    assert response.status == 200
    assert response.content_type == "text/html; charset=utf-8"
    page = response.body.decode()
    for text in (
        "Audit trail",
        "Action journal",
        "Timing rows",
        "No actions recorded.",
        "No timing rows recorded.",
        'href="/actions.csv"',
        'href="/timings.csv"',
        'href="/"',
    ):
        assert text in page
    for forbidden in ("<form", "<button", "<input", "method="):
        assert forbidden not in page

    refused = handle_request(Request("POST", "/audit", b"{}"), deck.cards, log=ActionLog())
    assert refused.status == 405


def test_the_audit_page_lists_the_populated_journal_and_timings(deck: Deck) -> None:
    action = override_action(deck)
    log = ActionLog()
    log.append(action)
    timings = TimingLog()
    fact_id = deck.warning.evidence[0].fact_id
    timings.opened(fact_id, NOW - timedelta(seconds=12))
    timings.record(action)

    response = handle_request(
        Request("GET", "/audit"),
        deck.cards,
        log=log,
        timings=timings,
    )

    page = response.body.decode()
    for text in (
        action.actor,
        action.action.value,
        action.reason.value if action.reason is not None else "",
        action.at.isoformat(),
        str(action.claim_id),
        str(fact_id),
        "<td>12</td>",
    ):
        assert text in page
    assert "1 actions" in page
    assert "1 rows" in page

    actions_export = handle_request(Request("GET", "/actions.csv"), deck.cards, log=log)
    timings_export = handle_request(
        Request("GET", "/timings.csv"), deck.cards, log=log, timings=timings
    )
    assert action.actor in actions_export.body.decode()
    assert str(fact_id) in timings_export.body.decode()


def test_the_audit_page_reads_a_restart_replayed_journal(deck: Deck, tmp_path: Path) -> None:
    action = override_action(deck)
    path = tmp_path / "actions.jsonl"
    ActionLog(path).append(action)
    restarted = ActionLog(path)

    response = handle_request(
        Request("GET", "/audit"),
        deck.cards,
        log=restarted,
        timings=TimingLog(),
    )

    page = response.body.decode()
    assert action.actor in page
    assert action.reason.value in page
    assert action.at.isoformat() in page
    assert "1 actions" in page
