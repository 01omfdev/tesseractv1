"""P3-19 cockpit on the live ledger — the empty-engagement refusal.

`--ledger postgres` reads the deck's facts from the `fact` table. A store that
holds no rows for the engagement must stop the run by name before any card,
payload or report is written. The stub overrides the one query the cockpit makes
and never opens a connection, so the test runs without a database.
"""

from __future__ import annotations

import json
import runpy
import sys
from pathlib import Path
from typing import Any
from uuid import UUID

from cddw.source_ledger.models import Fact
from cddw.source_ledger.pgstore import PgFactStore

ROOT = Path(__file__).resolve().parents[2]


class _EmptyLedger(PgFactStore):
    """No connection and no rows: for_engagement is the only call the test makes."""

    def __init__(self) -> None:
        pass

    def for_engagement(self, engagement_id: UUID) -> tuple[Fact, ...]:
        return ()


def _load_cockpit() -> Any:
    scripts = str(ROOT / "scripts")
    if scripts not in sys.path:
        sys.path.insert(0, scripts)
    return runpy.run_path(str(ROOT / "scripts" / "intuit_cockpit.py"))


def _demo_engagement_id() -> UUID:
    source = runpy.run_path(str(ROOT / "scripts" / "intuit_source.py"))
    d2 = json.loads((ROOT / "eval" / "source_ledger" / "d2" / "manifest.json").read_text("utf-8"))
    entry = next(item for item in d2["edgar"] if item["company"] == "INTUIT")
    return source["demo_ids"](entry)[1]


def test_postgres_ledger_with_no_rows_fails_by_name_before_any_card(
    tmp_path: Path, capsys: Any
) -> None:
    cockpit = _load_cockpit()
    out = tmp_path / "cards.json"

    code = cockpit["main"](
        [
            "--cutoff",
            "2026-11-21",
            "--materiality",
            "1",
            "--currency",
            "USD",
            "--out",
            str(out),
            "--ledger",
            "postgres",
        ],
        store=_EmptyLedger(),
    )

    printed = capsys.readouterr().out
    assert code == 2
    assert not out.exists()
    assert "no facts in the ledger for engagement" in printed
    assert str(_demo_engagement_id()) in printed
    assert "cards " not in printed
