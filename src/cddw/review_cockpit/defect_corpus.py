"""B-E3 / T4.1 — load the seeded defect corpus and measure the five flags.

`eval/defects/corpus.json` declares claims, facts, manifests and 20 seeded
defects. This module builds the product models from that file, runs the five
detectors once, and pairs every produced flag with the defect that declares it.
A defect with no matching flag is a miss; a flag with no declaring defect is a
false positive. The report keeps both lists so the test suite and the generated
report agree on what was measured.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Self
from uuid import NAMESPACE_URL, UUID, uuid5

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..analysis.seed import default_registry
from ..source_ledger import (
    Basis,
    DocumentManifest,
    ExtractionMethod,
    Fact,
    LicenceClass,
    TextLayerStats,
    Unit,
)
from .arithmetic import ArithmeticAssertion, ArithmeticKind
from .claims import Claim, new_claim
from .flags import (
    ClaimFlag,
    FlagKind,
    inconsistent_figures_flags,
    math_not_reconciled_flags,
    number_without_source_flags,
    stale_source_flags,
    unsupported_claim_flags,
)
from .numbers import numeric_tokens
from .severity import Severity, severity_of

_AUTHOR = "defect-corpus"
_KEY = r"^[a-z][a-z0-9_]*$"


class CorpusError(ValueError):
    """The corpus file is well formed on its own but inconsistent across entries."""


class _DocumentSpec(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    key: str = Field(pattern=_KEY)
    filename: str = Field(min_length=1)
    retrieved_at: datetime

    @model_validator(mode="after")
    def _rules(self) -> Self:
        if self.retrieved_at.tzinfo is None or self.retrieved_at.utcoffset() is None:
            raise ValueError("retrieved_at must be timezone-aware")
        return self


class _FactSpec(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    key: str = Field(pattern=_KEY)
    entity: str = Field(pattern=_KEY)
    metric_id: str = Field(pattern=r"^[a-z][a-z0-9_]{2,63}$")
    value: Decimal = Field(allow_inf_nan=False)
    unit: Unit
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    basis: Basis
    document: str = Field(pattern=_KEY)
    period_start: date
    period_end: date

    @model_validator(mode="after")
    def _rules(self) -> Self:
        if self.period_end < self.period_start:
            raise ValueError("period_end is before period_start")
        return self


class _MathSpec(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: ArithmeticKind
    facts: tuple[str, ...] = Field(min_length=2)
    stated: Decimal = Field(allow_inf_nan=False)
    tolerance: Decimal = Field(ge=0, allow_inf_nan=False)
    periods: int | None = Field(default=None, ge=1)


class _ClaimSpec(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    key: str = Field(pattern=_KEY)
    section_id: str = Field(min_length=1)
    assertion: str = Field(min_length=1)
    facts: tuple[str, ...] = ()
    math: tuple[_MathSpec, ...] = ()


class SeedDefect(BaseModel):
    """One declared defect and the evidence that identifies its flag."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str = Field(pattern=r"^D\d{2}$")
    kind: FlagKind
    severity: Severity
    claims: tuple[str, ...] = Field(min_length=1)
    token: str | None = Field(default=None, min_length=1)
    assertion_index: int | None = Field(default=None, ge=0)
    documents: tuple[str, ...] = ()
    note: str = Field(min_length=1)

    @model_validator(mode="after")
    def _rules(self) -> Self:
        if len(self.claims) != (2 if self.kind is FlagKind.INCONSISTENT_FIGURES else 1):
            raise ValueError("an inconsistency names two claims; every other defect names one")
        if self.kind is FlagKind.NUMBER_WITHOUT_SOURCE:
            if self.token is None:
                raise ValueError("a number defect names its token")
        elif self.token is not None:
            raise ValueError("only a number defect names a token")
        if self.kind is FlagKind.MATH_DOES_NOT_RECONCILE:
            if self.assertion_index is None:
                raise ValueError("a maths defect names its assertion index")
        elif self.assertion_index is not None:
            raise ValueError("only a maths defect names an assertion index")
        if self.kind is FlagKind.STALE_SOURCE:
            if not self.documents:
                raise ValueError("a stale-source defect names its documents")
        elif self.documents:
            raise ValueError("only a stale-source defect names documents")
        return self


