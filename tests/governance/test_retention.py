"""P5-09 — retention policy refusals, verification, and live rollback proof.

The unit tests need no database. The live tests use the same probe construction
and insert path as ``scripts/p5_retention.py``; they run whenever
``%USERPROFILE%\\.cddw\\pg.url`` exists and the fact and audit tables are
available, with or without other rows in ``fact``. A decoy older than the
cutoff proves strict mode still refuses and scoped mode leaves it byte-identical.
The live evidence is ``eval/reports/p5-retention.md``. A skip is not evidence.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError

from cddw.analysis.seed import default_registry
from cddw.governance.retention import (
    DRILL_CREATED_BY,
    FactAge,
    RetentionError,
    RetentionFailed,
    RetentionOutcome,
    RetentionPlan,
    RetentionPolicy,
    RetentionPolicyError,
    RetentionVerificationError,
    TableState,
    apply,
    build_probe_facts,
    build_probe_index,
    load_policy,
    parse_as_of,
    parse_outcome,
    plan,
    plan_fingerprint,
    render_sql,
    require_reviewed_plan,
    verify,
)
from cddw.source_ledger import PgFactStore, write_fact
from cddw.source_ledger.identity import with_derived_id
from cddw.source_ledger.models import Fact

URL_FILE = Path(os.environ.get("USERPROFILE", str(Path.home()))) / ".cddw" / "pg.url"
EMPTY_DIGEST = hashlib.md5(b"").hexdigest()
AS_OF = datetime(2026, 11, 22, 12, tzinfo=UTC)
DECOY_CREATED_BY = "p5-retention-decoy"
_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "p5_retention.py"


def _write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "policy.json"
    path.write_text(text, encoding="utf-8")
    return path


def _policy(**classes: int) -> RetentionPolicy:
    return RetentionPolicy(classes=classes)


def _plan(ids: tuple[UUID, ...] | None = None) -> RetentionPlan:
    selected = ids or (UUID(int=1), UUID(int=2))
    return RetentionPlan(
        as_of=AS_OF,
        cutoff=AS_OF - timedelta(days=1),
        retention_days=1,
        fact_ids=tuple(sorted(selected, key=str)),
    )


def _outcome(
    *,
    before: int = 2,
    after: int = 0,
    survivors: int = 0,
    old: int = 0,
    trigger: bool = True,
    untouched_before: tuple[int, str] = (0, EMPTY_DIGEST),
    untouched_after: tuple[int, str] = (0, EMPTY_DIGEST),
) -> RetentionOutcome:
    return RetentionOutcome(
        before=TableState(before, "a" * 32),
        after=TableState(after, EMPTY_DIGEST if after == 0 else "b" * 32),
        untouched_before=TableState(*untouched_before),
        untouched_after=TableState(*untouched_after),
        survivors=survivors,
        old_survivors=old,
        trigger_enabled=trigger,
    )


def _completed(
    stdout: str = "", stderr: str = "", code: int = 0
) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(args=["psql"], returncode=code, stdout=stdout, stderr=stderr)


def test_a_missing_policy_is_refused(tmp_path: Path) -> None:
    with pytest.raises(RetentionPolicyError, match="no readable retention policy"):
        load_policy(tmp_path / "absent.json")


def test_an_empty_policy_file_is_refused(tmp_path: Path) -> None:
    with pytest.raises(RetentionPolicyError, match="empty"):
        load_policy(_write(tmp_path, ""))


def test_an_incomplete_policy_is_refused(tmp_path: Path) -> None:
    with pytest.raises(RetentionPolicyError, match="classes"):
        load_policy(_write(tmp_path, json.dumps({"retention": 30})))


def test_the_policy_has_no_default_period() -> None:
    assert RetentionPolicy.model_fields["classes"].is_required()
    with pytest.raises(ValidationError):
        RetentionPolicy.model_validate({})


def test_zero_days_is_refused(tmp_path: Path) -> None:
    with pytest.raises(RetentionPolicyError, match="greater than 0"):
        load_policy(_write(tmp_path, json.dumps({"classes": {"fact": 0}})))


def test_negative_days_is_refused(tmp_path: Path) -> None:
    with pytest.raises(RetentionPolicyError, match="greater than 0"):
        load_policy(_write(tmp_path, json.dumps({"classes": {"fact": -30}})))


def test_an_unknown_class_is_refused(tmp_path: Path) -> None:
    with pytest.raises(RetentionPolicyError, match="unknown data class 'financials'"):
        load_policy(_write(tmp_path, json.dumps({"classes": {"financials": 30}})))


def test_a_duplicate_class_is_refused(tmp_path: Path) -> None:
    with pytest.raises(RetentionPolicyError, match="duplicate data class 'fact'"):
        load_policy(_write(tmp_path, '{"classes": {"fact": 30, "fact": 60}}'))


def test_the_audit_journal_cannot_be_a_retention_class(tmp_path: Path) -> None:
    with pytest.raises(RetentionPolicyError, match="append-only"):
        load_policy(_write(tmp_path, json.dumps({"classes": {"audit_action_journal": 30}})))


def test_a_naive_as_of_is_refused() -> None:
    with pytest.raises(RetentionError, match="timezone"):
        parse_as_of("2026-11-22T12:00:00")
    with pytest.raises(RetentionError, match="timezone-aware"):
        plan(_policy(fact=1), datetime(2026, 11, 22, 12), ())


def test_a_naive_fact_age_is_refused() -> None:
    age = FactAge(uuid4(), datetime(2020, 1, 1))
    with pytest.raises(RetentionError, match="created_at is naive"):
        plan(_policy(fact=1), AS_OF, [age])


def test_an_empty_plan_is_refused_not_treated_as_success() -> None:
    ages = [FactAge(uuid4(), AS_OF - timedelta(hours=1))]
    with pytest.raises(RetentionError, match="nothing to delete"):
        plan(_policy(fact=1), AS_OF, ages)


def test_a_plan_selects_only_facts_older_than_the_cutoff() -> None:
    old, fresh = uuid4(), uuid4()
    ages = [
        FactAge(old, AS_OF - timedelta(days=2)),
        FactAge(fresh, AS_OF - timedelta(hours=12)),
    ]
    selected = plan(_policy(fact=1), AS_OF, ages)
    assert selected.fact_ids == (old,)
    assert selected.cutoff == AS_OF - timedelta(days=1)


def test_the_cutoff_comes_from_the_policy_period() -> None:
    selected = plan(_policy(fact=30), AS_OF, [FactAge(uuid4(), AS_OF - timedelta(days=31))])
    assert selected.retention_days == 30
    assert selected.cutoff == AS_OF - timedelta(days=30)


def test_a_forged_cutoff_is_refused() -> None:
    with pytest.raises(ValidationError, match="cutoff does not match"):
        RetentionPlan(
            as_of=AS_OF,
            cutoff=AS_OF - timedelta(days=99),
            retention_days=1,
            fact_ids=(uuid4(),),
        )


def test_the_plan_fingerprint_covers_the_ids_and_cutoff() -> None:
    first = _plan()
    assert plan_fingerprint(first) == plan_fingerprint(first)
    assert len(plan_fingerprint(first)) == 64
    assert plan_fingerprint(first) != plan_fingerprint(_plan((UUID(int=3),)))
    assert plan_fingerprint(first) != plan_fingerprint(
        RetentionPlan(
            as_of=AS_OF,
            cutoff=AS_OF - timedelta(days=2),
            retention_days=2,
            fact_ids=first.fact_ids,
        )
    )


def test_execution_is_refused_when_the_plan_changed_after_review() -> None:
    reviewed = plan_fingerprint(_plan())
    require_reviewed_plan(_plan(), reviewed)
    with pytest.raises(RetentionError, match="changed since the plan was reviewed"):
        require_reviewed_plan(_plan((UUID(int=3),)), reviewed)
    with pytest.raises(RetentionError, match="changed since the plan was reviewed"):
        require_reviewed_plan(_plan(), "not-the-reviewed-plan")


def test_the_generated_sql_never_names_the_audit_journal() -> None:
    assert "audit" not in render_sql(_plan())


def test_the_generated_sql_disables_reenables_and_verifies_the_trigger() -> None:
    selected = _plan()
    sql = render_sql(selected)
    for fact_id in selected.fact_ids:
        assert f"'{fact_id}'" in sql
    assert "ALTER TABLE fact DISABLE TRIGGER fact_protect_published" in sql
    assert "ALTER TABLE fact ENABLE TRIGGER fact_protect_published" in sql
    assert "tgenabled = 'O'" in sql
    assert "a planned fact survived" in sql
    assert "a fact older than the cutoff survived" in sql
    assert selected.cutoff.astimezone(UTC).isoformat() in sql
    assert "COMMIT;" in sql


def test_the_generated_sql_reports_untouched_rows_before_and_after() -> None:
    for scope_all_old in (True, False):
        sql = render_sql(_plan(), scope_all_old=scope_all_old)
        assert "__untouched_before__" in sql
        assert "__untouched_after__" in sql
        assert "fact_id NOT IN (" in sql


def test_scoped_sql_drops_the_old_row_abort_and_checks_untouched_rows() -> None:
    sql = render_sql(_plan(), scope_all_old=False)
    assert "a fact older than the cutoff survived" not in sql
    assert "a row outside the plan changed" in sql
    assert "cddw.retention_untouched" in sql


def test_scoped_verification_accepts_an_old_row_outside_the_plan() -> None:
    outcome = _outcome(old=1, untouched_before=(1, "d" * 32), untouched_after=(1, "d" * 32))

    verify(_plan(), outcome, scope_all_old=False)


def test_scoped_verification_refuses_a_changed_row_outside_the_plan() -> None:
    outcome = _outcome(old=1, untouched_before=(1, "d" * 32), untouched_after=(1, "e" * 32))

    with pytest.raises(RetentionVerificationError, match="outside the plan changed"):
        verify(_plan(), outcome, scope_all_old=False)


def test_scoped_verification_still_refuses_a_surviving_planned_fact() -> None:
    outcome = _outcome(
        after=1,
        survivors=1,
        old=1,
        untouched_before=(1, "d" * 32),
        untouched_after=(1, "d" * 32),
    )

    with pytest.raises(RetentionVerificationError, match="planned facts survive"):
        verify(_plan(), outcome, scope_all_old=False)


def test_a_correct_outcome_passes_verification() -> None:
    verify(_plan(), _outcome())


def test_a_surviving_planned_fact_is_refused() -> None:
    with pytest.raises(RetentionVerificationError, match="planned facts survive"):
        verify(_plan(), _outcome(after=1, survivors=1))


def test_an_old_fact_surviving_is_refused() -> None:
    with pytest.raises(RetentionVerificationError, match="older than the cutoff survive"):
        verify(_plan(), _outcome(old=1))


def test_a_disabled_trigger_is_refused() -> None:
    with pytest.raises(RetentionVerificationError, match="not enabled"):
        verify(_plan(), _outcome(trigger=False))


def test_an_after_count_that_does_not_match_is_refused() -> None:
    with pytest.raises(RetentionVerificationError, match="expected 0 rows"):
        verify(_plan(), _outcome(after=1))


def test_a_failed_transaction_is_reported_and_not_verified() -> None:
    def runner(sql: str) -> subprocess.CompletedProcess[str]:
        return _completed(
            stderr="ERROR: retention verification failed: a planned fact survived",
            code=3,
        )

    with pytest.raises(RetentionFailed, match="planned fact survived"):
        apply(runner, _plan())


def test_apply_returns_database_values_not_plan_values() -> None:
    stdout = (
        "__before__|2|" + "c" * 32 + "\n"
        "__untouched_before__|0|" + EMPTY_DIGEST + "\n"
        "__after__|0|" + EMPTY_DIGEST + "\n"
        "__untouched_after__|0|" + EMPTY_DIGEST + "\n"
        "__survivors__|0\n"
        "__old__|0\n"
        "__trigger__|O\n"
    )

    def runner(sql: str) -> subprocess.CompletedProcess[str]:
        assert "DISABLE TRIGGER" in sql
        return _completed(stdout)

    outcome = apply(runner, _plan())
    assert outcome.before == TableState(2, "c" * 32)
    assert outcome.after == TableState(0, EMPTY_DIGEST)
    assert outcome.trigger_enabled is True


def test_a_missing_outcome_row_is_refused() -> None:
    with pytest.raises(RetentionFailed, match="__after__"):
        parse_outcome("__before__|2|" + "a" * 32 + "\n__trigger__|O\n")


# ---------------------------------------------------------------- live checks


def _load_drill() -> Any:
    spec = importlib.util.spec_from_file_location("cddw_p5_retention", _SCRIPT)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {_SCRIPT}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="session")
def drill() -> Any:
    return _load_drill()


def _psql() -> str | None:
    override = os.environ.get("CDDW_PSQL")
    if override and Path(override).is_file():
        return override
    bundled = Path(r"C:\Program Files\PostgreSQL\18\bin\psql.exe")
    if bundled.is_file():
        return str(bundled)
    return shutil.which("psql")


@pytest.fixture(scope="session")
def database() -> tuple[str, str]:
    if not URL_FILE.is_file():
        pytest.skip(f"no {URL_FILE.name} at {URL_FILE.parent}; a skip is not evidence")
    url = URL_FILE.read_text(encoding="utf-8").strip()
    if not url:
        pytest.skip("the connection file is empty; a skip is not evidence")
    binary = _psql()
    if binary is None:
        pytest.skip("no psql client found; a skip is not evidence")
    probe = subprocess.run(
        [
            binary,
            url,
            "-v",
            "ON_ERROR_STOP=1",
            "-qAt",
            "-c",
            "SELECT to_regclass('public.fact') IS NOT NULL,"
            " to_regclass('public.audit_action_journal') IS NOT NULL",
        ],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    if probe.returncode != 0 or probe.stdout.strip() != "t|t":
        pytest.skip("the live fact and audit tables are not available")
    return binary, url


@pytest.fixture
def live(database: tuple[str, str], drill: Any) -> Any:
    psql, url = database
    baseline = drill._count(psql, url, "SELECT count(*) FROM fact")
    yield psql, url, baseline
    rows = drill._count(psql, url, "SELECT count(*) FROM fact")
    assert rows == baseline, f"the retention test left {rows - baseline} fact rows behind"


def _apply(
    drill: Any,
    psql: str,
    url: str,
    policy: RetentionPolicy,
    *,
    created_by: str = DRILL_CREATED_BY,
    scope_all_old: bool = True,
) -> RetentionOutcome:
    ages = drill._ages(psql, url, created_by=created_by)
    return apply(
        lambda sql: drill._run(psql, url, sql, timeout=600),
        plan(policy, AS_OF, ages),
        scope_all_old=scope_all_old,
    )


def _write_decoy(drill: Any) -> Fact:
    """A fact older than the cutoff that the drill's own filter cannot select."""
    draft = build_probe_facts(AS_OF)[0].model_copy(
        update={
            "fact_id": UUID(int=0),
            "value": Decimal("303"),
            "created_at": AS_OF - timedelta(days=20),
            "created_by": DECOY_CREATED_BY,
        }
    )
    return write_fact(
        with_derived_id(draft),
        index=build_probe_index(AS_OF),
        store=PgFactStore(),
        registry=default_registry(published_at=AS_OF),
        resolve_locator=drill._resolve_probe_locator,
    ).fact


