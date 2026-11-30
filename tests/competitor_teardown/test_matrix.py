from __future__ import annotations

import hashlib
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4, uuid5

import pytest
from openpyxl import load_workbook
from pydantic import ValidationError

from cddw.analysis.seed import default_registry
from cddw.competitor_teardown.dimensions import default_dimension_set
from cddw.competitor_teardown.matrix import (
    MATRIX_MIN_COMPETITORS,
    NOT_FOUND,
    CellKind,
    CompetitorInput,
    CompetitorMatrix,
    MatrixError,
    MissingDocument,
    MissingSourceLink,
    MixedCurrencySort,
    build_matrix,
    select_dimensions,
    sort_matrix,
    verify_matrix,
    write_matrix,
)
from cddw.source_ledger.documents import DocumentManifest, LicenceClass, doc_id_for
from cddw.source_ledger.enums import Basis, ExtractionMethod, FactStatus, Unit
from cddw.source_ledger.models import BBox, Fact

NOW = datetime(2026, 11, 21, tzinfo=UTC)
END = date(2026, 7, 31)
START = date(2025, 8, 1)
REGISTRY = default_registry(published_at=NOW)
DIMENSIONS = default_dimension_set(published_at=NOW)


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def manifest(name: str = "filing.pdf", url: str | None = None) -> DocumentManifest:
    digest = sha(name)
    return DocumentManifest(
        doc_id=doc_id_for(digest),
        sha256=digest,
        filename=name,
        media_type="text/html",
        byte_size=10,
        language="en",
        source_url=url if url is not None else f"https://example.com/{name}",
        retrieved_at=NOW,
        licence_class=LicenceClass.PUBLIC,
        created_at=NOW,
        created_by="tester",
    )


def tagged(
    metric_id: str,
    value: str,
    *,
    entity: UUID,
    doc_id: UUID,
    end: date = END,
    start: date = START,
    currency: str | None = "USD",
    unit: Unit = Unit.CURRENCY,
    fact_id: UUID | None = None,
    basis: Basis = Basis.REPORTED,
    status: FactStatus = FactStatus.APPROVED,
    verified: bool = True,
) -> Fact:
    instant = metric_id in {"net_debt", "headcount", "order_backlog"}
    return Fact(
        fact_id=fact_id or uuid4(),
        client_id=UUID(int=900),
        engagement_id=UUID(int=901),
        entity_id=entity,
        metric_id=metric_id,
        registry_version=REGISTRY.version,
        period_start=None if instant else start,
        period_end=None if instant else end,
        instant=end if instant else None,
        value=Decimal(value),
        unit=unit,
        scale=1_000_000,
        currency=currency,
        basis=basis,
        source_doc_id=doc_id,
        source_locator=f"us-gaap:{metric_id}|test",
        extraction_method=ExtractionMethod.XBRL,
        extractor_version="test-0",
        verified_locator_resolves=True if verified else None,
        status=status,
        created_at=NOW,
        created_by="tester",
    )


def page_fact(
    metric_id: str,
    value: str,
    *,
    entity: UUID,
    doc_id: UUID,
    end: date = END,
    currency: str | None = "USD",
    unit: Unit = Unit.CURRENCY,
    fact_id: UUID | None = None,
) -> Fact:
    quote = f"{metric_id} {value}"
    return Fact(
        fact_id=fact_id or uuid4(),
        client_id=UUID(int=900),
        engagement_id=UUID(int=901),
        entity_id=entity,
        metric_id=metric_id,
        registry_version=REGISTRY.version,
        period_start=None if metric_id in {"net_debt", "headcount", "order_backlog"} else START,
        period_end=None if metric_id in {"net_debt", "headcount", "order_backlog"} else end,
        instant=end if metric_id in {"net_debt", "headcount", "order_backlog"} else None,
        value=Decimal(value),
        unit=unit,
        scale=1,
        currency=currency,
        basis=Basis.REPORTED,
        source_doc_id=doc_id,
        source_page=7,
        quote=quote,
        quote_char_start=0,
        quote_char_end=len(quote),
        bbox=BBox(x0=1.0, y0=2.0, x1=30.0, y1=12.0),
        extraction_method=ExtractionMethod.TABLE,
        extractor_version="test-0",
        verified_quote_on_page=True,
        verified_bbox_contains=True,
        status=FactStatus.APPROVED,
        created_at=NOW,
        created_by="tester",
    )


