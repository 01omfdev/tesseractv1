from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .enums import Basis, ExtractionMethod, FactStatus, Unit

Scale = Literal[1, 1_000, 1_000_000, 1_000_000_000]

_PDF_METHODS = frozenset(
    {
        ExtractionMethod.TABLE,
        ExtractionMethod.TEXT,
        ExtractionMethod.VLM,
        ExtractionMethod.MANUAL,
    }
)

_APPROVED_STATUSES = frozenset({FactStatus.APPROVED, FactStatus.OVERRIDDEN})


class BBox(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    x0: float
    y0: float
    x1: float
    y1: float

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if not (self.x1 > self.x0 and self.y1 > self.y0):
            raise ValueError("bbox must satisfy x1 > x0 and y1 > y0")
        return self


class Fact(BaseModel):
    """One number with its provenance.

    ``value`` is stored in base units (currency units, count, percentage points,
    0-1 ratio, days); ``scale`` records only how the source presented it and is
    never used in arithmetic.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    fact_id: UUID
    client_id: UUID
    engagement_id: UUID
    entity_id: UUID
    metric_id: str = Field(pattern=r"^[a-z][a-z0-9_]{2,63}$")
    registry_version: int = Field(ge=1)

    period_start: date | None = None
    period_end: date | None = None
    instant: date | None = None

    value: Decimal = Field(allow_inf_nan=False)
    unit: Unit
    scale: Scale
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    basis: Basis

    source_doc_id: UUID
    source_page: int | None = Field(default=None, ge=1)
    source_locator: str | None = Field(default=None, min_length=1)
    quote: str | None = Field(default=None, min_length=1)
    quote_char_start: int | None = Field(default=None, ge=0)
    quote_char_end: int | None = Field(default=None, ge=1)
    bbox: BBox | None = None

    extraction_method: ExtractionMethod
    extractor_version: str = Field(min_length=1)

    verified_quote_on_page: bool | None = None
    verified_bbox_contains: bool | None = None
    verified_table_reconciles: bool | None = None
    verified_locator_resolves: bool | None = None

    confidence: Decimal | None = Field(default=None, ge=0, le=1)
    status: FactStatus = FactStatus.PROPOSED
    supersedes_fact_id: UUID | None = None

    created_at: datetime
    created_by: str = Field(min_length=1)

    @property
    def evidence_verified(self) -> bool:
        if self.extraction_method is ExtractionMethod.XBRL:
            return self.verified_locator_resolves is True
        if self.verified_quote_on_page is not True or self.verified_bbox_contains is not True:
            return False
        return not (
            self.extraction_method is ExtractionMethod.TABLE
            and self.verified_table_reconciles is False
        )

    @property
    def exportable(self) -> bool:
        return self.status in _APPROVED_STATUSES and self.evidence_verified

    @model_validator(mode="after")
    def _contract(self) -> Self:
        self._check_identity()
        self._check_evidence_shape()
        self._check_period()
        self._check_units()
        self._check_verification_applicability()
        self._check_approval()
        return self

    def _check_identity(self) -> None:
        if self.supersedes_fact_id == self.fact_id:
            raise ValueError("a fact cannot supersede itself")
        if self.created_at.tzinfo is None or self.created_at.utcoffset() is None:
            raise ValueError("created_at must be timezone-aware")

    def _check_evidence_shape(self) -> None:
        if self.extraction_method is ExtractionMethod.XBRL:
            if self.source_locator is None:
                raise ValueError("xbrl facts require source_locator")
            if any(
                v is not None
                for v in (
                    self.quote,
                    self.bbox,
                    self.quote_char_start,
                    self.quote_char_end,
                    self.verified_table_reconciles,
                )
            ):
                raise ValueError("xbrl facts carry a locator, not page evidence")
            return

        if self.extraction_method not in _PDF_METHODS:
            raise ValueError(f"unsupported extraction method {self.extraction_method}")
        if self.source_page is None:
            raise ValueError("pdf-derived facts require source_page")
        if self.quote is None or self.bbox is None:
            raise ValueError("pdf-derived facts require quote and bbox")
        if self.quote.strip() == "":
            raise ValueError("quote must not be blank")
        if self.quote_char_start is None or self.quote_char_end is None:
            raise ValueError("pdf-derived facts require quote character offsets")
        if self.quote_char_end <= self.quote_char_start:
            raise ValueError("quote_char_end must be greater than quote_char_start")
        if self.quote_char_end - self.quote_char_start != len(self.quote):
            raise ValueError("quote character offsets must span exactly the quote")

    def _check_period(self) -> None:
        if self.instant is not None:
            if self.period_start is not None or self.period_end is not None:
                raise ValueError("a fact has either an instant or a period, never both")
            return
        if self.period_start is None or self.period_end is None:
            raise ValueError("a fact requires either an instant or a full period")
        if self.period_start > self.period_end:
            raise ValueError("period_start must not be after period_end")

    def _check_units(self) -> None:
        if (self.unit is Unit.CURRENCY) != (self.currency is not None):
            raise ValueError("currency is required for, and only for, currency units")

    def _check_verification_applicability(self) -> None:
        if self.extraction_method is ExtractionMethod.XBRL:
            if self.verified_quote_on_page is not None or self.verified_bbox_contains is not None:
                raise ValueError("xbrl facts use verified_locator_resolves only")
            return
        if self.verified_locator_resolves is not None:
            raise ValueError("verified_locator_resolves applies to xbrl facts only")

    def _check_approval(self) -> None:
        if self.status in _APPROVED_STATUSES and not self.evidence_verified:
            raise ValueError("an approved fact must have passed its evidence checks")

# Model serialization with JSON schema validation
MODEL_JSON_SCHEMA_VALIDATION = True
