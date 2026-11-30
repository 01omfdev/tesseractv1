"""P1-21 — the ground truth diff names a mismatch and a missing row.

Offline: one synthetic fact and a synthetic CSV, no database. The live run is
``scripts/p1_ground_truth.py``; these tests pin the failure paths and the exit
code the brief asks for.
"""

from __future__ import annotations

import csv
import runpy
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from uuid import NAMESPACE_URL, UUID, uuid5

from cddw.source_ledger.documents import doc_id_for
from cddw.source_ledger.enums import Basis, ExtractionMethod, FactStatus, Unit
from cddw.source_ledger.models import BBox, Fact

ROOT = Path(__file__).resolve().parents[2]
MODULE = runpy.run_path(str(ROOT / "scripts" / "p1_ground_truth.py"))
FIELDS = MODULE["FIELDS"]
main = MODULE["main"]
NOW = datetime(2026, 11, 24, 6, 0, tzinfo=UTC)
SHA = "a" * 64
CLIENT = uuid5(NAMESPACE_URL, "cddw:demo:client:integrals")
ENGAGEMENT = uuid5(NAMESPACE_URL, "cddw:demo:engagement:intuit-fy2026")
ENTITY = uuid5(NAMESPACE_URL, "cddw:entity:intuit")
FACT_ID = UUID("2660184a-53e4-5b5d-8b15-972d2e203aa7")


def synthetic_fact() -> Fact:
    return Fact(
        fact_id=FACT_ID,
        client_id=CLIENT,
        engagement_id=ENGAGEMENT,
        entity_id=ENTITY,
        metric_id="revenue",
        registry_version=1,
        period_start=date(2024, 1, 1),
        period_end=date(2024, 12, 31),
        value=Decimal(100),
        unit=Unit.CURRENCY,
        scale=1,
        currency="USD",
        basis=Basis.REPORTED,
        source_doc_id=doc_id_for(SHA),
        source_page=1,
        quote="Revenue 100",
        quote_char_start=0,
        quote_char_end=11,
        bbox=BBox(x0=0, y0=0, x1=10, y1=10),
        extraction_method=ExtractionMethod.TEXT,
        extractor_version="test",
        verified_quote_on_page=True,
        verified_bbox_contains=True,
        status=FactStatus.APPROVED,
        created_at=NOW,
        created_by="test",
    )


def expected_row(**changes: str) -> dict[str, str]:
    row = {
        "fact_id": str(FACT_ID),
        "company": "Intuit",
        "metric_id": "revenue",
        "period_start": "2024-01-01",
        "period_end": "2024-12-31",
        "instant": "",
        "expected_value": "100",
        "unit": "currency",
        "currency": "USD",
        "method": "text",
        "evidence_ref": "p1",
        "quote": "Revenue 100",
        "source_sha256": SHA,
    }
    row.update(changes)
    return row


class _FakeStore:
    def __init__(self, facts: tuple[Fact, ...]) -> None:
        self._facts = facts

    def all(self) -> list[Fact]:
        return list(self._facts)


def write_csv(path: Path, rows: list[dict[str, str]]) -> Path:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    return path


def run(monkeypatch, tmp_path: Path, facts: tuple[Fact, ...], rows: list[dict[str, str]]):
    csv_path = write_csv(tmp_path / "facts.csv", rows)
    out = tmp_path / "report.md"
    monkeypatch.setitem(main.__globals__, "PgFactStore", lambda: _FakeStore(facts))
    monkeypatch.setitem(main.__globals__, "EXPECTED_FACTS", 1)
    return main(["--csv", str(csv_path), "--out", str(out)]), out


def test_a_matching_row_exits_zero(monkeypatch, tmp_path):
    code, out = run(monkeypatch, tmp_path, (synthetic_fact(),), [expected_row()])
    assert code == 0
    text = out.read_text(encoding="utf-8")
    assert "| Field mismatches | 0 |" in text
    assert "| 1 | Intuit |" in text
    assert "match |" in text


def test_a_wrong_value_is_reported_by_fact_id(monkeypatch, tmp_path, capsys):
    code, out = run(
        monkeypatch,
        tmp_path,
        (synthetic_fact(),),
        [expected_row(expected_value="101")],
    )
    assert code == 1
    text = out.read_text(encoding="utf-8")
    assert f"| `{FACT_ID}` | value | 101 | 100 |" in text
    assert "MISMATCH" in text
    assert f"{FACT_ID}: value" in capsys.readouterr().out


def test_a_ledger_row_absent_from_the_csv_fails(monkeypatch, tmp_path, capsys):
    code, out = run(monkeypatch, tmp_path, (synthetic_fact(),), [])
    assert code == 1
    assert f"{FACT_ID}: ledger row not in the CSV" in capsys.readouterr().out
    assert "| ledger |" in out.read_text(encoding="utf-8")


def test_a_csv_row_absent_from_the_ledger_fails(monkeypatch, tmp_path, capsys):
    code, out = run(monkeypatch, tmp_path, (), [expected_row()])
    assert code == 1
    assert f"{FACT_ID}: CSV row not in the ledger" in capsys.readouterr().out
    assert "| CSV |" in out.read_text(encoding="utf-8")
