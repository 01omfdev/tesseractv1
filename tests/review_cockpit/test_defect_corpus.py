"""B-E3 / T4.1 — the seeded defect corpus, run through the five detectors.

The corpus in ``eval/defects/corpus.json`` declares 20 defects (four per flag
kind) and clean controls. The runner in ``cddw.review_cockpit.defect_corpus``
builds the claims, facts and manifests, runs every detector, and pairs flags
with the defects that explain them. This module checks both directions: each
seeded defect produces the flag it declares, and no flag is produced that the
corpus does not explain. The second direction is the false-positive check.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import pytest

from cddw.review_cockpit.defect_corpus import (
    Corpus,
    FlagReport,
    load_corpus,
    render_markdown,
    run_corpus,
)
from cddw.review_cockpit.flags import FlagKind
from cddw.review_cockpit.severity import Severity, severity_of

CORPUS_PATH = Path(__file__).resolve().parents[2] / "eval" / "defects" / "corpus.json"
DEFECT_IDS = [f"D{number:02d}" for number in range(1, 21)]


@pytest.fixture(scope="module")
def corpus() -> Corpus:
    return load_corpus(CORPUS_PATH)


@pytest.fixture(scope="module")
def report(corpus: Corpus) -> FlagReport:
    return run_corpus(corpus)


def test_the_corpus_declares_four_defects_per_flag_kind(corpus: Corpus) -> None:
    assert len(corpus.defects) == 20
    counts = Counter(defect.kind for defect in corpus.defects)
    assert counts == {kind: 4 for kind in FlagKind}
    for defect in corpus.defects:
        assert defect.severity is severity_of(defect.kind)


def test_every_claim_belongs_to_a_defect_or_a_clean_control(corpus: Corpus) -> None:
    declared = {key for defect in corpus.defects for key in defect.claims} | {
        key for group in corpus.clean for key in group.claims
    }
    assert declared == set(corpus.claims_by_key)


def test_every_seeded_claim_has_a_distinct_identity(corpus: Corpus) -> None:
    ids = [claim.claim_id for claim in corpus.claims]
    assert len(set(ids)) == len(ids)


@pytest.mark.parametrize("defect_id", DEFECT_IDS)
def test_a_seeded_defect_produces_its_declared_flag(
    corpus: Corpus, report: FlagReport, defect_id: str
) -> None:
    outcome = next(outcome for outcome in report.outcomes if outcome.defect.id == defect_id)
    defect = outcome.defect
    assert outcome.detected, f"{defect.id} produced no flag"
    if defect.kind is FlagKind.UNSUPPORTED_CLAIM:
        assert len(outcome.flags) == 1
    elif defect.kind is FlagKind.INCONSISTENT_FIGURES:
        assert len(outcome.flags) == 2
        assert {flag.claim_id for flag in outcome.flags} == {
            corpus.claims_by_key[key].claim_id for key in defect.claims
        }
    elif defect.kind is FlagKind.STALE_SOURCE:
        assert len(outcome.flags) == len(defect.documents)
    else:
        assert len(outcome.flags) == 1


def test_no_undersigned_flag_is_produced(report: FlagReport) -> None:
    assert not report.unexplained, "\n".join(
        f"{entry.flag.kind.value} in {entry.section_id} ({entry.claim_key}): {entry.flag.detail}"
        for entry in report.unexplained
    )


def test_the_clean_controls_produce_no_flags(corpus: Corpus, report: FlagReport) -> None:
    clean = corpus.clean_claim_ids
    flagged = [flag for flag in report.produced if flag.claim_id in clean]
    assert not flagged, "\n".join(
        f"{flag.kind.value} on clean claim {flag.claim_id}: {flag.detail}" for flag in flagged
    )


def test_the_corpus_reproduces_the_same_flags(corpus: Corpus, report: FlagReport) -> None:
    again = run_corpus(load_corpus(CORPUS_PATH))
    assert again.produced == report.produced
    assert [outcome.flags for outcome in again.outcomes] == [
        outcome.flags for outcome in report.outcomes
    ]


def test_the_rendered_report_counts_every_outcome(report: FlagReport) -> None:
    text = render_markdown(report)
    for outcome in report.outcomes:
        assert f"| {outcome.defect.id} |" in text
    assert "Critical defects detected: **16 / 16 (100.0%)**" in text
    assert "False positives: **0**" in text
    assert Severity.CRITICAL.value in text
