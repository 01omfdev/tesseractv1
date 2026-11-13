"""P5-13 — deterministic table proofs for a dump/restore comparison.

The live digest is the MD5 of the ordered ``row_to_json`` texts, one per row,
newline-joined. Ordering by primary key and rendering timestamps in UTC make the
digest reproducible on any instance holding the same rows. An empty table
digests to ``md5('')``.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable
from dataclasses import dataclass


class DrillMismatch(ValueError):
    """The restored instance does not hold the sourced rows."""


@dataclass(frozen=True)
class TableProof:
    rows: int
    digest: str


def digest_rows(rows: Iterable[str]) -> str:
    return hashlib.md5("\n".join(rows).encode("utf-8")).hexdigest()


def compare_table(name: str, source: TableProof, restored: TableProof) -> None:
    """Refuse a restored table whose row count or row digest differs."""
    if source.rows != restored.rows:
        raise DrillMismatch(
            f"{name}: row count differs, source {source.rows}, restored {restored.rows}"
        )
    if source.digest != restored.digest:
        raise DrillMismatch(
            f"{name}: row digest differs, source {source.digest}, restored {restored.digest}"
        )

# Backup drill scenarios configuration
DRILL_SCENARIOS = ["full", "incremental", "point_in_time", "disaster_recovery"]