def _row_text(drill: Any, psql: str, url: str, fact_id: UUID) -> str:
    return drill._scalar(
        psql, url, f"SELECT row_to_json(t)::text FROM fact t WHERE fact_id = '{fact_id}'"
    )


def _cutoff() -> str:
    return (AS_OF - timedelta(days=1)).astimezone(UTC).isoformat()


def _trigger(drill: Any, psql: str, url: str) -> str:
    return drill._scalar(
        psql,
        url,
        "SELECT tgenabled FROM pg_trigger "
        "WHERE tgrelid = 'public.fact'::regclass AND tgname = 'fact_protect_published'",
    )


def test_a_direct_delete_of_an_approved_probe_is_refused(
    live: tuple[str, str, int], drill: Any
) -> None:
    psql, url, baseline = live
    draft, approved = drill._write_probes(AS_OF)
    audit_before = drill._count(psql, url, "SELECT count(*) FROM audit_action_journal")

    attempt = drill._run(psql, url, f"DELETE FROM fact WHERE fact_id = '{approved.fact_id}'")

    assert attempt.returncode != 0
    assert "published facts cannot be deleted" in attempt.stderr
    assert drill._count(psql, url, "SELECT count(*) FROM fact") == baseline + 2
    assert (
        drill._count(psql, url, f"SELECT count(*) FROM fact WHERE fact_id = '{approved.fact_id}'")
        == 1
    )

    outcome = _apply(drill, psql, url, _policy(fact=1), scope_all_old=False)

    assert outcome.before.rows == baseline + 2
    assert outcome.after.rows == baseline
    assert outcome.untouched_before.rows == baseline
    assert outcome.untouched_before == outcome.untouched_after
    assert outcome.survivors == 0
    assert outcome.trigger_enabled is True
    assert drill._count(psql, url, "SELECT count(*) FROM fact") == baseline
    assert (
        drill._count(
            psql,
            url,
            f"SELECT count(*) FROM fact WHERE fact_id IN ('{draft.fact_id}', '{approved.fact_id}')",
        )
        == 0
    )
    assert drill._count(psql, url, "SELECT count(*) FROM audit_action_journal") == audit_before
    assert _trigger(drill, psql, url) == "O"


