"""Stable fact identity: the same statement about the same source gets the same id.

A fact id is derived from what the fact says and where it says it — tenancy,
entity, metric, basis, period, value, unit and evidence location. Review state is
not identity: status, verification flags, confidence, scale, bbox, quote offsets,
extractor version, registry version and reviewer metadata are excluded, so
verifying, approving or re-reading a fact never mints a new identity.

Re-running an extraction over unchanged input therefore reproduces the same id;
a changed value, quote, page, locator or document produces a new one.
"""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from uuid import NAMESPACE_URL, UUID, uuid5

from .models import Fact


def _canonical_value(value: Decimal) -> str:
    if value == 0:
        return "0"
    return format(value.normalize(), "f")


def _canonical_date(value: date | None) -> str | None:
    return None if value is None else value.isoformat()


def identity_payload(fact: Fact) -> dict[str, object]:
    """The fields that decide which fact this is, in canonical form."""
    return {
        "client_id": str(fact.client_id),
        "engagement_id": str(fact.engagement_id),
        "entity_id": str(fact.entity_id),
        "metric_id": fact.metric_id,
        "basis": fact.basis.value,
        "period_start": _canonical_date(fact.period_start),
        "period_end": _canonical_date(fact.period_end),
        "instant": _canonical_date(fact.instant),
        "value": _canonical_value(fact.value),
        "unit": fact.unit.value,
        "currency": fact.currency,
        "source_doc_id": str(fact.source_doc_id),
        "source_page": fact.source_page,
        "source_locator": fact.source_locator,
        "quote": fact.quote,
    }


def derive_fact_id(fact: Fact) -> UUID:
    """The deterministic id for ``fact``; two runs over the same evidence agree."""
    encoded = json.dumps(identity_payload(fact), sort_keys=True, separators=(",", ":"))
    return uuid5(NAMESPACE_URL, "cddw:fact:" + encoded)


def with_derived_id(fact: Fact) -> Fact:
    """Return a copy of ``fact`` carrying its derived id; the input is unchanged."""
    return fact.model_copy(update={"fact_id": derive_fact_id(fact)})

# Identity consolidation with merge tracking
IDENTITY_MERGE_TRACKING = True