class CleanGroup(BaseModel):
    """Claims seeded to be clean, with a note on the negative they exercise."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    claims: tuple[str, ...] = Field(min_length=1)
    note: str = Field(min_length=1)


class _CorpusFile(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    version: int = Field(ge=1)
    note: str = Field(min_length=1)
    cutoff: date
    created_at: datetime
    client_id: UUID
    engagement_id: UUID
    documents: tuple[_DocumentSpec, ...]
    missing_manifests: tuple[str, ...] = ()
    facts: tuple[_FactSpec, ...]
    claims: tuple[_ClaimSpec, ...]
    defects: tuple[SeedDefect, ...]
    clean: tuple[CleanGroup, ...]

    @model_validator(mode="after")
    def _rules(self) -> Self:
        if self.created_at.tzinfo is None or self.created_at.utcoffset() is None:
            raise ValueError("created_at must be timezone-aware")
        return self


@dataclass(frozen=True)
class Corpus:
    source: Path
    created_at: datetime
    client_id: UUID
    engagement_id: UUID
    cutoff: date
    claims: tuple[Claim, ...]
    claims_by_key: dict[str, Claim]
    facts: dict[UUID, Fact]
    manifests: dict[UUID, DocumentManifest]
    defects: tuple[SeedDefect, ...]
    clean: tuple[CleanGroup, ...]

    @property
    def clean_claim_ids(self) -> frozenset[UUID]:
        return frozenset(
            self.claims_by_key[key].claim_id for group in self.clean for key in group.claims
        )


def _doc_id(key: str) -> UUID:
    return uuid5(NAMESPACE_URL, "cddw:defect-corpus:doc:" + key)


def _fact_id(key: str) -> UUID:
    return uuid5(NAMESPACE_URL, "cddw:defect-corpus:fact:" + key)


def _entity_id(key: str) -> UUID:
    return uuid5(NAMESPACE_URL, "cddw:defect-corpus:entity:" + key)


def _manifest(item: _DocumentSpec, created_at: datetime) -> DocumentManifest:
    return DocumentManifest(
        doc_id=_doc_id(item.key),
        sha256=hashlib.sha256(item.key.encode()).hexdigest(),
        filename=item.filename,
        media_type="application/pdf",
        byte_size=1000,
        text_layer=TextLayerStats(
            page_count=1, pages_with_text=1, total_chars=100, threshold_chars=10
        ),
        retrieved_at=item.retrieved_at,
        licence_class=LicenceClass.PUBLIC,
        created_at=created_at,
        created_by=_AUTHOR,
    )


def _fact(item: _FactSpec, corpus: _CorpusFile) -> Fact:
    return Fact.model_validate(
        {
            "fact_id": _fact_id(item.key),
            "client_id": corpus.client_id,
            "engagement_id": corpus.engagement_id,
            "entity_id": _entity_id(item.entity),
            "metric_id": item.metric_id,
            "registry_version": 1,
            "period_start": item.period_start,
            "period_end": item.period_end,
            "value": item.value,
            "unit": item.unit,
            "scale": 1,
            "currency": item.currency,
            "basis": item.basis,
            "source_doc_id": _doc_id(item.document),
            "source_locator": (
                f"ixbrl:defect-corpus:{item.metric_id}|{item.period_start}|{item.period_end}"
            ),
            "extraction_method": ExtractionMethod.XBRL,
            "extractor_version": "defect-corpus-1",
            "created_at": corpus.created_at,
            "created_by": _AUTHOR,
        }
    )


def _assertion(item: _MathSpec) -> ArithmeticAssertion:
    return ArithmeticAssertion(
        kind=item.kind,
        fact_ids=tuple(_fact_id(key) for key in item.facts),
        stated=item.stated,
        tolerance=item.tolerance,
        periods=item.periods,
    )


def _claim(item: _ClaimSpec, corpus: _CorpusFile) -> Claim:
    return new_claim(
        client_id=corpus.client_id,
        engagement_id=corpus.engagement_id,
        section_id=item.section_id,
        assertion=item.assertion,
        fact_ids=[_fact_id(key) for key in item.facts],
        math=[_assertion(entry) for entry in item.math],
        created_at=corpus.created_at,
        created_by=_AUTHOR,
    )


def _duplicates(keys: list[str]) -> list[str]:
    seen: set[str] = set()
    repeated: list[str] = []
    for key in keys:
        if key in seen:
            repeated.append(key)
        seen.add(key)
    return repeated


def _check_references(raw: _CorpusFile, claims: dict[str, Claim]) -> None:
    for name, keys in (
        ("document", [doc.key for doc in raw.documents]),
        ("fact", [fact.key for fact in raw.facts]),
        ("claim", [claim.key for claim in raw.claims]),
        ("defect", [defect.id for defect in raw.defects]),
    ):
        repeated = _duplicates(keys)
        if repeated:
            raise CorpusError(f"repeated {name} key(s): {', '.join(repeated)}")
    documents = {doc.key for doc in raw.documents} | set(raw.missing_manifests)
    fact_keys = {fact.key for fact in raw.facts}
    for fact in raw.facts:
        if fact.document not in documents:
            raise CorpusError(f"fact {fact.key} cites unknown document {fact.document}")
    for spec in raw.claims:
        unknown = [key for key in spec.facts if key not in fact_keys]
        if unknown:
            raise CorpusError(f"claim {spec.key} cites unknown fact(s): {', '.join(unknown)}")
        for entry in spec.math:
            unlinked = [key for key in entry.facts if key not in spec.facts]
            if unlinked:
                raise CorpusError(
                    f"claim {spec.key} states maths over unlinked fact(s): {', '.join(unlinked)}"
                )
    defective = {key for defect in raw.defects for key in defect.claims}
    clean = {key for group in raw.clean for key in group.claims}
    declared = defective | clean
    overlap = defective & clean
    if overlap:
        raise CorpusError(
            f"claim(s) declared both defective and clean: {', '.join(sorted(overlap))}"
        )
    for defect in raw.defects:
        for key in defect.claims:
            if key not in claims:
                raise CorpusError(f"defect {defect.id} names unknown claim {key}")
        if defect.kind is FlagKind.STALE_SOURCE:
            unknown = [key for key in defect.documents if key not in documents]
            if unknown:
                raise CorpusError(
                    f"defect {defect.id} names unknown document(s): {', '.join(unknown)}"
                )
        if defect.kind is FlagKind.NUMBER_WITHOUT_SOURCE:
            texts = {token.text for token in numeric_tokens(claims[defect.claims[0]].assertion)}
            if defect.token not in texts:
                raise CorpusError(
                    f"defect {defect.id} token {defect.token!r} is not in the sentence"
                )
        if defect.kind is FlagKind.MATH_DOES_NOT_RECONCILE:
            maths = claims[defect.claims[0]].math
            if defect.assertion_index is None or defect.assertion_index >= len(maths):
                raise CorpusError(f"defect {defect.id} names a missing maths assertion")
    for group in raw.clean:
        for key in group.claims:
            if key not in claims:
                raise CorpusError(f"a clean group names unknown claim {key}")
    if not clean:
        raise CorpusError("no clean claim is declared")
    orphans = set(claims) - declared
    if orphans:
        raise CorpusError(
            f"claim(s) belong to no defect and no clean group: {', '.join(sorted(orphans))}"
        )


def load_corpus(path: Path) -> Corpus:
    """Read and cross-check the corpus file, then build the product models."""
    raw = _CorpusFile.model_validate(json.loads(path.read_text(encoding="utf-8")))
    manifests = {_doc_id(item.key): _manifest(item, raw.created_at) for item in raw.documents}
    facts = {_fact_id(item.key): _fact(item, raw) for item in raw.facts}
    claims = tuple(_claim(item, raw) for item in raw.claims)
    claims_by_key = {item.key: claim for item, claim in zip(raw.claims, claims, strict=True)}
    _check_references(raw, claims_by_key)
    return Corpus(
        source=path,
        created_at=raw.created_at,
        client_id=raw.client_id,
        engagement_id=raw.engagement_id,
        cutoff=raw.cutoff,
        claims=claims,
        claims_by_key=claims_by_key,
        facts=facts,
        manifests=manifests,
        defects=raw.defects,
        clean=raw.clean,
    )


def run_detectors(corpus: Corpus) -> tuple[ClaimFlag, ...]:
    registry = default_registry(published_at=corpus.created_at)
    return (
        unsupported_claim_flags(corpus.claims)
        + number_without_source_flags(corpus.claims, corpus.facts)
        + math_not_reconciled_flags(corpus.claims, corpus.facts)
        + inconsistent_figures_flags(corpus.claims, corpus.facts, registry)
        + stale_source_flags(corpus.claims, corpus.facts, corpus.manifests, corpus.cutoff)
    )


def _matching(
    corpus: Corpus,
    defect: SeedDefect,
    by_claim: dict[UUID, list[ClaimFlag]],
) -> tuple[ClaimFlag, ...]:
    claim_ids = [corpus.claims_by_key[key].claim_id for key in defect.claims]
    own = [flag for flag in by_claim.get(claim_ids[0], ()) if flag.kind is defect.kind]
    if defect.kind is FlagKind.UNSUPPORTED_CLAIM:
        return tuple(own)
    if defect.kind is FlagKind.NUMBER_WITHOUT_SOURCE:
        return tuple(flag for flag in own if flag.token == defect.token)
    if defect.kind is FlagKind.MATH_DOES_NOT_RECONCILE:
        return tuple(flag for flag in own if flag.assertion_index == defect.assertion_index)
    if defect.kind is FlagKind.INCONSISTENT_FIGURES:
        other = claim_ids[1]
        return tuple(
            [flag for flag in own if flag.related_claim_id == other]
            + [
                flag
                for flag in by_claim.get(other, ())
                if flag.kind is defect.kind and flag.related_claim_id == claim_ids[0]
            ]
        )
    docs = {_doc_id(key) for key in defect.documents}
    return tuple(flag for flag in own if flag.source_doc_id in docs)


@dataclass(frozen=True)
class DefectOutcome:
    defect: SeedDefect
    flags: tuple[ClaimFlag, ...]

    @property
    def detected(self) -> bool:
        return bool(self.flags)


@dataclass(frozen=True)
class UnexplainedFlag:
    flag: ClaimFlag
    claim_key: str
    section_id: str
    on_clean_control: bool


@dataclass(frozen=True)
class FlagReport:
    corpus: Corpus
    produced: tuple[ClaimFlag, ...]
    outcomes: tuple[DefectOutcome, ...]
    unexplained: tuple[UnexplainedFlag, ...]

    @property
    def missed(self) -> tuple[DefectOutcome, ...]:
        return tuple(outcome for outcome in self.outcomes if not outcome.detected)

    @property
    def false_positives(self) -> tuple[UnexplainedFlag, ...]:
        return self.unexplained

    @property
    def critical_total(self) -> int:
        return sum(1 for outcome in self.outcomes if outcome.defect.severity is Severity.CRITICAL)

    @property
    def critical_detected(self) -> int:
        return sum(
            1
            for outcome in self.outcomes
            if outcome.defect.severity is Severity.CRITICAL and outcome.detected
        )

    @property
    def critical_rate(self) -> Decimal:
        if self.critical_total == 0:
            return Decimal(0)
        share = Decimal(self.critical_detected) / Decimal(self.critical_total) * 100
        return share.quantize(Decimal("0.1"))

    @property
    def ok(self) -> bool:
        return not self.missed and not self.false_positives


def run_corpus(corpus: Corpus) -> FlagReport:
    """Run the five detectors and pair every flag with a declaring defect."""
    produced = run_detectors(corpus)
    by_claim: dict[UUID, list[ClaimFlag]] = {}
    for flag in produced:
        by_claim.setdefault(flag.claim_id, []).append(flag)
    outcomes = tuple(
        DefectOutcome(defect=defect, flags=_matching(corpus, defect, by_claim))
        for defect in corpus.defects
    )
    explained = {flag.flag_id for outcome in outcomes for flag in outcome.flags}
    keys = {claim.claim_id: key for key, claim in corpus.claims_by_key.items()}
    sections = {claim.claim_id: claim.section_id for claim in corpus.claims}
    clean = corpus.clean_claim_ids
    unexplained = tuple(
        UnexplainedFlag(
            flag=flag,
            claim_key=keys[flag.claim_id],
            section_id=sections[flag.claim_id],
            on_clean_control=flag.claim_id in clean,
        )
        for flag in produced
        if flag.flag_id not in explained
    )
    return FlagReport(
        corpus=corpus,
        produced=produced,
        outcomes=outcomes,
        unexplained=unexplained,
    )


def _evidence(defect: SeedDefect) -> str:
    if defect.token is not None:
        return f"token `{defect.token}`"
    if defect.assertion_index is not None:
        return f"assertion {defect.assertion_index}"
    if defect.documents:
        return ", ".join(f"`{key}`" for key in defect.documents)
    if defect.kind is FlagKind.INCONSISTENT_FIGURES:
        return f"paired with `{defect.claims[1]}`"
    return "-"


def render_markdown(
    report: FlagReport,
    *,
    generated_at: datetime | None = None,
    corpus_label: str | None = None,
) -> str:
    """The persisted flag test: detection per kind, misses and false positives."""
    stamp = generated_at if generated_at is not None else datetime.now(UTC)
    label = corpus_label if corpus_label is not None else report.corpus.source.as_posix()
    critical_missed = sum(
        1 for outcome in report.missed if outcome.defect.severity is Severity.CRITICAL
    )
    lines = [
        "# T4 flag test - seeded defect corpus",
        "",
        f"Corpus: `{label}`",
        f"Generated: {stamp.isoformat(timespec='seconds')}",
        "",
        f"Critical defects detected: **{report.critical_detected} / {report.critical_total} "
        f"({report.critical_rate}%)** - M9 target 100%.",
        f"Critical defects missed: **{critical_missed}**.",
        f"False positives: **{len(report.false_positives)}** "
        "(flags no seeded defect explains; logged, never ignored).",
        "",
        "## By flag kind",
        "",
        "| Flag kind | Severity | Seeded | Detected | Missed |",
        "|---|---|---:|---:|---:|",
    ]
    for kind in FlagKind:
        outcomes = [outcome for outcome in report.outcomes if outcome.defect.kind is kind]
        detected = sum(1 for outcome in outcomes if outcome.detected)
        lines.append(
            f"| {kind.value} | {severity_of(kind).value} | {len(outcomes)} | "
            f"{detected} | {len(outcomes) - detected} |"
        )
    lines += [
        "",
        "## Detected",
        "",
        "| Defect | Kind | Severity | Claim(s) | Expected evidence |",
        "|---|---|---|---|---|",
    ]
    for outcome in report.outcomes:
        if not outcome.detected:
            continue
        defect = outcome.defect
        lines.append(
            f"| {defect.id} | {defect.kind.value} | {defect.severity.value} | "
            f"{', '.join(f'`{key}`' for key in defect.claims)} | {_evidence(defect)} |"
        )
    lines += ["", "## Missed", ""]
    if not report.missed:
        lines.append("None.")
    else:
        lines += [
            "| Defect | Kind | Severity | Claim(s) | Expected evidence |",
            "|---|---|---|---|---|",
        ]
        for outcome in report.missed:
            defect = outcome.defect
            lines.append(
                f"| {defect.id} | {defect.kind.value} | {defect.severity.value} | "
                f"{', '.join(f'`{key}`' for key in defect.claims)} | {_evidence(defect)} |"
            )
    lines += ["", "## False positives", ""]
    if not report.false_positives:
        lines.append("None.")
    else:
        lines += [
            "| Flag kind | Claim | Section | On clean control | Detail |",
            "|---|---|---|---|---|",
        ]
        for entry in report.false_positives:
            lines.append(
                f"| {entry.flag.kind.value} | `{entry.claim_key}` | {entry.section_id} | "
                f"{'yes' if entry.on_clean_control else 'no'} | {entry.flag.detail} |"
            )
    lines.append("")
    return "\n".join(lines)

# Defect corpus triage with priority scoring
DEFECT_TRIAGE_SCORING = ["impact", "frequency", "age"]
