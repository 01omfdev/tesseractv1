"""P5-13 — the table digest is deterministic and a mismatch is refused."""

from __future__ import annotations

import pytest

from cddw.governance.backup_drill import (
    DrillMismatch,
    TableProof,
    compare_table,
    digest_rows,
)

EMPTY_DIGEST = "d41d8cd98f00b204e9800998ecf8427e"
SAME = ("a" * 32, "b" * 32)


def test_the_same_rows_digest_the_same() -> None:
    rows = ('{"action": "approve"}', '{"action": "override"}')

    assert digest_rows(rows) == digest_rows(list(rows))


def test_an_empty_table_digests_to_md5_of_nothing() -> None:
    assert digest_rows([]) == EMPTY_DIGEST


def test_row_order_changes_the_digest() -> None:
    rows = ('{"row": 1}', '{"row": 2}')

    assert digest_rows(rows) != digest_rows(tuple(reversed(rows)))


def test_identical_proofs_pass() -> None:
    proof = TableProof(rows=2, digest=SAME[0])

    assert compare_table("fact", proof, proof) is None


def test_a_row_count_mismatch_is_refused() -> None:
    with pytest.raises(DrillMismatch) as raised:
        compare_table("fact", TableProof(13, SAME[0]), TableProof(12, SAME[0]))

    assert str(raised.value) == "fact: row count differs, source 13, restored 12"


def test_a_digest_mismatch_is_refused() -> None:
    with pytest.raises(DrillMismatch) as raised:
        compare_table("fact", TableProof(2, SAME[0]), TableProof(2, SAME[1]))

    assert str(raised.value) == (f"fact: row digest differs, source {SAME[0]}, restored {SAME[1]}")
