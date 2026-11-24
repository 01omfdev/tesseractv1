"""T2 - the interim one-page Market Pack for Intuit, FY2024-FY2026.

D3, the buyer's own XLSX model, is still open, so this page is deliberately a
house-template preview: three years of revenue, operating income and net income
from Intuit's filed 10-K, each traceable to the filed iXBRL document, plus any
single extra fact the founder selects at one of those period ends.

Only facts the filing actually tags are selected. Net income and operating income
are reported lines; gross profit is not tagged at the consolidated level, so it is
absent rather than derived, and segment revenue is absent because the fact
contract has no segment axis yet.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..source_ledger.documents import DocumentManifest, hash_file
from ..source_ledger.enums import Basis, ExtractionMethod, FactStatus, Unit
from ..source_ledger.identity import with_derived_id
from ..source_ledger.ixbrl import IxbrlDocument, IxbrlFact, parse_ixbrl
from ..source_ledger.models import Fact, Scale

SERIES: tuple[tuple[str, str, str], ...] = (
    ("revenue", "Revenue", "RevenueFromContractWithCustomerExcludingAssessedTax"),
    ("ebit", "Operating income", "OperatingIncomeLoss"),
    ("net_income", "Net income", "NetIncomeLoss"),
)
# The page's extra fact is fixed: a stored fact carries no concept, and the
# page must not read the filing to recover one.
LEDGER_SINGLES: tuple[tuple[str, str, str], ...] = (
    ("capex", "Capital expenditure", "PaymentsToAcquirePropertyPlantAndEquipment"),
)
YEARS = 3
_SCALES: dict[int, Scale] = {0: 1, 3: 1_000, 6: 1_000_000, 9: 1_000_000_000}


class PageError(ValueError):
    """The filing cannot supply this page."""


class PageIntegrityError(PageError):
    """The file no longer matches the manifest it is cited under."""


class MetricSeries(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    metric_id: str
    label: str
    concept: str
    facts: tuple[Fact, ...]

    @model_validator(mode="after")
    def _three_periods(self) -> MetricSeries:
        if len(self.facts) != YEARS:
            raise ValueError(f"{self.metric_id} needs exactly {YEARS} annual facts")
        periods = [(fact.period_start, fact.period_end) for fact in self.facts]
        if len(set(periods)) != YEARS:
            raise ValueError(f"{self.metric_id} repeats a period")
        if any(fact.metric_id != self.metric_id for fact in self.facts):
            raise ValueError("a series holds one metric")
        return self

    @property
    def values(self) -> tuple[Decimal, ...]:
        return tuple(fact.value for fact in self.facts)


class SingleSelection(BaseModel):
    """One extra fact the caller asks the page to carry, at one period end."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    metric_id: str = Field(pattern=r"^[a-z][a-z0-9_]{2,63}$")
    label: str = Field(min_length=1, max_length=80)
    concept: str = Field(min_length=1)
    period_end: date


