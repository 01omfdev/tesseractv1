"""P1-20 live seeding — idempotence, the equality refusal and the engagement query.

The 23 facts the cockpit's deck cites (13 PDF page facts and 10 XBRL facts) are
rebuilt by their builders and stored in the live ``fact`` table. A skip means the
connection file or the filings are absent and is not evidence. The seeded rows
are the ledger's content: these tests never delete or edit them. The changed-row
case is exercised on an in-memory copy.
"""

from __future__ import annotations

import importlib.util
import os
import sys
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest

from cddw.source_ledger.pgstore import PgFactStore, PgStoreError

ROOT = Path(__file__).resolve().parents[2]
_SCRIPT = ROOT / "scripts" / "p1_seed_live.py"
URL_FILE = Path(os.environ.get("USERPROFILE", str(Path.home()))) / ".cddw" / "pg.url"


def _load_seed() -> Any:
    spec = importlib.util.spec_from_file_location("cddw_p1_seed_for_test", _SCRIPT)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {_SCRIPT}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="session")
def seed_module() -> Any:
    if not URL_FILE.is_file():
        pytest.skip(f"no {URL_FILE.name} at {URL_FILE.parent}; a skip is not evidence")
    return _load_seed()


@pytest.fixture(scope="session")
def build_state(seed_module: Any) -> Any:
    try:
        return seed_module.build()
    except seed_module.SeedError as exc:
        pytest.skip(f"the rendition or ledger is unavailable: {exc}")


@pytest.fixture(scope="session")
def seeded(seed_module: Any, build_state: Any) -> Any:
    store = PgFactStore()
    try:
        results = seed_module.seed(build_state, store)
    except PgStoreError as exc:
        pytest.skip(f"the live ledger is unavailable: {exc}")
    assert len(results) == seed_module.EXPECTED_FACTS
    return store


def test_seeding_twice_writes_nothing_the_second_time(
    seed_module: Any, build_state: Any, seeded: Any
) -> None:
    again = seed_module.seed(build_state, seeded)

    assert len(again) == seed_module.EXPECTED_FACTS
    assert [item.written for item in again] == [False] * seed_module.EXPECTED_FACTS
    # The table now also holds other companies' rows; the exact count is this engagement's.
    engagement_id = build_state.facts[0].fact.engagement_id
    assert len(seeded.for_engagement(engagement_id)) == seed_module.EXPECTED_FACTS


def test_a_changed_row_fails_the_equality_check(
    seed_module: Any, build_state: Any, seeded: Any
) -> None:
    item = build_state.facts[0]
    stored = seeded.get(item.fact.fact_id)
    assert stored is not None

    altered = stored.model_copy(update={"value": stored.value + Decimal("1")})
    expected = seed_module.expected_fact(build_state, item)

    with pytest.raises(seed_module.SeedError, match="value"):
        seed_module.require_same(altered, expected)


def test_the_demo_engagement_returns_all_23_rows(
    seed_module: Any, build_state: Any, seeded: Any
) -> None:
    engagement_id = build_state.facts[0].fact.engagement_id
    rows = seeded.for_engagement(engagement_id)

    assert len(rows) == seed_module.EXPECTED_FACTS
    assert {row.fact_id for row in rows} == {item.fact.fact_id for item in build_state.facts}
    assert [str(row.fact_id) for row in rows] == sorted(str(row.fact_id) for row in rows)


def test_an_unknown_engagement_returns_no_rows(seeded: Any) -> None:
    assert seeded.for_engagement(UUID(int=123456789)) == ()