def test_a_decoy_older_than_the_cutoff_makes_strict_mode_refuse(
    live: tuple[str, str, int], drill: Any
) -> None:
    psql, url, baseline = live
    drill._write_probes(AS_OF)
    decoy = _write_decoy(drill)
    decoy_before = _row_text(drill, psql, url, decoy.fact_id)
    audit_before = drill._count(psql, url, "SELECT count(*) FROM audit_action_journal")

    probes = drill._ages(psql, url, created_by=DRILL_CREATED_BY)
    with pytest.raises(RetentionFailed) as caught:
        apply(
            lambda sql: drill._run(psql, url, sql, timeout=600),
            plan(_policy(fact=1), AS_OF, probes),
        )

    assert "older than the cutoff survived" in str(caught.value)
    assert drill._count(psql, url, "SELECT count(*) FROM fact") == baseline + 3
    assert _row_text(drill, psql, url, decoy.fact_id) == decoy_before
    assert _trigger(drill, psql, url) == "O"
    assert drill._count(psql, url, "SELECT count(*) FROM audit_action_journal") == audit_before

    cleanup = (FactAge(decoy.fact_id, decoy.created_at), *probes)
    apply(
        lambda sql: drill._run(psql, url, sql, timeout=600),
        plan(_policy(fact=1), AS_OF, cleanup),
        scope_all_old=False,
    )
    assert drill._count(psql, url, "SELECT count(*) FROM fact") == baseline
    assert _trigger(drill, psql, url) == "O"
    assert drill._count(psql, url, "SELECT count(*) FROM audit_action_journal") == audit_before


