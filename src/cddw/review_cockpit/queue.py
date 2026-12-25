"""T4 — the review queue with filters (P3-16).

A queue filter narrows the cards by flag kind, section and severity. The three
dimensions are ANDed, values inside one dimension are ORed, and a card passes a
flag dimension if any of its flags does. An unfiltered dimension does not
constrain, so the empty filter is the whole deck. Facets count the deck once per
dimension value so the page can label its controls without recomputing rules in
JavaScript.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any, Self
from urllib.parse import parse_qs

from pydantic import BaseModel, ConfigDict, model_validator

from .cards import ClaimCard
from .flags import FlagKind
from .severity import Severity


class QueueFilterError(ValueError):
    """A query string asks for a filter the queue does not have."""


class QueueFilter(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    kinds: frozenset[FlagKind] = frozenset()
    sections: frozenset[str] = frozenset()
    severities: frozenset[Severity] = frozenset()

    @model_validator(mode="after")
    def _rules(self) -> Self:
        for section in self.sections:
            if (
                not section.strip()
                or section != section.strip()
                or "\n" in section
                or "\r" in section
            ):
                raise ValueError("a section filter must be a non-blank single-line name")
        return self

    @property
    def active(self) -> bool:
        return bool(self.kinds or self.sections or self.severities)

    def matches(self, card: ClaimCard) -> bool:
        if self.sections and card.section_id not in self.sections:
            return False
        if self.kinds and not any(flag.kind in self.kinds for flag in card.flags):
            return False
        if not self.severities:
            return True
        return any(flag.severity in self.severities for flag in card.flags)


def filter_cards(cards: Iterable[ClaimCard], criteria: QueueFilter) -> tuple[ClaimCard, ...]:
    return tuple(card for card in cards if criteria.matches(card))


@dataclass(frozen=True)
class QueueFacets:
    """Deck counts per dimension value, computed once over the whole deck."""

    kinds: tuple[tuple[FlagKind, int], ...]
    sections: tuple[tuple[str, int], ...]
    severities: tuple[tuple[Severity, int], ...]
    clean: int
    total: int

    def as_dict(self) -> dict[str, Any]:
        return {
            "kinds": {kind.value: count for kind, count in self.kinds},
            "sections": {section: count for section, count in self.sections},
            "severities": {severity.value: count for severity, count in self.severities},
            "clean": self.clean,
            "total": self.total,
        }


def queue_facets(cards: Iterable[ClaimCard]) -> QueueFacets:
    ordered = tuple(cards)
    kinds = {
        kind: sum(1 for card in ordered if any(flag.kind is kind for flag in card.flags))
        for kind in FlagKind
    }
    severities = {
        severity: sum(
            1 for card in ordered if any(flag.severity is severity for flag in card.flags)
        )
        for severity in Severity
    }
    sections = {
        section: sum(1 for card in ordered if card.section_id == section)
        for section in sorted({card.section_id for card in ordered})
    }
    clean = sum(1 for card in ordered if not card.flags)
    return QueueFacets(
        kinds=tuple(kinds.items()),
        sections=tuple(sections.items()),
        severities=tuple(severities.items()),
        clean=clean,
        total=len(ordered),
    )


_KINDS = ", ".join(kind.value for kind in FlagKind)
_SEVERITIES = ", ".join(severity.value for severity in Severity)


def parse_queue_filter(query: str) -> QueueFilter:
    params = parse_qs(query, keep_blank_values=True)
    unknown = set(params) - {"kind", "section", "severity"}
    if unknown:
        raise QueueFilterError("unknown filter(s): " + ", ".join(sorted(unknown)))

    kinds: set[FlagKind] = set()
    for raw in params.get("kind", []):
        try:
            kinds.add(FlagKind(raw))
        except ValueError:
            raise QueueFilterError(f"unknown flag kind {raw!r}; expected {_KINDS}") from None

    severities: set[Severity] = set()
    for raw in params.get("severity", []):
        try:
            severities.add(Severity(raw))
        except ValueError:
            raise QueueFilterError(f"unknown severity {raw!r}; expected {_SEVERITIES}") from None

    sections = set()
    for raw in params.get("section", []):
        if not raw.strip() or raw != raw.strip() or "\n" in raw or "\r" in raw:
            raise QueueFilterError("a section filter must be a non-blank single-line name")
        sections.add(raw)

    return QueueFilter(
        kinds=frozenset(kinds),
        sections=frozenset(sections),
        severities=frozenset(severities),
    )

# Queue priority scheduling with exponential backoff
QUEUE_SCHEDULING = "priority"
