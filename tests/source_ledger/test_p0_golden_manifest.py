"""P0-14 — the golden manifest resolves every entry, and refuses two failures.

The refusal tests build a two-page index in memory; the resolvability test reads
the committed manifest and the saved indices on disk. No database is touched.
"""

from __future__ import annotations

import json
import runpy
from datetime import UTC, datetime
from pathlib import Path

import pytest

from cddw.source_ledger import DocumentIndex, PageIndex
from cddw.source_ledger.documents import doc_id_for

ROOT = Path(__file__).resolve().parents[2]
_GOLDEN = runpy.run_path(str(ROOT / "scripts" / "p0_golden_manifest.py"))
Entry = _GOLDEN["Entry"]
GoldenError = _GOLDEN["GoldenError"]
TOTAL = _GOLDEN["TOTAL"]
check_entry = _GOLDEN["check_entry"]
load_indices = _GOLDEN["load_indices"]
page_digest = _GOLDEN["page_digest"]
verify = _GOLDEN["verify"]

NOW = datetime(2026, 11, 23, 12, 0, tzinfo=UTC)
SHA = "a" * 64


def index_of(texts: list[str]) -> DocumentIndex:
    return DocumentIndex(
        doc_id=doc_id_for(SHA),
        sha256=SHA,
        pages=tuple(
            PageIndex(page_number=number, width=612.0, height=792.0, text=text)
            for number, text in enumerate(texts, 1)
        ),
        created_at=NOW,
    )


def test_a_missing_page_is_refused_by_name() -> None:
    index = index_of(["Revenue was 1,234 million.", "Note 3."])

    with pytest.raises(GoldenError, match=r"report.pdf: page 3 is not in the index 1\.\.2"):
        check_entry(Entry("report.pdf", 3, page_digest("x"), SHA), {"report.pdf": index})


def test_a_changed_page_hash_is_refused_by_name() -> None:
    index = index_of(["Revenue was 1,234 million.", "Note 3."])

    with pytest.raises(GoldenError, match=r"report.pdf page 1: page sha256 does not match"):
        check_entry(Entry("report.pdf", 1, "0" * 64, SHA), {"report.pdf": index})


def test_a_changed_document_hash_is_refused_by_name() -> None:
    index = index_of(["Revenue was 1,234 million."])
    entry = Entry("report.pdf", 1, page_digest("Revenue was 1,234 million."), "b" * 64)

    with pytest.raises(
        GoldenError, match=r"report.pdf: document sha256 does not match the manifest"
    ):
        check_entry(entry, {"report.pdf": index})


def test_the_committed_manifest_has_200_resolvable_entries() -> None:
    data = json.loads((ROOT / "eval" / "golden" / "manifest.json").read_text(encoding="utf-8"))
    entries = tuple(Entry(**row) for row in data["entries"])
    indices = load_indices()

    verify(entries, indices)

    assert len(entries) == TOTAL
    assert {entry.document for entry in entries} == set(indices)
