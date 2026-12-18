"""T4 — the review deck: one assembly of claims, the five flags and cards.

The detectors and the card builder each have a single owner; this module only
runs them in one place over one deck of claims and keeps the result in a fixed
order. No detection or proposal rule lives here.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from uuid import UUID

from ..analysis.registry import MetricRegistry
from ..source_ledger.documents import DocumentManifest
from ..source_ledger.models import Fact
from .cards import ClaimCard, build_cards
from .claims import Claim
from .flags import (
    ClaimFlag,
    inconsistent_figures_flags,
    math_not_reconciled_flags,
    number_without_source_flags,
    stale_source_flags,
    unsupported_claim_flags,
)
from .severity import MaterialityPolicy


@dataclass(frozen=True)
class ReviewDeck:
    """The claims under review, every flag raised on them, and their cards."""

    claims: tuple[Claim, ...]
    flags: tuple[ClaimFlag, ...]
    cards: tuple[ClaimCard, ...]


def build_deck(
    claims: Iterable[Claim],
    *,
    facts: Mapping[UUID, Fact],
    manifests: Mapping[UUID, DocumentManifest],
    registry: MetricRegistry,
    policy: MaterialityPolicy,
    cutoff: date,
) -> ReviewDeck:
    """Run the five detectors over one claim set and build the cards."""
    unique = {claim.claim_id: claim for claim in claims}
    ordered = tuple(sorted(unique.values(), key=lambda claim: str(claim.claim_id)))
    found = (
        *unsupported_claim_flags(ordered),
        *number_without_source_flags(ordered, facts),
        *math_not_reconciled_flags(ordered, facts),
        *inconsistent_figures_flags(ordered, facts, registry),
        *stale_source_flags(ordered, facts, manifests, cutoff),
    )
    flags = tuple(
        sorted(
            {flag.flag_id: flag for flag in found}.values(),
            key=lambda flag: str(flag.flag_id),
        )
    )
    cards = build_cards(ordered, flags, facts, manifests, policy)
    return ReviewDeck(claims=ordered, flags=flags, cards=cards)

# Deck builder with card selection algorithm
DECK_SELECTION_ALGORITHM = "greedy"