def full_facts(entity: UUID, doc_id: UUID, base: int) -> tuple[Fact, ...]:
    """One exportable fact for each dimension, from an allowed source for that column."""
    tagged_kwargs = {
        "revenue": dict(currency="USD", unit=Unit.CURRENCY),
        "gross_profit": dict(currency="USD", unit=Unit.CURRENCY),
        "net_income": dict(currency="USD", unit=Unit.CURRENCY),
        "capex": dict(currency="USD", unit=Unit.CURRENCY),
        "net_debt": dict(currency="USD", unit=Unit.CURRENCY),
    }
    filed_kwargs = {
        "ebitda": dict(currency="USD", unit=Unit.CURRENCY),
        "headcount": dict(currency=None, unit=Unit.COUNT),
        "order_backlog": dict(currency="USD", unit=Unit.CURRENCY),
    }
    facts = [
        tagged(metric, str(base + offset), entity=entity, doc_id=doc_id, **kwargs)
        for offset, (metric, kwargs) in enumerate(tagged_kwargs.items())
    ]
    facts += [
        page_fact(metric, str(base + 50 + offset), entity=entity, doc_id=doc_id, **kwargs)
        for offset, (metric, kwargs) in enumerate(filed_kwargs.items())
    ]
    return tuple(facts)


def competitor(index: int, *, facts: tuple[Fact, ...] | None = None) -> CompetitorInput:
    entity = uuid5(UUID(int=0), f"entity-{index}")
    doc = manifest(f"filing-{index}.pdf")
    return CompetitorInput(
        entity_id=entity,
        entity_name=f"Company {index}",
        facts=facts if facts is not None else full_facts(entity, doc.doc_id, 100 * index),
    )


def without(facts: tuple[Fact, ...], metric_id: str, *extra: Fact) -> tuple[Fact, ...]:
    """Every fact except ``metric_id``, plus the facts of the scenario under test."""
    return (*[fact for fact in facts if fact.metric_id != metric_id], *extra)


def build(competitors: tuple[CompetitorInput, ...]) -> CompetitorMatrix:
    documents = [manifest(f"filing-{index}.pdf") for index in range(1, len(competitors) + 1)]
    return build_matrix(
        competitors,
        dimension_set=DIMENSIONS,
        registry=REGISTRY,
        documents=documents,
        built_at=NOW,
    )


def test_a_full_five_competitor_matrix_is_reference_ready() -> None:
    matrix = build(tuple(competitor(index) for index in range(1, 6)))
    assert matrix.competitors == 5
    assert matrix.reference_ready
    assert matrix.sourced_cells == 40
    assert matrix.missing_cells == 0
    assert [dimension.dimension_id for dimension in matrix.dimensions] == [
        "revenue",
        "gross_profit",
        "ebitda",
        "net_income",
        "capex",
        "net_debt",
        "headcount",
        "order_backlog",
    ]


def test_three_competitors_are_not_yet_reference_ready() -> None:
    matrix = build(tuple(competitor(index) for index in range(1, 4)))
    assert matrix.competitors == 3
    assert matrix.reference_ready is False
    assert MATRIX_MIN_COMPETITORS == 5


def test_a_missing_metric_is_not_found_with_its_reason() -> None:
    entity = uuid5(UUID(int=0), "entity-1")
    doc = manifest("filing-1.pdf")
    facts = tuple(fact for fact in full_facts(entity, doc.doc_id, 100) if fact.metric_id != "capex")
    matrix = build((CompetitorInput(entity, "Company 1", facts),))
    cell = matrix.rows[0].cell("capex")
    assert cell.kind is CellKind.NOT_FOUND
    assert cell.reason == "no capex fact stored"
    assert cell.fact_id is None and cell.value is None and cell.source is None


