"""P2-18 — the arithmetic gate fails on bad math, conflicts and a short ledger.

Offline: synthetic facts only, no database and no workbook (the test engagement is
not one of the two workbook companies). The live numbers come from
``scripts/p2_phase_report.py``; these tests pin the negative paths.
"""

from __future__ import annotations

import runpy
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

import pytest

from cddw.source_ledger import (
    Basis,
    BBox,
    ExtractionMethod,
    Fact,
    FactStatus,
    Unit,
)

ROOT = Path(__file__).resolve().parents[2]
MODULE = runpy.run_path(str(ROOT / "scripts" / "p2_phase_report.py"))
main = MODULE["main"]

NOW = datetime(2026, 11, 24, 7, 0, tzinfo=UTC)
CLIENT = uuid5(NAMESPACE_URL, "test:p2:client")
ENGAGEMENT = uuid5(NAMESPACE_URL, "test:p2:engagement")
ENTITY = uuid5(NAMESPACE_URL, "test:p2:entity")
PERIOD = (date(2024, 1, 1), date(2024, 12, 31))


def make_fact(**overrides: object) -> Fact:
    defaults: dict[str, object] = {
        "fact_id": uuid4(),
        "client_id": CLIENT,
        "engagement_id": ENGAGEMENT,
        "entity_id": ENTITY,
        "metric_id": "revenue",
        "registry_version": 1,
        "period_start": PERIOD[0],
        "period_end": PERIOD[1],
        "value": Decimal("1000"),
        "unit": Unit.CURRENCY,
        "scale": 1_000_000,
        "currency": "USD",
        "basis": Basis.REPORTED,
        "source_doc_id": UUID(int=5),
        "source_page": 1,
        "quote": "Revenue 1,000",
        "quote_char_start": 0,
        "quote_char_end": 13,
        "bbox": BBox(x0=1, y0=2, x1=3, y1=4),
        "extraction_method": ExtractionMethod.TEXT,
        "extractor_version": "test-0",
        "verified_quote_on_page": True,
        "verified_bbox_contains": True,
        "status": FactStatus.APPROVED,
        "created_at": NOW,
        "created_by": "tester",
    }
    defaults.update(overrides)
    return Fact.model_validate(defaults)


class FakeStore:
    def __init__(self, facts: tuple[Fact, ...]) -> None:
        self._facts = facts

    def all(self) -> tuple[Fact, ...]:
        return self._facts


def run_report(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    facts: tuple[Fact, ...],
    *,
    expected: int,
) -> tuple[int, Path]:
    out = tmp_path / "p2.md"
    monkeypatch.setitem(main.__globals__, "PgFactStore", lambda: FakeStore(facts))
    monkeypatch.setitem(main.__globals__, "EXPECTED_FACTS", expected)
    code = main(["--out", str(out)])
    return code, out


def test_gross_profit_above_revenue_is_a_math_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    revenue = make_fact(metric_id="revenue", value=Decimal("1000"))
    gross_profit = make_fact(metric_id="gross_profit", value=Decimal("1200"))
    code, out = run_report(tmp_path, monkeypatch, (revenue, gross_profit), expected=2)

    assert code == 1
    text = out.read_text(encoding="utf-8")
    assert "gross profit <= revenue: FY2024" in text
    assert "| FAIL |" in text
    assert "Math errors: **1**" in text


def test_differing_values_on_one_key_are_a_conflict(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    left = make_fact(value=Decimal("1000"))
    right = make_fact(value=Decimal("1200"))
    code, out = run_report(tmp_path, monkeypatch, (left, right), expected=2)

    assert code == 1
    text = out.read_text(encoding="utf-8")
    assert "1 case(s); 1 unresolved" in text
    assert str(left.fact_id)[:8] in text
    assert str(right.fact_id)[:8] in text
    assert "1000" in text and "1200" in text
    assert "| none recorded |" in text


def test_agreeing_duplicate_is_not_a_conflict(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    left = make_fact()
    right = make_fact()
    code, out = run_report(tmp_path, monkeypatch, (left, right), expected=2)

    assert code == 0
    text = out.read_text(encoding="utf-8")
    assert "0 case(s); 0 unresolved" in text
    assert "agreeing duplicates and not conflicts" in text
    assert "1 of them agree exactly" in text


def test_the_report_refuses_below_the_expected_count(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    facts = tuple(make_fact() for _ in range(49))
    code, out = run_report(tmp_path, monkeypatch, facts, expected=50)

    assert code == 2
    assert not out.exists()