def test_scoped_mode_deletes_only_the_probes_and_leaves_the_decoy_byte_identical(
    live: tuple[str, str, int], drill: Any
) -> None:
    psql, url, baseline = live
    draft, approved = drill._write_probes(AS_OF)
    decoy = _write_decoy(drill)
    decoy_before = _row_text(drill, psql, url, decoy.fact_id)
    audit_before = drill._count(psql, url, "SELECT count(*) FROM audit_action_journal")
    old_before = drill._count(
        psql, url, f"SELECT count(*) FROM fact WHERE created_at < TIMESTAMPTZ '{_cutoff()}'"
    )

    outcome = _apply(drill, psql, url, _policy(fact=1), scope_all_old=False)

    assert outcome.before.rows == baseline + 3
    assert outcome.after.rows == baseline + 1
    assert outcome.untouched_before.rows == baseline + 1
    assert outcome.untouched_before == outcome.untouched_after
    assert outcome.survivors == 0
    assert outcome.old_survivors == old_before - 2
    assert outcome.trigger_enabled is True
    assert drill._count(psql, url, "SELECT count(*) FROM fact") == baseline + 1
    assert (
        drill._count(
            psql,
            url,
            f"SELECT count(*) FROM fact WHERE fact_id IN ('{draft.fact_id}', '{approved.fact_id}')",
        )
        == 0
    )
    assert _row_text(drill, psql, url, decoy.fact_id) == decoy_before
    assert _trigger(drill, psql, url) == "O"
    assert drill._count(psql, url, "SELECT count(*) FROM audit_action_journal") == audit_before

    apply(
        lambda sql: drill._run(psql, url, sql, timeout=600),
        plan(_policy(fact=1), AS_OF, [FactAge(decoy.fact_id, decoy.created_at)]),
        scope_all_old=False,
    )
    assert drill._count(psql, url, "SELECT count(*) FROM fact") == baseline
    assert _trigger(drill, psql, url) == "O"
    assert drill._count(psql, url, "SELECT count(*) FROM audit_action_journal") == audit_before