class SelectedFact(BaseModel):
    """An extra fact selected at its period end, validated as ledger evidence."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    label: str = Field(min_length=1, max_length=80)
    concept: str = Field(min_length=1)
    fact: Fact

    @model_validator(mode="after")
    def _is_approved_xbrl(self) -> Self:
        if self.fact.extraction_method is not ExtractionMethod.XBRL:
            raise ValueError("a selected fact must come from XBRL")
        if self.fact.status is not FactStatus.APPROVED:
            raise ValueError("a selected fact must be approved")
        if not self.fact.source_locator:
            raise ValueError("a selected fact needs a source locator")
        if self.fact.period_end is None:
            raise ValueError("a selected fact needs a period end")
        return self


class PageBuild(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    filing: Path
    entity_name: str
    manifest: DocumentManifest
    source_note: str
    series: tuple[MetricSeries, ...]
    singles: tuple[SelectedFact, ...] = ()
    basis: Basis = Basis.REPORTED

    @model_validator(mode="after")
    def _one_basis(self) -> PageBuild:
        for fact in self.facts:
            if fact.basis is not self.basis:
                raise ValueError(
                    f"page_basis_mismatch: {fact.fact_id} is {fact.basis.value}; "
                    f"the page records {self.basis.value}"
                )
        return self

    @model_validator(mode="after")
    def _series_names(self) -> PageBuild:
        if tuple(item.metric_id for item in self.series) != tuple(item[0] for item in SERIES):
            raise ValueError("the page needs revenue, operating income and net income in order")
        ends = [tuple(fact.period_end for fact in item.facts) for item in self.series]
        if any(item != ends[0] for item in ends):
            raise ValueError("every series must cover the same periods")
        series_ids = {item.metric_id for item in self.series}
        single_ids = [item.fact.metric_id for item in self.singles]
        if any(metric in series_ids for metric in single_ids):
            raise ValueError("a single metric cannot repeat a series metric")
        if len(set(single_ids)) != len(single_ids):
            raise ValueError("single metrics must not repeat")
        if any(item.fact.period_end not in set(ends[0]) for item in self.singles):
            raise ValueError("a single's period end must be one of the page's periods")
        return self

    @property
    def periods(self) -> tuple[date, ...]:
        return tuple(
            fact.period_end for fact in self.series[0].facts if fact.period_end is not None
        )

    @property
    def facts(self) -> tuple[Fact, ...]:
        return tuple(fact for item in self.series for fact in item.facts) + tuple(
            item.fact for item in self.singles
        )


def _local_name(concept: str) -> str:
    return concept.rsplit(":", 1)[-1]


def basis_problem(facts: Iterable[Fact], basis: Basis) -> str | None:
    """The refusal message for a page that does not sit on one basis, or ``None``.

    A metric/period stored on two bases is refused by name even when one of
    them matches ``basis``: the ledger disagrees with itself, and picking the
    matching row would silently choose a side. Only after that does a row on
    another basis get its own ``unexpected_basis`` refusal. Neither case
    relabels or drops a row.
    """
    rows = tuple(facts)
    seen: dict[tuple[str, date | None, date | None], set[Basis]] = {}
    for fact in rows:
        key = (fact.metric_id, fact.period_end, fact.instant)
        seen.setdefault(key, set()).add(fact.basis)
    mixed = sorted({metric for (metric, _, _), found in seen.items() if len(found) > 1})
    if mixed:
        names = ", ".join(mixed)
        return f"mixed_basis: the ledger holds more than one basis for {names}"
    for fact in rows:
        if fact.basis is not basis:
            return (
                f"unexpected_basis: {fact.fact_id} is {fact.basis.value}; "
                f"the page is built from {basis.value} facts"
            )
    return None


def annual_facts(document: IxbrlDocument, concept: str) -> dict[date, IxbrlFact]:
    """The latest three consolidated annual USD facts for one concept.

    A concept tagged twice for one period with the same value is one fact; two
    different values for one period are refused rather than guessed.
    """
    grouped: dict[date, list[IxbrlFact]] = {}
    for fact in document.facts:
        if _local_name(fact.concept) != concept:
            continue
        if fact.dimensions or fact.unit != "USD":
            continue
        if fact.period_start is None or fact.period_end is None:
            continue
        if (fact.period_end - fact.period_start).days < 350:
            continue
        grouped.setdefault(fact.period_end, []).append(fact)

    ends = sorted(grouped)[-YEARS:]
    if len(ends) < YEARS:
        raise PageError(f"{concept}: fewer than {YEARS} annual USD facts in the filing")
    selected: dict[date, IxbrlFact] = {}
    for end in ends:
        group = sorted(grouped[end], key=lambda item: item.occurrence)
        if (
            len({item.value for item in group}) != 1
            or len({item.period_start for item in group}) != 1
        ):
            raise PageError(f"{concept} is ambiguous at {end}: the filing tags more than one value")
        selected[end] = group[0]
    return selected


def ledger_fact_from_ixbrl(
    source: IxbrlFact,
    *,
    metric_id: str,
    manifest: DocumentManifest,
    client_id: UUID,
    engagement_id: UUID,
    entity_id: UUID,
    registry_version: int,
    created_at: datetime,
    created_by: str,
) -> Fact:
    if source.period_start is None or source.period_end is None:
        raise PageError(f"{source.concept}: an annual fact needs both period endpoints")
    if source.instant is not None:
        raise PageError(f"{source.concept}: the page selects duration facts only")
    scale = _SCALES.get(source.scale or 0)
    if scale is None:
        raise PageError(f"{source.concept}: unsupported presentation scale {source.scale}")
    draft = Fact(
        fact_id=UUID(int=0),
        client_id=client_id,
        engagement_id=engagement_id,
        entity_id=entity_id,
        metric_id=metric_id,
        registry_version=registry_version,
        period_start=source.period_start,
        period_end=source.period_end,
        value=source.value,
        unit=Unit.CURRENCY,
        scale=scale,
        currency="USD",
        basis=Basis.REPORTED,
        source_doc_id=manifest.doc_id,
        source_locator=source.locator,
        extraction_method=ExtractionMethod.XBRL,
        extractor_version="ixbrl-1",
        verified_locator_resolves=True,
        status=FactStatus.APPROVED,
        created_at=created_at,
        created_by=created_by,
    )
    return with_derived_id(draft)


def build_page(
    *,
    filing: Path,
    entity_name: str,
    manifest: DocumentManifest,
    client_id: UUID,
    engagement_id: UUID,
    entity_id: UUID,
    registry_version: int,
    created_at: datetime,
    created_by: str,
    source_note: str,
    singles: tuple[SingleSelection, ...] = (),
) -> PageBuild:
    """Parse the filed document and select the nine cited facts plus any singles."""
    if manifest.media_type != "text/html":
        raise PageError("the one-page build needs the iXBRL/HTML manifest of the filing")
    sha256, _ = hash_file(filing)
    if sha256 != manifest.sha256:
        raise PageIntegrityError(f"{filing.name}: sha256 does not match the manifest")

    series_ids = {metric_id for metric_id, _, _ in SERIES}
    seen: set[str] = set()
    for selection in singles:
        if selection.metric_id in series_ids:
            raise PageError(f"{selection.metric_id}: a single cannot repeat a series metric")
        if selection.metric_id in seen:
            raise PageError(f"{selection.metric_id}: the single selection repeats")
        seen.add(selection.metric_id)

    document = parse_ixbrl(filing.read_bytes())
    series: list[MetricSeries] = []
    reference: tuple[date, ...] | None = None
    for metric_id, label, concept in SERIES:
        chosen = annual_facts(document, concept)
        ends = tuple(sorted(chosen))
        if reference is None:
            reference = ends
        elif ends != reference:
            raise PageError(f"{concept}: the filing does not cover the same three years")
        facts = tuple(
            ledger_fact_from_ixbrl(
                chosen[end],
                metric_id=metric_id,
                manifest=manifest,
                client_id=client_id,
                engagement_id=engagement_id,
                entity_id=entity_id,
                registry_version=registry_version,
                created_at=created_at,
                created_by=created_by,
            )
            for end in ends
        )
        series.append(MetricSeries(metric_id=metric_id, label=label, concept=concept, facts=facts))

    selected: list[SelectedFact] = []
    for selection in singles:
        if selection.period_end not in (reference or ()):
            raise PageError(
                f"{selection.metric_id}: {selection.period_end.isoformat()} "
                "is outside the page's years"
            )
        try:
            chosen = annual_facts(document, selection.concept)
        except PageError as error:
            raise PageError(f"{selection.metric_id}: {error}") from error
        source = chosen.get(selection.period_end)
        if source is None:
            raise PageError(
                f"{selection.metric_id}: the filing has no annual {selection.concept} at "
                f"{selection.period_end.isoformat()}"
            )
        fact = ledger_fact_from_ixbrl(
            source,
            metric_id=selection.metric_id,
            manifest=manifest,
            client_id=client_id,
            engagement_id=engagement_id,
            entity_id=entity_id,
            registry_version=registry_version,
            created_at=created_at,
            created_by=created_by,
        )
        millions = fact.value / Decimal(1_000_000)
        if millions != millions.to_integral_value():
            raise PageError(
                f"{selection.metric_id} {selection.period_end.isoformat()}: "
                f"{fact.value} is not a whole USD million; refusing to round"
            )
        selected.append(SelectedFact(label=selection.label, concept=selection.concept, fact=fact))

    return PageBuild(
        filing=filing,
        entity_name=entity_name,
        manifest=manifest,
        source_note=source_note,
        series=tuple(series),
        singles=tuple(selected),
        basis=Basis.REPORTED,
    )


def _ledger_end(fact: Fact) -> date:
    if fact.period_end is None:
        raise PageError(f"{fact.metric_id}: the stored fact has no period end")
    return fact.period_end


def page_build_from_ledger(
    facts: Iterable[Fact],
    *,
    engagement_id: UUID,
    doc_id: UUID,
    manifest: DocumentManifest,
    source_note: str,
    entity_name: str,
    basis: Basis = Basis.REPORTED,
    filing: Path | None = None,
    singles: tuple[tuple[str, str, str], ...] = LEDGER_SINGLES,
) -> PageBuild:
    """Assemble the page from stored facts; the filing is never opened.

    ``filing`` is carried on the build so verification can re-resolve locators;
    the number path reads only ``facts``. Every refusal names the metric or fact
    it is about: the caller cannot accidentally assemble a page from another
    engagement, another document, an unapproved row, a duplicated period, a
    second basis or a single outside the series' years. ``singles`` is the
    page's single-fact selection, matching ``LEDGER_SINGLES`` by default; a page
    with no single outside the three series passes ``()``.
    """
    if doc_id != manifest.doc_id:
        raise PageError(f"{doc_id}: the document id is not the manifest's")
    rows = tuple(facts)
    if not rows:
        raise PageError(f"engagement {engagement_id}: the ledger holds no facts")
    problem = basis_problem(rows, basis)
    if problem is not None:
        raise PageError(problem)
    for fact in rows:
        if fact.engagement_id != engagement_id:
            raise PageError(
                f"{fact.fact_id}: belongs to engagement {fact.engagement_id}, not {engagement_id}"
            )
        if fact.source_doc_id != doc_id:
            raise PageError(
                f"{fact.fact_id}: belongs to document {fact.source_doc_id}, not {doc_id}"
            )
        if fact.extraction_method is not ExtractionMethod.XBRL:
            raise PageError(f"{fact.fact_id}: is {fact.extraction_method.value}, not XBRL")
        if fact.status is not FactStatus.APPROVED:
            raise PageError(f"{fact.fact_id}: is {fact.status.value}, not approved")
        if not fact.exportable:
            raise PageError(f"{fact.fact_id}: is not exportable through the contract")

    grouped: dict[str, list[Fact]] = {}
    for fact in rows:
        grouped.setdefault(fact.metric_id, []).append(fact)

    series: list[MetricSeries] = []
    reference: tuple[date, ...] | None = None
    for metric_id, label, concept in SERIES:
        chosen = grouped.pop(metric_id, [])
        if not chosen:
            raise PageError(f"{metric_id}: the ledger holds no fact for this series")
        if len(chosen) != YEARS:
            raise PageError(
                f"{metric_id}: the ledger holds {len(chosen)} facts; a series needs {YEARS}"
            )
        ends = tuple(sorted(_ledger_end(fact) for fact in chosen))
        if len(set(ends)) != YEARS:
            raise PageError(f"{metric_id}: the ledger repeats a period")
        if reference is None:
            reference = ends
        elif ends != reference:
            raise PageError(
                f"{metric_id}: the ledger covers different periods from the other series"
            )
        ordered = tuple(sorted(chosen, key=_ledger_end))
        series.append(
            MetricSeries(metric_id=metric_id, label=label, concept=concept, facts=ordered)
        )

    single_rows: list[SelectedFact] = []
    for metric_id, label, concept in singles:
        chosen = grouped.pop(metric_id, [])
        if not chosen:
            raise PageError(f"{metric_id}: the ledger holds no fact for this single")
        if len(chosen) != 1:
            raise PageError(
                f"{metric_id}: the ledger holds {len(chosen)} facts; a single is one period"
            )
        fact = chosen[0]
        end = _ledger_end(fact)
        if reference is None or end not in reference:
            raise PageError(f"{metric_id}: {end.isoformat()} is outside the series' years")
        single_rows.append(SelectedFact(label=label, concept=concept, fact=fact))

    if grouped:
        names = ", ".join(sorted(grouped))
        raise PageError(f"{names}: the page has no series or single for this metric")

    return PageBuild(
        filing=filing if filing is not None else Path(manifest.filename),
        entity_name=entity_name,
        manifest=manifest,
        source_note=source_note,
        series=tuple(series),
        singles=tuple(single_rows),
        basis=basis,
    )

# Executive summary generator
EXEC_SUMMARY_FIELDS = ["total_value", "risk_score", "expires", "summary"]
