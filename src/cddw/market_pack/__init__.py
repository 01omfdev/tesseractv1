"""T2 — Market Pack: the market model and pack assembly."""

from .breakdown import (
    BreakdownError,
    GrowthStep,
    GrowthTable,
    SegmentMix,
    SegmentShare,
    growth_table,
    market_share,
    segment_mix,
)
from .deck import (
    CONTENT_LAYOUT,
    SOURCES_TITLE,
    TITLE_LAYOUT,
    DeckPlan,
    DeckPlanError,
    DeckSectionSpec,
    plan_deck,
    write_deck,
)
from .one_page import (
    PageBuild,
    PageError,
    PageIntegrityError,
    SelectedFact,
    SingleSelection,
    build_page,
)
from .pack import (
    DraftStatement,
    FactRef,
    MarketPack,
    PackSection,
    build_pack,
    statement_fact_ids,
)
from .partial import (
    PARTIAL_METRICS,
    PartialBuild,
    PartialPackError,
    PartialRow,
    build_partial_pack,
    partial_build_from_ledger,
)
from .sizing import (
    MARKET_METRIC,
    MarketSizing,
    SizingAssumption,
    SizingError,
    SizingGate,
    SizingMethod,
    size_market,
)

__all__ = [
    "CONTENT_LAYOUT",
    "MARKET_METRIC",
    "PARTIAL_METRICS",
    "SOURCES_TITLE",
    "TITLE_LAYOUT",
    "BreakdownError",
    "DeckPlan",
    "DeckPlanError",
    "DeckSectionSpec",
    "DraftStatement",
    "FactRef",
    "GrowthStep",
    "GrowthTable",
    "MarketPack",
    "MarketSizing",
    "PackSection",
    "PageBuild",
    "PageError",
    "PageIntegrityError",
    "PartialBuild",
    "PartialPackError",
    "PartialRow",
    "SegmentMix",
    "SegmentShare",
    "SelectedFact",
    "SingleSelection",
    "SizingAssumption",
    "SizingError",
    "SizingGate",
    "SizingMethod",
    "build_pack",
    "build_page",
    "build_partial_pack",
    "growth_table",
    "market_share",
    "partial_build_from_ledger",
    "plan_deck",
    "segment_mix",
    "size_market",
    "statement_fact_ids",
    "write_deck",
]

# Market pack module docstring
"""Market pack module for breakdown, deck, sizing, and pack assembly."""
