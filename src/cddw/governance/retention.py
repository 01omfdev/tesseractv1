"""P5-09 — retain facts by policy, delete inside one verified transaction.

A policy maps a data class to a positive retention period. Only the ``fact``
table is supported; the audit journal is append-only and refused by name, as is
any unknown class. A plan is built from fact ages and an empty plan is a
refusal. ``apply`` runs one SQL transaction through a runner: it disables the
published-fact guard, deletes the planned ids, re-enables the guard, and raises
inside the transaction unless no planned id survives, no fact older than the
cutoff survives (strict mode), every row outside the plan is unchanged (scoped
mode), and the trigger reads ``O``. Only then does it commit; a raised check
aborts the transaction and rolls the delete back. Strict mode is the production
default; scoped mode exists so a drill can run beside real facts that are older
than the cutoff yet outside its plan. Counts and digests are read from the
database, not from the plan.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Any, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from ..source_ledger.documents import doc_id_for
from ..source_ledger.enums import Basis, ExtractionMethod, FactStatus, Unit
from ..source_ledger.identity import with_derived_id
from ..source_ledger.index import DocumentIndex, PageIndex
from ..source_ledger.models import Fact

FACT_CLASS = "fact"
AUDIT_CLASS = "audit_action_journal"
SUPPORTED_CLASSES = frozenset({FACT_CLASS})
PROBE_AGE_DAYS = 10
DRILL_CREATED_BY = "p5-retention-drill"

_TABLE_DIGEST = "md5(coalesce(string_agg(row_to_json(t)::text, E'\\n' ORDER BY fact_id), ''))"


class RetentionError(ValueError):
    """The retention request is refused before or during the transaction."""


class RetentionPolicyError(RetentionError):
    """The policy is missing, incomplete, duplicated or not allowed."""


class RetentionVerificationError(RetentionError):
    """The database state after deletion does not satisfy the policy."""


class RetentionFailed(RetentionError):
    """The transaction aborted; the database reports why."""


RetentionDays = Annotated[int, Field(strict=True, gt=0)]


class RetentionPolicy(BaseModel):
    """A frozen class -> retention_days policy. There is no default period."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    classes: dict[str, RetentionDays] = Field(min_length=1)

    @field_validator("classes")
    @classmethod
    def _known_classes(cls, value: dict[str, int]) -> dict[str, int]:
        for name in value:
            if name == AUDIT_CLASS:
                raise ValueError("the audit journal is append-only and cannot be a retention class")
            if name not in SUPPORTED_CLASSES:
                raise ValueError(f"unknown data class {name!r}")
        return value

    def days_for(self, data_class: str) -> int:
        try:
            return self.classes[data_class]
        except KeyError as exc:
            raise RetentionPolicyError(f"{data_class}: no retention period in the policy") from exc


