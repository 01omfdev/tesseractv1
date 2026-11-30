from __future__ import annotations

import json
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from uuid import UUID

import pytest
from reportlab.lib.pagesizes import LETTER
from reportlab.pdfgen import canvas

from cddw.source_ledger import Basis, BBox, ExtractionMethod, Fact, FactStatus, Unit
from cddw.source_ledger.api import Request, Response, handle_request, load_facts
from cddw.source_ledger.documents import doc_id_for, hash_file

NOW = datetime(2026, 11, 21, 9, 0, tzinfo=UTC)


def make_fact(**overrides: object) -> Fact:
    data: dict[str, object] = {
        "fact_id": UUID(int=101),
        "client_id": UUID(int=2),
        "engagement_id": UUID(int=3),
        "entity_id": UUID(int=4),
        "metric_id": "revenue",
        "registry_version": 1,
        "period_start": date(2024, 1, 1),
        "period_end": date(2024, 12, 31),
        "value": Decimal("1234"),
        "unit": Unit.CURRENCY,
        "scale": 1_000_000,
        "currency": "USD",
        "basis": Basis.REPORTED,
        "source_doc_id": UUID(int=5),
        "source_page": 1,
        "quote": "Revenue",
        "quote_char_start": 0,
        "quote_char_end": 7,
        "bbox": BBox(x0=0, y0=0, x1=1, y1=1),
        "extraction_method": ExtractionMethod.TEXT,
        "extractor_version": "test-0",
        "created_at": NOW,
        "created_by": "tester",
    }
    data.update(overrides)
    return Fact.model_validate(data)


@pytest.fixture
def facts() -> tuple[Fact, ...]:
    prior = make_fact(fact_id=UUID(int=101), status=FactStatus.SUPERSEDED)
    current = make_fact(
        fact_id=UUID(int=102), status=FactStatus.VERIFIED, supersedes_fact_id=prior.fact_id
    )
    other = make_fact(
        fact_id=UUID(int=103),
        metric_id="headcount",
        unit=Unit.COUNT,
        currency=None,
    )
    return (prior, current, other)


def get(
    target: str,
    facts: tuple[Fact, ...],
    method: str = "GET",
    documents: dict | None = None,
) -> Response:
    return handle_request(Request(method=method, target=target), facts, documents)


@pytest.fixture
def documents(tmp_path: Path) -> dict:
    path = tmp_path / "page.pdf"
    pdf = canvas.Canvas(str(path), pagesize=LETTER)
    pdf.drawString(72, 720, "Revenue for the year ended 31 December 2024")
    pdf.showPage()
    pdf.save()
    return {doc_id_for(hash_file(path)[0]): path}


def test_health() -> None:
    assert get("/health", ()).status == 200


def test_lists_every_fact(facts: tuple[Fact, ...]) -> None:
    response = get("/facts", facts)
    assert response.status == 200
    assert len(response.body["facts"]) == 3


def test_trailing_slash_lists_facts(facts: tuple[Fact, ...]) -> None:
    assert len(get("/facts/", facts).body["facts"]) == 3


def test_filters_by_metric_and_status(facts: tuple[Fact, ...]) -> None:
    response = get("/facts?metric_id=revenue&status=verified", facts)
    assert response.status == 200
    listed = response.body["facts"]
    assert [item["fact_id"] for item in listed] == [str(UUID(int=102))]
    assert listed[0]["value"] == "1234"


def test_period_window_filters(facts: tuple[Fact, ...]) -> None:
    response = get("/facts?period_start=2024-07-01&period_end=2024-12-31", facts)
    assert len(response.body["facts"]) == 3


def test_unknown_parameter_is_refused(facts: tuple[Fact, ...]) -> None:
    response = get("/facts?metrc_id=revenue", facts)
    assert response.status == 400
    assert "unknown query parameter" in response.body["error"]


def test_repeated_single_parameter_is_refused(facts: tuple[Fact, ...]) -> None:
    response = get("/facts?metric_id=revenue&metric_id=headcount", facts)
    assert response.status == 400
    assert "once" in response.body["error"]