def test_an_unapproved_fact_is_not_found_rather_than_used() -> None:
    entity = uuid5(UUID(int=0), "entity-1")
    doc = manifest("filing-1.pdf")
    facts = without(
        full_facts(entity, doc.doc_id, 100),
        "revenue",
        tagged("revenue", "100", entity=entity, doc_id=doc.doc_id, status=FactStatus.PROPOSED),
    )
    matrix = build((CompetitorInput(entity, "Company 1", facts),))
    cell = matrix.rows[0].cell("revenue")
    assert cell.kind is CellKind.NOT_FOUND
    assert cell.reason == "no approved revenue fact with verified evidence"


def test_a_fact_on_another_basis_is_not_found() -> None:
    entity = uuid5(UUID(int=0), "entity-1")
    doc = manifest("filing-1.pdf")
    facts = without(
        full_facts(entity, doc.doc_id, 100),
        "revenue",
        tagged("revenue", "100", entity=entity, doc_id=doc.doc_id, basis=Basis.ADJUSTED),
    )
    matrix = build((CompetitorInput(entity, "Company 1", facts),))
    cell = matrix.rows[0].cell("revenue")
    assert cell.kind is CellKind.NOT_FOUND
    assert cell.reason == "revenue is stored only on another basis"


def test_an_agreeing_page_and_tag_collapse_to_the_tag() -> None:
    entity = uuid5(UUID(int=0), "entity-1")
    doc = manifest("filing-1.pdf")
    tag = tagged("revenue", "100", entity=entity, doc_id=doc.doc_id)
    page = page_fact("revenue", "100", entity=entity, doc_id=doc.doc_id)
    facts = without(full_facts(entity, doc.doc_id, 100), "revenue", tag, page)
    matrix = build((CompetitorInput(entity, "Company 1", facts),))
    cell = matrix.rows[0].cell("revenue")
    assert cell.sourced
    assert cell.fact_id == tag.fact_id
    assert cell.source is not None and cell.source.method is ExtractionMethod.XBRL


def test_disagreeing_facts_at_the_latest_period_are_not_found() -> None:
    entity = uuid5(UUID(int=0), "entity-1")
    doc = manifest("filing-1.pdf")
    first = tagged("revenue", "100", entity=entity, doc_id=doc.doc_id)
    second = tagged("revenue", "101", entity=entity, doc_id=doc.doc_id)
    facts = without(full_facts(entity, doc.doc_id, 100), "revenue", first, second)
    matrix = build((CompetitorInput(entity, "Company 1", facts),))
    cell = matrix.rows[0].cell("revenue")
    assert cell.kind is CellKind.NOT_FOUND
    assert cell.reason == "2 facts at the latest period disagree"


def test_the_latest_period_wins() -> None:
    entity = uuid5(UUID(int=0), "entity-1")
    doc = manifest("filing-1.pdf")
    old = tagged(
        "revenue",
        "90",
        entity=entity,
        doc_id=doc.doc_id,
        start=date(2024, 8, 1),
        end=date(2025, 7, 31),
    )
    new = tagged("revenue", "100", entity=entity, doc_id=doc.doc_id, end=date(2026, 7, 31))
    facts = without(full_facts(entity, doc.doc_id, 100), "revenue", old, new)
    matrix = build((CompetitorInput(entity, "Company 1", facts),))
    cell = matrix.rows[0].cell("revenue")
    assert cell.fact_id == new.fact_id
    assert cell.period_end == date(2026, 7, 31)


