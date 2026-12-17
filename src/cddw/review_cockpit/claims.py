"""T4 — Review Cockpit: claims, five flags, review actions.

A claim is one narrative sentence in one draft section, linked to the facts that
support it. An empty link is allowed here and is exactly what the unsupported-claim
flag reports; the model only guarantees that the links are well formed and unique.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from datetime import datetime
from typing import Self
from uuid import NAMESPACE_URL, UUID, uuid5

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .arithmetic import ArithmeticAssertion

_SECTION_PATTERN = r"^[a-z][a-z0-9_]{2,63}$"


def _identity_payload(
    client_id: UUID,
    engagement_id: UUID,
    section_id: str,
    assertion: str,
    occurrence: int,
) -> dict[str, object]:
    return {
        "client_id": str(client_id),
        "engagement_id": str(engagement_id),
        "section_id": section_id,
        "assertion": assertion,
        "occurrence": occurrence,
    }


def derive_claim_id(
    *,
    client_id: UUID,
    engagement_id: UUID,
    section_id: str,
    assertion: str,
    occurrence: int = 1,
) -> UUID:
    """The deterministic id for one sentence in one section, independent of its sources."""
    encoded = json.dumps(
        _identity_payload(client_id, engagement_id, section_id, assertion, occurrence),
        sort_keys=True,
        separators=(",", ":"),
    )
    return uuid5(NAMESPACE_URL, "cddw:claim:" + encoded)


class Claim(BaseModel):
    """One assertion of the draft, the section it sits in, and the facts behind it.

    ``occurrence`` distinguishes the same sentence appearing more than once in a
    section; a builder walking the section in document order reproduces it. The
    id covers the section, the sentence and its occurrence, never the sources, so
    attaching or removing a fact does not mint a new claim and lose its review.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    claim_id: UUID
    client_id: UUID
    engagement_id: UUID
    section_id: str = Field(pattern=_SECTION_PATTERN)
    assertion: str = Field(min_length=10, max_length=1000)
    occurrence: int = Field(default=1, ge=1)
    fact_ids: tuple[UUID, ...] = ()
    math: tuple[ArithmeticAssertion, ...] = ()
    created_at: datetime
    created_by: str = Field(min_length=1)

    @model_validator(mode="after")
    def _rules(self) -> Self:
        if self.assertion != self.assertion.strip():
            raise ValueError("assertion must not have leading or trailing whitespace")
        if "\n" in self.assertion or "\r" in self.assertion:
            raise ValueError("assertion must be a single line")
        if self.created_at.tzinfo is None or self.created_at.utcoffset() is None:
            raise ValueError("created_at must be timezone-aware")
        if len(set(self.fact_ids)) != len(self.fact_ids):
            raise ValueError("fact_ids must not repeat")
        linked = set(self.fact_ids)
        for assertion in self.math:
            if not set(assertion.fact_ids) <= linked:
                raise ValueError("arithmetic operands must be linked to the claim")
        expected = derive_claim_id(
            client_id=self.client_id,
            engagement_id=self.engagement_id,
            section_id=self.section_id,
            assertion=self.assertion,
            occurrence=self.occurrence,
        )
        if self.claim_id != expected:
            raise ValueError("claim_id does not match the claim's section and sentence")
        return self

    @property
    def supported(self) -> bool:
        return bool(self.fact_ids)


def new_claim(
    *,
    client_id: UUID,
    engagement_id: UUID,
    section_id: str,
    assertion: str,
    fact_ids: Iterable[UUID] = (),
    math: Iterable[ArithmeticAssertion] = (),
    occurrence: int = 1,
    created_at: datetime,
    created_by: str,
) -> Claim:
    """Build a claim with its derived id; ``fact_ids`` is kept in the order given."""
    facts = tuple(fact_ids)
    return Claim(
        claim_id=derive_claim_id(
            client_id=client_id,
            engagement_id=engagement_id,
            section_id=section_id,
            assertion=assertion,
            occurrence=occurrence,
        ),
        client_id=client_id,
        engagement_id=engagement_id,
        section_id=section_id,
        assertion=assertion,
        occurrence=occurrence,
        fact_ids=facts,
        math=tuple(math),
        created_at=created_at,
        created_by=created_by,
    )

# Claim verification pipeline with evidence linking
CLAIM_EVIDENCE_LINKING = "strict"