def _no_duplicate_classes(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise RetentionPolicyError(f"duplicate data class {key!r}")
        result[key] = value
    return result


def _first_error(error: ValidationError) -> str:
    messages = error.errors()
    if not messages:
        return str(error)
    first = messages[0]
    location = ".".join(str(part) for part in first["loc"])
    return f"{location}: {first['msg']}" if location else str(first["msg"])


def load_policy(path: Path) -> RetentionPolicy:
    """Read and validate a policy file; a duplicate class anywhere is refused."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise RetentionPolicyError(f"no readable retention policy at {path}") from exc
    if not text.strip():
        raise RetentionPolicyError("the retention policy is empty")
    try:
        payload = json.loads(text, object_pairs_hook=_no_duplicate_classes)
    except RetentionPolicyError:
        raise
    except json.JSONDecodeError as exc:
        raise RetentionPolicyError(f"the retention policy is not valid JSON: {exc.msg}") from exc
    try:
        return RetentionPolicy.model_validate(payload)
    except ValidationError as exc:
        raise RetentionPolicyError(_first_error(exc)) from exc


def parse_as_of(text: str) -> datetime:
    """Parse and require an aware ISO 8601 instant; a naive value is refused."""
    try:
        value = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise RetentionError(f"as-of is not an ISO 8601 timestamp: {text!r}") from exc
    if value.tzinfo is None or value.utcoffset() is None:
        raise RetentionError("as-of needs a timezone; a naive timestamp is refused")
    return value


@dataclass(frozen=True)
class FactAge:
    fact_id: UUID
    created_at: datetime


class RetentionPlan(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    data_class: str = FACT_CLASS
    as_of: datetime
    cutoff: datetime
    retention_days: int = Field(strict=True, gt=0)
    fact_ids: tuple[UUID, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _shape(self) -> Self:
        if self.data_class != FACT_CLASS:
            raise ValueError(f"only the {FACT_CLASS} class is supported")
        if self.as_of.tzinfo is None or self.as_of.utcoffset() is None:
            raise ValueError("as_of must be timezone-aware")
        if self.cutoff.tzinfo is None or self.cutoff.utcoffset() is None:
            raise ValueError("cutoff must be timezone-aware")
        if self.cutoff != self.as_of - timedelta(days=self.retention_days):
            raise ValueError("the cutoff does not match the policy period")
        if len(set(self.fact_ids)) != len(self.fact_ids):
            raise ValueError("a fact id repeats in the plan")
        if tuple(sorted(self.fact_ids, key=str)) != self.fact_ids:
            raise ValueError("plan ids must be sorted")
        return self


def plan(policy: RetentionPolicy, as_of: datetime, ages: Iterable[FactAge]) -> RetentionPlan:
    """Select every fact older than the class cutoff; an empty selection is refused."""
    if as_of.tzinfo is None or as_of.utcoffset() is None:
        raise RetentionError("as_of must be timezone-aware; a naive cutoff is refused")
    days = policy.days_for(FACT_CLASS)
    cutoff = as_of - timedelta(days=days)
    selected: set[UUID] = set()
    for age in ages:
        if age.created_at.tzinfo is None or age.created_at.utcoffset() is None:
            raise RetentionError(f"{age.fact_id}: created_at is naive; refusing to guess its age")
        if age.created_at < cutoff:
            selected.add(age.fact_id)
    if not selected:
        raise RetentionError(f"nothing to delete for {FACT_CLASS} before {cutoff.isoformat()}")
    return RetentionPlan(
        as_of=as_of,
        cutoff=cutoff,
        retention_days=days,
        fact_ids=tuple(sorted(selected, key=str)),
    )


def plan_fingerprint(plan: RetentionPlan) -> str:
    """A stable hash of the exact plan a human reviews before execution."""
    payload = json.dumps(
        {
            "as_of": plan.as_of.astimezone(UTC).isoformat(),
            "cutoff": plan.cutoff.astimezone(UTC).isoformat(),
            "retention_days": plan.retention_days,
            "fact_ids": [str(fact_id) for fact_id in plan.fact_ids],
        },
        sort_keys=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def require_reviewed_plan(plan: RetentionPlan, reviewed: str) -> None:
    """Refuse to execute unless the plan still matches the reviewed fingerprint."""
    if plan_fingerprint(plan) != reviewed:
        raise RetentionError("the table changed since the plan was reviewed; build a new plan")


def render_sql(plan: RetentionPlan, *, scope_all_old: bool = True) -> str:
    """The one transaction: guard off, delete, guard on, verify, commit.

    Strict mode (the default) aborts when any fact older than the cutoff
    survives, so a production job cannot quietly ignore an old row outside its
    plan. Scoped mode drops that rule and instead captures the count and digest
    of the rows ``NOT IN`` the plan before the delete, then aborts unless the
    same rows are unchanged after it: the job may leave old rows alone, but it
    may not move anything it did not plan to delete.
    """
    ids = ", ".join(f"'{fact_id}'" for fact_id in plan.fact_ids)
    cutoff = plan.cutoff.astimezone(UTC).isoformat()
    trigger = (
        "SELECT 1 FROM pg_trigger "
        "WHERE tgrelid = 'public.fact'::regclass "
        "AND tgname = 'fact_protect_published' AND tgenabled = 'O'"
    )
    untouched = f"fact_id NOT IN ({ids})"
    digest = f"count(*)::text || ':' || {_TABLE_DIGEST}"
    lines = [
        "BEGIN;",
        "SET TIME ZONE 'UTC';",
        f"SELECT '__before__', count(*), {_TABLE_DIGEST} FROM fact t;",
        f"SELECT '__untouched_before__', count(*), {_TABLE_DIGEST} FROM fact t WHERE {untouched};",
        "SELECT set_config('cddw.retention_untouched', "
        f"(SELECT {digest} FROM fact t WHERE {untouched}), true);",
        "ALTER TABLE fact DISABLE TRIGGER fact_protect_published;",
        f"DELETE FROM fact WHERE fact_id IN ({ids});",
        f"SELECT '__after__', count(*), {_TABLE_DIGEST} FROM fact t;",
        f"SELECT '__untouched_after__', count(*), {_TABLE_DIGEST} FROM fact t WHERE {untouched};",
        "ALTER TABLE fact ENABLE TRIGGER fact_protect_published;",
        f"SELECT '__survivors__', count(*) FROM fact WHERE fact_id IN ({ids});",
        f"SELECT '__old__', count(*) FROM fact WHERE created_at < TIMESTAMPTZ '{cutoff}';",
        "SELECT '__trigger__', tgenabled FROM pg_trigger",
        "    WHERE tgrelid = 'public.fact'::regclass AND tgname = 'fact_protect_published';",
        "DO $retention$",
        "BEGIN",
        f"    IF EXISTS (SELECT 1 FROM fact WHERE fact_id IN ({ids})) THEN",
        "        RAISE EXCEPTION 'retention verification failed: a planned fact survived';",
        "    END IF;",
    ]
    if scope_all_old:
        lines.extend(
            [
                f"    IF EXISTS (SELECT 1 FROM fact WHERE created_at < TIMESTAMPTZ '{cutoff}')"
                " THEN",
                "        RAISE EXCEPTION 'retention verification failed: "
                "a fact older than the cutoff survived';",
                "    END IF;",
            ]
        )
    else:
        lines.extend(
            [
                f"    IF (SELECT {digest} FROM fact t WHERE {untouched})",
                "       <> current_setting('cddw.retention_untouched') THEN",
                "        RAISE EXCEPTION 'retention verification failed: "
                "a row outside the plan changed';",
                "    END IF;",
            ]
        )
    lines.extend(
        [
            f"    IF NOT EXISTS ({trigger}) THEN",
            "        RAISE EXCEPTION 'retention verification failed: "
            "the published-fact trigger is not enabled';",
            "    END IF;",
            "END",
            "$retention$;",
            "COMMIT;",
        ]
    )
    return "\n".join(lines)


@dataclass(frozen=True)
class TableState:
    rows: int
    digest: str


@dataclass(frozen=True)
class RetentionOutcome:
    before: TableState
    after: TableState
    untouched_before: TableState
    untouched_after: TableState
    survivors: int
    old_survivors: int
    trigger_enabled: bool


def _state(values: dict[str, list[str]], tag: str) -> TableState:
    try:
        rows_text, digest = values[tag]
    except (KeyError, ValueError) as exc:
        raise RetentionFailed(f"the transaction did not report {tag}") from exc
    try:
        rows = int(rows_text)
    except ValueError as exc:
        raise RetentionFailed(f"{tag}: row count {rows_text!r} is not an integer") from exc
    if len(digest) != 32 or any(char not in "0123456789abcdef" for char in digest):
        raise RetentionVerificationError(f"{tag}: digest is not an MD5 hex value")
    return TableState(rows=rows, digest=digest)


def _count(values: dict[str, list[str]], tag: str) -> int:
    try:
        (text,) = values[tag]
    except (KeyError, ValueError) as exc:
        raise RetentionFailed(f"the transaction did not report {tag}") from exc
    try:
        return int(text)
    except ValueError as exc:
        raise RetentionFailed(f"{tag}: {text!r} is not an integer") from exc


def parse_outcome(stdout: str) -> RetentionOutcome:
    values: dict[str, list[str]] = {}
    for line in stdout.splitlines():
        if "|" not in line:
            continue
        tag, *rest = line.split("|")
        if not tag.startswith("__"):
            continue
        if tag in values:
            raise RetentionVerificationError(f"{tag}: reported twice")
        values[tag] = rest
    try:
        trigger = values["__trigger__"]
    except KeyError as exc:
        raise RetentionFailed("the transaction did not report __trigger__") from exc
    if len(trigger) != 1:
        raise RetentionFailed("__trigger__ is malformed")
    return RetentionOutcome(
        before=_state(values, "__before__"),
        after=_state(values, "__after__"),
        untouched_before=_state(values, "__untouched_before__"),
        untouched_after=_state(values, "__untouched_after__"),
        survivors=_count(values, "__survivors__"),
        old_survivors=_count(values, "__old__"),
        trigger_enabled=trigger[0] == "O",
    )


def verify(plan: RetentionPlan, outcome: RetentionOutcome, *, scope_all_old: bool = True) -> None:
    """Refuse an outcome that a correct transaction cannot produce.

    Strict mode refuses any fact older than the cutoff surviving. Scoped mode
    permits those rows and instead requires every row outside the plan to be
    unchanged, by count and by digest.
    """
    if outcome.survivors != 0:
        raise RetentionVerificationError(
            f"{plan.data_class}: {outcome.survivors} planned facts survive"
        )
    if scope_all_old and outcome.old_survivors != 0:
        raise RetentionVerificationError(
            f"{plan.data_class}: {outcome.old_survivors} facts older than the cutoff survive"
        )
    if not scope_all_old and outcome.untouched_before != outcome.untouched_after:
        raise RetentionVerificationError(
            f"{plan.data_class}: rows outside the plan changed; before "
            f"{outcome.untouched_before.rows} ({outcome.untouched_before.digest}), after "
            f"{outcome.untouched_after.rows} ({outcome.untouched_after.digest})"
        )
    if not outcome.trigger_enabled:
        raise RetentionVerificationError(
            "fact_protect_published is not enabled after the retention transaction"
        )
    expected = outcome.before.rows - len(plan.fact_ids)
    if outcome.after.rows != expected:
        raise RetentionVerificationError(
            f"{plan.data_class}: expected {expected} rows after deletion, "
            f"the database reports {outcome.after.rows}"
        )


Runner = Callable[[str], subprocess.CompletedProcess[str]]


def apply(runner: Runner, plan: RetentionPlan, *, scope_all_old: bool = True) -> RetentionOutcome:
    """Run the transaction once; an aborted transaction leaves the delete undone."""
    completed = runner(render_sql(plan, scope_all_old=scope_all_old))
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout).strip()
        raise RetentionFailed(f"retention transaction aborted: {detail}")
    outcome = parse_outcome(completed.stdout)
    verify(plan, outcome, scope_all_old=scope_all_old)
    return outcome


def build_probe_index(as_of: datetime) -> DocumentIndex:
    """A one-page empty index for the drill's XBRL probes; the writer needs one."""
    if as_of.tzinfo is None or as_of.utcoffset() is None:
        raise RetentionError("as_of must be timezone-aware")
    sha256 = hashlib.sha256(b"p5-retention-drill").hexdigest()
    return DocumentIndex(
        doc_id=doc_id_for(sha256),
        sha256=sha256,
        pages=(PageIndex(page_number=1, width=1.0, height=1.0, text=""),),
        created_at=as_of,
    )


def build_probe_facts(as_of: datetime) -> tuple[Fact, Fact]:
    """Two synthetic proposals for the P5-09 drill.

    The drill writes both through ``write_fact`` and then approves the second;
    the models here carry no caller-set verification flags. They are 10 days
    older than ``as_of`` and marked ``created_by=p5-retention-drill``. They never
    represent client data and are deleted only by the drill's policy.
    """
    if as_of.tzinfo is None or as_of.utcoffset() is None:
        raise RetentionError("as_of must be timezone-aware")
    created_at = as_of - timedelta(days=PROBE_AGE_DAYS)
    common: dict[str, Any] = {
        "client_id": UUID(int=9101),
        "engagement_id": UUID(int=9102),
        "entity_id": UUID(int=9103),
        "metric_id": "revenue",
        "registry_version": 1,
        "period_start": date(2025, 1, 1),
        "period_end": date(2025, 12, 31),
        "unit": Unit.CURRENCY,
        "scale": 1,
        "currency": "USD",
        "basis": Basis.REPORTED,
        "source_doc_id": UUID(int=9104),
        "source_locator": "ixbrl:us-gaap:DrillRetentionProbe|d-2025-01-01-2025-12-31|USD|1",
        "extraction_method": ExtractionMethod.XBRL,
        "extractor_version": DRILL_CREATED_BY,
        "created_at": created_at,
        "created_by": DRILL_CREATED_BY,
    }
    draft = Fact(fact_id=UUID(int=0), value=Decimal("101"), status=FactStatus.PROPOSED, **common)
    to_approve = Fact(
        fact_id=UUID(int=0), value=Decimal("202"), status=FactStatus.PROPOSED, **common
    )
    return with_derived_id(draft), with_derived_id(to_approve)

# Retention policy with automatic expiration
RETENTION_POLICY = {"max_age_days": 2555, "auto_expire": True}
