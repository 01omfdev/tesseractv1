"""Live PostgreSQL fact-store checks (P1-11).

The connection URL lives outside the repository (``%USERPROFILE%\\.cddw\\pg.url``)
and is never printed. When that file or the live tables are absent the module
skips; a skip is not evidence. The store is exercised through ``write_fact`` so
every test fact enters by the only writing path.
"""

from __future__ import annotations

import importlib.util
import os
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError
from reportlab.lib.pagesizes import LETTER
from reportlab.pdfgen import canvas

from cddw.analysis.registry import MetricRegistry
from cddw.analysis.seed import default_registry
from cddw.governance.retention import RetentionPolicy, apply, plan
from cddw.source_ledger import (
    Basis,
    BBox,
    DocumentIndex,
    ExtractionMethod,
    Fact,
    FactStatus,
    ImmutableFactError,
    LicenceClass,
    PgFactStore,
    PgStoreError,
    Unit,
    assert_exportable,
    build_index,
    ingest_document,
    write_fact,
)

URL_FILE = Path(os.environ.get("USERPROFILE", str(Path.home()))) / ".cddw" / "pg.url"
_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "p5_retention.py"
NOW = datetime.now(UTC)
REGISTRY: MetricRegistry = default_registry(published_at=NOW)
QUOTE = "1,234 million"


def _load_drill() -> Any:
    spec = importlib.util.spec_from_file_location("cddw_p5_retention_for_pgstore", _SCRIPT)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {_SCRIPT}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="session")
def drill() -> Any:
    return _load_drill()


def _cleanup(drill: Any, psql: Path, url: str) -> None:
    ages = drill._ages(psql, url, created_by="test-pgstore")
    if not ages:
        return
    policy = RetentionPolicy(classes={"fact": 1})
    as_of = datetime.now(UTC) + timedelta(days=2)
    retention_plan = plan(policy, as_of, ages)
    apply(
        lambda sql: drill._run(psql, url, sql, timeout=600),
        retention_plan,
        scope_all_old=False,
    )


@pytest.fixture
def live(drill: Any) -> Iterator[Path]:
    if not URL_FILE.is_file():
        pytest.skip(f"no {URL_FILE.name} at {URL_FILE.parent}; a skip is not evidence")
    try:
        url = drill._url()
        psql = drill._binary("psql")
        baseline = drill._count(psql, url, "SELECT count(*) FROM fact")
    except drill.DrillError as exc:
        pytest.skip(f"the live fact table is not available: {exc}")
    yield psql
    _cleanup(drill, psql, url)
    rows = drill._count(psql, url, "SELECT count(*) FROM fact")
    assert rows == baseline, f"the store test left {rows - baseline} fact rows behind"


def _make_pdf(path: Path) -> Path:
    pdf = canvas.Canvas(str(path), pagesize=LETTER)
    y = 720
    for line in ("Revenue for the year", "ended 31 December 2024 at 1,234 million dollars."):
        pdf.drawString(72, y, line)
        y -= 20
    pdf.showPage()
    pdf.save()
    return path


def _pdf_fact(index: DocumentIndex) -> Fact:
    page = index.page(1)
    start = page.text.index(QUOTE)
    end = start + len(QUOTE)
    boxes = tuple(word.bbox for word in page.words_covering(start, end))
    return Fact(
        fact_id=uuid4(),
        client_id=UUID(int=2),
        engagement_id=UUID(int=3),
        entity_id=UUID(int=4),
        metric_id="revenue",
        registry_version=1,
        period_start=date(2024, 1, 1),
        period_end=date(2024, 12, 31),
        value=Decimal("1234"),
        unit=Unit.CURRENCY,
        scale=1_000_000,
        currency="USD",
        basis=Basis.REPORTED,
        source_doc_id=index.doc_id,
        source_page=1,
        quote=QUOTE,
        quote_char_start=start,
        quote_char_end=end,
        bbox=BBox(
            x0=min(box.x0 for box in boxes),
            y0=min(box.y0 for box in boxes),
            x1=max(box.x1 for box in boxes),
            y1=max(box.y1 for box in boxes),
        ),
        extraction_method=ExtractionMethod.TEXT,
        extractor_version="test-pgstore",
        created_at=NOW,
        created_by="test-pgstore",
    )


@pytest.fixture
def document(tmp_path: Path) -> tuple[DocumentIndex, Fact]:
    path = _make_pdf(tmp_path / "report.pdf")
    manifest = ingest_document(
        path, licence_class=LicenceClass.PUBLIC, retrieved_at=NOW, created_by="test-pgstore"
    )
    index = build_index(path, manifest, created_at=NOW)
    return index, _pdf_fact(index)


def test_round_trip_keeps_the_model_and_approves_for_export(
    live: Path, document: tuple[DocumentIndex, Fact]
) -> None:
    index, proposal = document
    store = PgFactStore()
    outcome = write_fact(proposal, index=index, store=store, registry=REGISTRY)

    loaded = store.get(outcome.fact.fact_id)
    assert loaded == outcome.fact
    assert loaded is not None
    assert loaded.value == Decimal("1234")
    assert loaded.bbox == proposal.bbox
    assert loaded.status is FactStatus.VERIFIED

    store.mark_approved(loaded.fact_id)
    approved = store.get(loaded.fact_id)
    assert approved is not None
    assert approved.status is FactStatus.APPROVED
    assert approved.exportable
    assert_exportable(approved)
    assert [fact for fact in store.all() if fact.fact_id == loaded.fact_id] == [approved]


def test_a_duplicate_insert_is_refused_and_leaves_one_row(
    live: Path, document: tuple[DocumentIndex, Fact]
) -> None:
    index, proposal = document
    store = PgFactStore()
    stored = write_fact(proposal, index=index, store=store, registry=REGISTRY).fact

    with pytest.raises(ImmutableFactError, match="already stored"):
        store.append(stored)

    assert store.get(stored.fact_id) == stored
    assert [fact for fact in store.all() if fact.fact_id == stored.fact_id] == [stored]


def test_the_trigger_refuses_an_update_and_a_delete_of_an_approved_fact(
    live: Path, document: tuple[DocumentIndex, Fact]
) -> None:
    index, proposal = document
    store = PgFactStore()
    stored = write_fact(proposal, index=index, store=store, registry=REGISTRY).fact
    store.mark_approved(stored.fact_id)
    approved = store.get(stored.fact_id)
    assert approved is not None

    with pytest.raises(PgStoreError, match="published fact evidence is immutable"):
        store._execute(
            "UPDATE fact SET quote = quote || 'x' WHERE fact_id = :fact_id",
            fact_id=stored.fact_id,
        )
    with pytest.raises(PgStoreError, match="published facts cannot be deleted"):
        store._execute("DELETE FROM fact WHERE fact_id = :fact_id", fact_id=stored.fact_id)

    assert store.get(stored.fact_id) == approved


def test_a_row_edited_behind_the_store_fails_validation_on_get(
    live: Path, document: tuple[DocumentIndex, Fact]
) -> None:
    index, proposal = document
    store = PgFactStore()
    stored = write_fact(proposal, index=index, store=store, registry=REGISTRY).fact

    store._execute(
        "UPDATE fact SET bbox = CAST(:bbox AS jsonb) WHERE fact_id = :fact_id",
        bbox='{"x0": 10, "y0": 10, "x1": 1, "y1": 1}',
        fact_id=stored.fact_id,
    )

    with pytest.raises(PgStoreError, match="bbox") as caught:
        store.get(stored.fact_id)
    assert isinstance(caught.value.__cause__, ValidationError)