def test_an_instant_dimension_takes_the_latest_instant() -> None:
    entity = uuid5(UUID(int=0), "entity-1")
    doc = manifest("filing-1.pdf")
    old = tagged("net_debt", "10", entity=entity, doc_id=doc.doc_id, end=date(2024, 9, 30))
    new = tagged("net_debt", "20", entity=entity, doc_id=doc.doc_id, end=date(2025, 9, 30))
    facts = without(full_facts(entity, doc.doc_id, 100), "net_debt", old, new)
    matrix = build((CompetitorInput(entity, "Company 1", facts),))
    cell = matrix.rows[0].cell("net_debt")
    assert cell.fact_id == new.fact_id
    assert cell.instant == date(2025, 9, 30)
    assert cell.period_label == "as of 2025-09-30"


def test_a_dimension_refuses_a_source_it_does_not_allow() -> None:
    entity = uuid5(UUID(int=0), "entity-1")
    doc = manifest("filing-1.pdf")
    facts = without(
        full_facts(entity, doc.doc_id, 100),
        "ebitda",
        tagged("ebitda", "40", entity=entity, doc_id=doc.doc_id),
    )
    matrix = build((CompetitorInput(entity, "Company 1", facts),))
    cell = matrix.rows[0].cell("ebitda")
    assert cell.kind is CellKind.NOT_FOUND
    assert cell.reason == "the latest fact is from a source this dimension does not allow"


def test_a_fact_without_its_document_is_refused() -> None:
    entity = uuid5(UUID(int=0), "entity-1")
    doc = manifest("filing-1.pdf")
    matrix_input = (CompetitorInput(entity, "Company 1", full_facts(entity, doc.doc_id, 100)),)
    with pytest.raises(MissingDocument):
        build_matrix(
            matrix_input,
            dimension_set=DIMENSIONS,
            registry=REGISTRY,
            documents=[],
            built_at=NOW,
        )


def test_a_document_without_a_url_is_refused() -> None:
    entity = uuid5(UUID(int=0), "entity-1")
    doc = manifest("filing-1.pdf")
    without_url = doc.model_copy(update={"source_url": None})
    matrix_input = (CompetitorInput(entity, "Company 1", full_facts(entity, doc.doc_id, 100)),)
    with pytest.raises(MissingSourceLink):
        build_matrix(
            matrix_input,
            dimension_set=DIMENSIONS,
            registry=REGISTRY,
            documents=[without_url],
            built_at=NOW,
        )


def test_sort_by_a_dimension_orders_values_and_keeps_their_fact_ids() -> None:
    matrix = build(tuple(competitor(index) for index in range(1, 6)))
    before = {row.entity_name: row.cell("revenue").fact_id for row in matrix.rows}
    ordered = sort_matrix(matrix, "revenue")
    values = [row.cell("revenue").value for row in ordered.rows]
    assert values == sorted(values, reverse=True)
    assert {row.entity_name: row.cell("revenue").fact_id for row in ordered.rows} == before


def test_sort_refuses_a_column_that_spans_currencies() -> None:
    entity = uuid5(UUID(int=0), "entity-1")
    doc = manifest("filing-1.pdf")
    facts = without(
        full_facts(entity, doc.doc_id, 100),
        "revenue",
        tagged("revenue", "100", entity=entity, doc_id=doc.doc_id, currency="USD"),
    )
    other = uuid5(UUID(int=0), "entity-2")
    other_doc = manifest("filing-2.pdf")
    other_facts = without(
        full_facts(other, other_doc.doc_id, 200),
        "revenue",
        tagged("revenue", "50", entity=other, doc_id=other_doc.doc_id, currency="GBP"),
    )
    documents = [doc, other_doc]
    matrix = build_matrix(
        (
            CompetitorInput(entity, "Company 1", facts),
            CompetitorInput(other, "Company 2", other_facts),
        ),
        dimension_set=DIMENSIONS,
        registry=REGISTRY,
        documents=documents,
        built_at=NOW,
    )
    with pytest.raises(MixedCurrencySort):
        sort_matrix(matrix, "revenue")