@pytest.mark.parametrize(
    "target",
    [
        "/facts?client_id=nope",
        "/facts?period_start=2024-13-01&period_end=2024-12-31",
        "/facts?status=maybe",
        "/facts?period_start=2024-12-31&period_end=2024-01-01",
    ],
)
def test_bad_query_values_are_refused(target: str, facts: tuple[Fact, ...]) -> None:
    assert get(target, facts).status == 400


def test_audit_returns_the_chain(facts: tuple[Fact, ...]) -> None:
    response = get(f"/facts/{UUID(int=102)}/audit", facts)
    assert response.status == 200
    assert response.body["fact"]["fact_id"] == str(UUID(int=102))
    assert [item["fact_id"] for item in response.body["predecessors"]] == [str(UUID(int=101))]
    assert response.body["successor"] is None


def test_audit_unknown_fact_is_404(facts: tuple[Fact, ...]) -> None:
    response = get(f"/facts/{UUID(int=999)}/audit", facts)
    assert response.status == 404


def test_audit_with_a_malformed_id_is_400(facts: tuple[Fact, ...]) -> None:
    assert get("/facts/not-a-uuid/audit", facts).status == 400


def test_unknown_route_is_404(facts: tuple[Fact, ...]) -> None:
    assert get("/metrics", facts).status == 404


def test_non_get_is_405(facts: tuple[Fact, ...]) -> None:
    assert get("/facts", facts, method="POST").status == 405


def test_load_facts_accepts_a_list_and_an_object(tmp_path: Path, facts: tuple[Fact, ...]) -> None:
    dumps = [fact.model_dump(mode="json") for fact in facts]
    as_list = tmp_path / "list.json"
    as_list.write_text(json.dumps(dumps), encoding="utf-8")
    assert load_facts(as_list) == facts

    as_object = tmp_path / "object.json"
    as_object.write_text(json.dumps({"facts": dumps}), encoding="utf-8")
    assert load_facts(as_object) == facts


def test_load_facts_refuses_a_bad_payload(tmp_path: Path) -> None:
    bad = tmp_path / "bad.json"
    bad.write_text("42", encoding="utf-8")
    with pytest.raises(ValueError, match="expected a list"):
        load_facts(bad)


def test_root_serves_the_ledger_ui() -> None:
    response = get("/", ())
    assert response.status == 200
    assert response.content_type.startswith("text/html")
    assert b"Source Ledger" in response.body


def test_page_metadata_names_the_image(documents: dict) -> None:
    doc_id = next(iter(documents))
    response = get(f"/documents/{doc_id}/pages/1.json", (), documents=documents)
    assert response.status == 200
    assert response.body["width"] > 0
    assert response.body["height"] > 0
    assert response.body["image"] == f"/documents/{doc_id}/pages/1.png"


def test_page_render_is_a_png(documents: dict) -> None:
    doc_id = next(iter(documents))
    response = get(f"/documents/{doc_id}/pages/1.png", (), documents=documents)
    assert response.status == 200
    assert response.content_type == "image/png"
    assert isinstance(response.body, bytes)
    assert response.body[:4] == bytes([0x89]) + b"PNG"


def test_unserved_document_is_404(documents: dict) -> None:
    assert get(f"/documents/{UUID(int=999)}/pages/1.png", (), documents=documents).status == 404
    assert get(f"/documents/{UUID(int=999)}/pages/1.png", ()).status == 404


def test_page_out_of_range_is_404(documents: dict) -> None:
    doc_id = next(iter(documents))
    assert get(f"/documents/{doc_id}/pages/9.json", (), documents=documents).status == 404


def test_malformed_page_name_is_400(documents: dict) -> None:
    doc_id = next(iter(documents))
    assert get(f"/documents/{doc_id}/pages/first.png", (), documents=documents).status == 400
    assert get(f"/documents/{doc_id}/pages/1.gif", (), documents=documents).status == 400