def test_scoped_mode_still_refuses_when_a_planned_id_survives(
    live: tuple[str, str, int], drill: Any
) -> None:
    psql, url, baseline = live
    draft, approved = drill._write_probes(AS_OF)
    decoy = _write_decoy(drill)
    decoy_before = _row_text(drill, psql, url, decoy.fact_id)
    audit_before = drill._count(psql, url, "SELECT count(*) FROM audit_action_journal")

    selected = plan(
        _policy(fact=1),
        AS_OF,
        (
            FactAge(decoy.fact_id, decoy.created_at),
            *drill._ages(psql, url, created_by=DRILL_CREATED_BY),
        ),
    )
    ids = ", ".join(f"'{fact_id}'" for fact_id in selected.fact_ids)
    sql = render_sql(selected, scope_all_old=False)
    tampered = sql.replace(
        f"DELETE FROM fact WHERE fact_id IN ({ids})",
        f"DELETE FROM fact WHERE fact_id IN ('{draft.fact_id}', '{approved.fact_id}')",
    )
    assert tampered != sql

    attempt = drill._run(psql, url, tampered, timeout=600)

    assert attempt.returncode != 0
    assert "a planned fact survived" in attempt.stderr
    assert drill._count(psql, url, "SELECT count(*) FROM fact") == baseline + 3
    assert _row_text(drill, psql, url, decoy.fact_id) == decoy_before
    assert _trigger(drill, psql, url) == "O"
    assert drill._count(psql, url, "SELECT count(*) FROM audit_action_journal") == audit_before

    apply(
        lambda sql: drill._run(psql, url, sql, timeout=600),
        selected,
        scope_all_old=False,
    )
    assert drill._count(psql, url, "SELECT count(*) FROM fact") == baseline
    assert _trigger(drill, psql, url) == "O"
    assert drill._count(psql, url, "SELECT count(*) FROM audit_action_journal") == audit_before
