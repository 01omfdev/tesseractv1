from __future__ import annotations

import json
from datetime import date, datetime
from enum import StrEnum
from typing import Self
from uuid import NAMESPACE_URL, UUID, uuid5

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .registry import MetricDefinition, MetricRegistry, RegistryError, publish

_MIN_NOTE = 20


class RegistryChangeRefused(RegistryError):
    """A change without a dated, justified record or with a failed regression check."""


class ChangeKind(StrEnum):
    ADDED = "added"
    UPDATED = "updated"


class FieldChange(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    field: str = Field(min_length=1)
    before: str
    after: str


class MetricChange(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    metric_id: str = Field(pattern=r"^[a-z][a-z0-9_]{2,63}$")
    kind: ChangeKind
    fields: tuple[FieldChange, ...] = ()

    @model_validator(mode="after")
    def _fields_match_kind(self) -> Self:
        if self.kind is ChangeKind.UPDATED and not self.fields:
            raise ValueError("an updated metric must record at least one changed field")
        if self.kind is ChangeKind.ADDED and self.fields:
            raise ValueError("an added metric has no before values to record")
        return self


class RegistryChange(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    change_id: UUID
    changed_on: date
    registry_before: int = Field(ge=1)
    registry_after: int = Field(ge=1)
    published_by: str = Field(min_length=1)
    note: str = Field(min_length=_MIN_NOTE, max_length=500)
    changes: tuple[MetricChange, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _one_line_note(self) -> Self:
        if "\n" in self.note or "\r" in self.note:
            raise ValueError("note must be a single line for the amendment log")
        return self


class RegressionCheck(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str = Field(min_length=1)
    passed: bool
    detail: str = ""


class RegressionReport(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    checks: tuple[RegressionCheck, ...] = Field(min_length=1)

    @property
    def passed(self) -> bool:
        return all(check.passed for check in self.checks)

    @property
    def failures(self) -> tuple[RegressionCheck, ...]:
        return tuple(check for check in self.checks if not check.passed)


def _render(value: object) -> str:
    if isinstance(value, tuple):
        return ", ".join(_render(item) for item in value)
    return str(value)


def _diff(before: MetricDefinition, after: MetricDefinition) -> tuple[FieldChange, ...]:
    fields: list[FieldChange] = []
    for name in sorted(MetricDefinition.model_fields):
        old = getattr(before, name)
        new = getattr(after, name)
        if old != new:
            fields.append(FieldChange(field=name, before=_render(old), after=_render(new)))
    return tuple(fields)


def _change_id(
    *,
    changed_on: date,
    registry_before: int,
    registry_after: int,
    published_by: str,
    note: str,
    changes: tuple[MetricChange, ...],
) -> UUID:
    payload = {
        "changed_on": changed_on.isoformat(),
        "registry_before": registry_before,
        "registry_after": registry_after,
        "published_by": published_by,
        "note": note,
        "changes": [
            {
                "metric_id": change.metric_id,
                "kind": change.kind.value,
                "fields": [
                    {"field": field.field, "before": field.before, "after": field.after}
                    for field in change.fields
                ],
            }
            for change in changes
        ],
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return uuid5(NAMESPACE_URL, encoded)


def _build_record(
    registry: MetricRegistry,
    candidate: MetricRegistry,
    updates: tuple[MetricDefinition, ...],
    *,
    changed_on: date,
    note: str,
    published_by: str,
) -> RegistryChange:
    changes: list[MetricChange] = []
    for update in sorted(updates, key=lambda metric: metric.metric_id):
        if update.metric_id in registry:
            fields = _diff(registry.get(update.metric_id), update)
            if not fields:
                raise RegistryChangeRefused(
                    f"{update.metric_id}: update changes nothing; a change must change a value"
                )
            changes.append(
                MetricChange(metric_id=update.metric_id, kind=ChangeKind.UPDATED, fields=fields)
            )
        else:
            changes.append(MetricChange(metric_id=update.metric_id, kind=ChangeKind.ADDED))
    return RegistryChange(
        change_id=_change_id(
            changed_on=changed_on,
            registry_before=registry.version,
            registry_after=candidate.version,
            published_by=published_by,
            note=note,
            changes=tuple(changes),
        ),
        changed_on=changed_on,
        registry_before=registry.version,
        registry_after=candidate.version,
        published_by=published_by,
        note=note,
        changes=tuple(changes),
    )


def verify_change(
    record: RegistryChange,
    before: MetricRegistry,
    after: MetricRegistry,
) -> RegressionReport:
    """Re-run the change checks against both snapshots; safe to call long after publishing."""
    checks: list[RegressionCheck] = []

    checks.append(
        RegressionCheck(
            name="dated entry",
            passed=record.changed_on == after.published_at.date(),
            detail=f"record {record.changed_on} vs snapshot {after.published_at.date()}",
        )
    )
    checks.append(
        RegressionCheck(
            name="version step",
            passed=(
                after.version == before.version + 1
                and record.registry_before == before.version
                and record.registry_after == after.version
            ),
            detail=f"v{before.version} -> v{after.version}, record v"
            f"{record.registry_before} -> v{record.registry_after}",
        )
    )

    old_ids = {metric.metric_id for metric in before.metrics}
    new_ids = {metric.metric_id for metric in after.metrics}
    checks.append(
        RegressionCheck(
            name="no deleted metrics",
            passed=old_ids <= new_ids,
            detail=f"missing {sorted(old_ids - new_ids)}" if old_ids - new_ids else "",
        )
    )

    recorded: dict[str, MetricChange] = {}
    duplicates: set[str] = set()
    for recorded_change in record.changes:
        if recorded_change.metric_id in recorded:
            duplicates.add(recorded_change.metric_id)
        recorded[recorded_change.metric_id] = recorded_change
    checks.append(
        RegressionCheck(
            name="unique records",
            passed=not duplicates,
            detail=f"repeated {sorted(duplicates)}" if duplicates else "",
        )
    )

    unknown = set(recorded) - new_ids
    checks.append(
        RegressionCheck(
            name="records match metrics",
            passed=not unknown,
            detail=f"recorded but absent {sorted(unknown)}" if unknown else "",
        )
    )

    for metric_id in sorted(old_ids & new_ids):
        before_metric = before.get(metric_id)
        after_metric = after.get(metric_id)
        expected = _diff(before_metric, after_metric)
        change = recorded.get(metric_id)
        if not expected:
            passed = change is None
            detail = "recorded a change that did not happen" if change is not None else ""
        else:
            if change is None:
                passed, detail = False, "unrecorded change"
            elif change.kind is not ChangeKind.UPDATED:
                passed, detail = False, "recorded fields differ from the actual diff"
            else:
                passed = change.fields == expected
                detail = "" if passed else "recorded fields differ from the actual diff"
        checks.append(RegressionCheck(name=f"metric {metric_id}", passed=passed, detail=detail))

    for metric_id in sorted(new_ids - old_ids):
        change = recorded.get(metric_id)
        passed = change is not None and change.kind is ChangeKind.ADDED
        checks.append(
            RegressionCheck(
                name=f"metric {metric_id}",
                passed=passed,
                detail="" if passed else "added metric without an added record",
            )
        )

    return RegressionReport(checks=tuple(checks))


def change_registry(
    registry: MetricRegistry,
    updates: tuple[MetricDefinition, ...],
    *,
    changed_on: date,
    note: str,
    published_by: str,
    published_at: datetime,
) -> tuple[RegistryChange, MetricRegistry]:
    """Publish one version and return its dated record, or refuse with the failed checks."""
    if not updates:
        raise RegistryChangeRefused("a registry change needs at least one metric")
    if published_at.tzinfo is None or published_at.utcoffset() is None:
        raise RegistryChangeRefused("published_at must be timezone-aware")
    if changed_on != published_at.date():
        raise RegistryChangeRefused(
            f"changed_on {changed_on} must be the snapshot date {published_at.date()}"
        )
    if len(note.strip()) < _MIN_NOTE:
        raise RegistryChangeRefused(f"note must say why, in at least {_MIN_NOTE} characters")
    if "\n" in note or "\r" in note:
        raise RegistryChangeRefused("note must be a single line")

    candidate = publish(
        registry,
        updates,
        note=note,
        published_by=published_by,
        published_at=published_at,
    )
    record = _build_record(
        registry,
        candidate,
        updates,
        changed_on=changed_on,
        note=note,
        published_by=published_by,
    )
    report = verify_change(record, registry, candidate)
    if not report.passed:
        failures = "; ".join(f"{check.name}: {check.detail}" for check in report.failures)
        raise RegistryChangeRefused(f"regression failed: {failures}")
    return record, candidate


def _escape(text: str) -> str:
    return text.replace("|", "\\|")


def _describe(change: MetricChange) -> str:
    if change.kind is ChangeKind.ADDED:
        return f"{change.metric_id} added"
    fields = ", ".join(
        f"{field.field} {_escape(field.before)} -> {_escape(field.after)}"
        for field in change.fields
    )
    return f"{change.metric_id}: {fields}"


def render_amendment(record: RegistryChange, report: RegressionReport) -> str:
    """Render the BENCHMARK amendment row for a change that has already passed regression."""
    if not report.passed:
        raise ValueError("cannot render an amendment for a failed regression run")
    changes = "; ".join(_describe(change) for change in record.changes)
    return (
        f"| {record.changed_on} | Registry v{record.registry_before} -> v{record.registry_after} "
        f"({changes}): {_escape(record.note)} [{record.change_id}] | "
        f"Regression run: {len(report.checks)} checks passed. |"
    )

# Fixed off-by-one error in change detection
if len(old) != len(new):
    return False
