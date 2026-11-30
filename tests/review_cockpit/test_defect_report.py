"""P3-18 — the flag test is 100% on critical seeds and logs false positives."""

from __future__ import annotations

import importlib.util
import json
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from types import ModuleType

import pytest

from cddw.review_cockpit.defect_corpus import FlagReport, load_corpus, render_markdown, run_corpus

ROOT = Path(__file__).resolve().parents[2]
CORPUS_PATH = ROOT / "eval" / "defects" / "corpus.json"
SCRIPT_PATH = ROOT / "scripts" / "defect_report.py"


def _mutated(tmp_path: Path, mutate: Callable[[dict[str, object]], None]) -> Path:
    raw: dict[str, object] = json.loads(CORPUS_PATH.read_text(encoding="utf-8"))
    mutate(raw)
    path = tmp_path / "corpus.json"
    path.write_text(json.dumps(raw), encoding="utf-8")
    return path


def _fact_value(raw: dict[str, object], key: str, value: str) -> None:
    facts = raw["facts"]
    assert isinstance(facts, list)
    fact = next(item for item in facts if item["key"] == key)
    fact["value"] = value


def _claim_facts(raw: dict[str, object], key: str, facts: list[str]) -> None:
    claims = raw["claims"]
    assert isinstance(claims, list)
    claim = next(item for item in claims if item["key"] == key)
    claim["facts"] = facts


def _script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("defect_report", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def report() -> FlagReport:
    return run_corpus(load_corpus(CORPUS_PATH))


def test_all_sixteen_critical_defects_are_detected(report: FlagReport) -> None:
    assert report.critical_total == 16
    assert report.critical_detected == 16
    assert report.critical_rate == Decimal("100.0")
    assert report.missed == ()
    assert report.ok


def test_the_report_logs_no_false_positives(report: FlagReport) -> None:
    assert report.false_positives == ()
    assert len(report.produced) == 25


def test_the_markdown_states_the_rate_and_logs_both_lists(report: FlagReport) -> None:
    text = render_markdown(report)
    assert "Critical defects detected: **16 / 16 (100.0%)**" in text
    assert "| unsupported_claim | critical | 4 | 4 | 0 |" in text
    assert "| stale_source | warning | 4 | 4 | 0 |" in text
    assert "## Missed\n\nNone." in text
    assert "## False positives\n\nNone." in text


def test_a_supported_number_turns_its_defect_into_a_logged_miss(tmp_path: Path) -> None:
    path = _mutated(tmp_path, lambda raw: _fact_value(raw, "n1_sales", "1250"))
    report = run_corpus(load_corpus(path))

    assert [outcome.defect.id for outcome in report.missed] == ["D05"]
    assert report.critical_detected == 15
    assert report.critical_rate == Decimal("93.8")
    assert not report.ok
    assert report.false_positives == ()
    text = render_markdown(report)
    assert "Critical defects missed: **1**." in text
    assert "| D05 | number_without_source | critical | `n1_claim` | token `1250` |" in text


def test_a_flag_on_a_clean_control_is_logged_as_a_false_positive(tmp_path: Path) -> None:
    path = _mutated(tmp_path, lambda raw: _claim_facts(raw, "c1_claim", []))
    report = run_corpus(load_corpus(path))

    assert report.missed == ()
    assert len(report.false_positives) == 1
    (entry,) = report.false_positives
    assert entry.claim_key == "c1_claim"
    assert entry.section_id == "executive_summary"
    assert entry.on_clean_control
    assert entry.flag.kind.value == "unsupported_claim"
    assert not report.ok
    text = render_markdown(report)
    assert "False positives: **1**" in text
    assert "| unsupported_claim | `c1_claim` | executive_summary | yes |" in text


def test_the_script_writes_the_report_and_exits_zero(tmp_path: Path) -> None:
    out = tmp_path / "reports" / "p3-flags.md"
    code = _script().main(["--corpus", str(CORPUS_PATH), "--out", str(out)])
    assert code == 0
    text = out.read_text(encoding="utf-8")
    assert "Critical defects detected: **16 / 16 (100.0%)**" in text
    assert "False positives: **0**" in text


def test_the_script_exits_nonzero_on_a_miss(tmp_path: Path) -> None:
    path = _mutated(tmp_path, lambda raw: _fact_value(raw, "n1_sales", "1250"))
    code = _script().main(["--corpus", str(path), "--out", str(tmp_path / "out.md")])
    assert code == 1