def test_sort_puts_absence_last() -> None:
    entity = uuid5(UUID(int=0), "entity-1")
    doc = manifest("filing-1.pdf")
    no_revenue = tuple(
        fact for fact in full_facts(entity, doc.doc_id, 100) if fact.metric_id != "revenue"
    )
    matrix = build((competitor(2), CompetitorInput(entity, "Company 1", no_revenue)))
    ordered = sort_matrix(matrix, "revenue")
    assert ordered.rows[-1].entity_name == "Company 1"
    assert ordered.rows[-1].cell("revenue").kind is CellKind.NOT_FOUND


def test_select_dimensions_keeps_the_rows_and_their_cells() -> None:
    matrix = build(tuple(competitor(index) for index in range(1, 6)))
    filtered = select_dimensions(matrix, ["net_income", "revenue"])
    assert [dimension.dimension_id for dimension in filtered.dimensions] == [
        "net_income",
        "revenue",
    ]
    assert filtered.competitors == matrix.competitors
    assert filtered.rows[0].cells[0].fact_id == matrix.rows[0].cell("net_income").fact_id
    assert filtered.rows[0].cells[1].fact_id == matrix.rows[0].cell("revenue").fact_id


def test_a_duplicate_competitor_is_refused() -> None:
    with pytest.raises(ValidationError):
        build((competitor(1), competitor(1)))


def test_more_than_fifteen_competitors_are_refused() -> None:
    documents = [manifest(f"filing-{index}.pdf") for index in range(1, 17)]
    inputs = tuple(competitor(index) for index in range(1, 17))
    with pytest.raises(MatrixError, match=r"1\.\.15"):
        build_matrix(
            inputs,
            dimension_set=DIMENSIONS,
            registry=REGISTRY,
            documents=documents,
            built_at=NOW,
        )


def test_the_workbook_round_trips_and_verifies(tmp_path: Path) -> None:
    matrix = build(tuple(competitor(index) for index in range(1, 6)))
    path = tmp_path / "matrix.xlsx"
    write_matrix(matrix, path)
    assert verify_matrix(path, matrix) == ()
    wb = load_workbook(path)
    assert wb["Matrix"].auto_filter.ref == "A1:I6"
    assert wb["Matrix"].freeze_panes == "B2"
    assert wb["Notes"]["B7"].value == "True"


def test_not_found_cells_read_not_found_with_no_link_and_a_reason(tmp_path: Path) -> None:
    entity = uuid5(UUID(int=0), "entity-1")
    doc = manifest("filing-1.pdf")
    facts = tuple(fact for fact in full_facts(entity, doc.doc_id, 100) if fact.metric_id != "capex")
    matrix = build((CompetitorInput(entity, "Company 1", facts),))
    path = tmp_path / "matrix.xlsx"
    write_matrix(matrix, path)
    assert verify_matrix(path, matrix) == ()
    cell = load_workbook(path)["Matrix"]["F2"]
    assert cell.value == NOT_FOUND
    assert cell.hyperlink is None
    assert cell.comment is not None and cell.comment.text == "no capex fact stored"


def test_verify_catches_a_changed_value(tmp_path: Path) -> None:
    matrix = build(tuple(competitor(index) for index in range(1, 6)))
    path = tmp_path / "matrix.xlsx"
    write_matrix(matrix, path)
    wb = load_workbook(path)
    wb["Matrix"]["B2"].value = 1
    wb.save(path)
    problems = verify_matrix(path, matrix)
    assert any("does not match the fact" in problem for problem in problems)


def test_verify_catches_a_removed_hyperlink(tmp_path: Path) -> None:
    matrix = build(tuple(competitor(index) for index in range(1, 6)))
    path = tmp_path / "matrix.xlsx"
    write_matrix(matrix, path)
    wb = load_workbook(path)
    wb["Matrix"]["B2"].hyperlink = None
    wb.save(path)
    problems = verify_matrix(path, matrix)
    assert any("no hyperlink" in problem for problem in problems)
