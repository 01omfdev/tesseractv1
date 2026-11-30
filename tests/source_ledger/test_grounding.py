"""P1-04 — quote grounding, offline, against a real one-page PDF.

A page is built with reportlab, ingested and indexed; the model call is a fake
callable, so no socket, endpoint or weight is involved. Every refusal code has
its own negative test, and no page text appears in a grounding error.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from uuid import UUID

import pytest
from reportlab.lib.pagesizes import LETTER
from reportlab.pdfgen import canvas

from cddw.analysis.registry import PeriodType
from cddw.source_ledger.documents import (
    DocumentManifest,
    LicenceClass,
    TextLayerStats,
    doc_id_for,
    ingest_document,
)
from cddw.source_ledger.enums import ExtractionMethod, Unit
from cddw.source_ledger.grounding import (
    MAX_QUOTE_CHARS,
    GroundedSpan,
    GroundingCandidate,
    GroundingCode,
    GroundingError,
    GroundingPrompt,
    GroundingRequest,
    ground_candidate,
    parse_candidates,
    propose_quotes,
)
from cddw.source_ledger.index import DocumentIndex, PageIndex, WordBox, build_index
from cddw.source_ledger.models import BBox
from cddw.source_ledger.normalise import normalise_period
from cddw.source_ledger.pdfevidence import page_fact
from cddw.source_ledger.verify import verify_fact

NOW = datetime(2026, 11, 27, 12, 0, tzinfo=UTC)
QUOTE = "Headcount was 18,600 employees at the year end."
MARKER = "MODEL-MARKER-7f3c"


def _pdf(tmp_path: Path, lines: tuple[str, ...] = (QUOTE,)) -> tuple[Path, DocumentManifest]:
    path = tmp_path / "page.pdf"
    pdf = canvas.Canvas(str(path), pagesize=LETTER)
    y = 720.0
    for line in lines:
        pdf.drawString(72, y, line)
        y -= 18
    pdf.showPage()
    pdf.save()
    manifest = ingest_document(
        path,
        licence_class=LicenceClass.PUBLIC,
        retrieved_at=NOW,
        created_by="test",
        created_at=NOW,
    )
    return path, manifest


def _request(path: Path, manifest: DocumentManifest, **changes: object) -> GroundingRequest:
    data: dict[str, object] = {
        "path": path,
        "manifest": manifest,
        "page": 1,
        "metrics": ("headcount",),
    }
    data.update(changes)
    return GroundingRequest.model_validate(data)


def _reply(payload: object):
    text = payload if isinstance(payload, str) else json.dumps(payload)

    def model(prompt: GroundingPrompt, /) -> str:
        return text

    return model


def _candidate_json(quote: str, **extra: object) -> dict[str, object]:
    return {"candidates": [{"quote": quote, **extra}]}


@pytest.fixture
def source(tmp_path: Path) -> tuple[Path, DocumentManifest, DocumentIndex]:
    path, manifest = _pdf(tmp_path)
    return path, manifest, build_index(path, manifest, created_at=NOW)


def _refusal(call) -> GroundingError:
    with pytest.raises(GroundingError) as refused:
        call()
    return refused.value


# --- positives -------------------------------------------------------------


def test_a_clean_quote_grounds_to_exact_offsets_and_bbox(source) -> None:
    path, manifest, index = source
    page = index.page(1)
    spans = propose_quotes(
        _reply(
            _candidate_json(QUOTE, metric="headcount", entity="Intuit Inc.", period="2026-07-31")
        ),
        _request(path, manifest),
    )

    assert len(spans) == 1
    span = spans[0]
    assert span.quote == QUOTE
    assert page.text[span.char_start : span.char_end] == QUOTE
    assert span.doc_id == manifest.doc_id
    assert span.sha256 == manifest.sha256
    assert span.page == 1
    assert span.occurrence == 0
    assert (span.metric, span.entity, span.period) == (
        "headcount",
        "Intuit Inc.",
        "2026-07-31",
    )
    words = page.words_covering(span.char_start, span.char_end)
    assert words[0].text == QUOTE.split()[0]
    assert words[-1].text == QUOTE.split()[-1]
    for word in (words[0], words[-1]):
        assert span.bbox.x0 <= word.bbox.x0 and span.bbox.y0 <= word.bbox.y0
        assert span.bbox.x1 >= word.bbox.x1 and span.bbox.y1 >= word.bbox.y1
    assert len(span.line_bands) == 1


def test_the_span_agrees_with_the_existing_verifier(source) -> None:
    _, manifest, index = source
    page = index.page(1)
    fact = page_fact(
        page=page,
        doc_id=manifest.doc_id,
        quote=QUOTE,
        metric_id="headcount",
        period=normalise_period("2026-07-31", period_type=PeriodType.INSTANT),
        value=Decimal(18_600),
        unit=Unit.COUNT,
        currency=None,
        scale=1,
        extraction_method=ExtractionMethod.TEXT,
        extractor_version="test",
        registry_version=1,
        client_id=UUID(int=1),
        engagement_id=UUID(int=2),
        entity_id=UUID(int=3),
        created_at=NOW,
        created_by="test",
    )
    verification = verify_fact(fact, index)
    span = ground_candidate(index, 1, GroundingCandidate(quote=QUOTE))

    assert verification.passed
    assert (span.char_start, span.char_end) == (
        fact.quote_char_start,
        fact.quote_char_end,
    )
    assert verification.first_word is not None and verification.last_word is not None
    for word in (verification.first_word, verification.last_word):
        assert span.bbox.x0 <= word.bbox.x0 and span.bbox.y0 <= word.bbox.y0
        assert span.bbox.x1 >= word.bbox.x1 and span.bbox.y1 >= word.bbox.y1


def test_a_multi_line_quote_unions_the_first_and_last_token_boxes(tmp_path: Path) -> None:
    path, manifest = _pdf(
        tmp_path,
        ("We had approximately 18,600", "employees in seven countries."),
    )
    index = build_index(path, manifest, created_at=NOW)
    quote = "We had approximately 18,600 employees in seven countries."
    assert quote in index.page(1).text

    span = ground_candidate(index, 1, GroundingCandidate(quote=quote))

    assert len(span.line_bands) == 2
    bands = span.line_bands
    assert span.bbox == BBox(
        x0=min(band.x0 for band in bands),
        y0=min(band.y0 for band in bands),
        x1=max(band.x1 for band in bands),
        y1=max(band.y1 for band in bands),
    )
    assert bands[0].y0 != bands[1].y0


def test_a_repeated_quote_is_grounded_with_an_occurrence(tmp_path: Path) -> None:
    path, manifest = _pdf(tmp_path, ("Revenue 100", "Revenue 100"))
    index = build_index(path, manifest, created_at=NOW)
    page = index.page(1)
    quote = "Revenue 100"
    assert page.text.count(quote) == 2

    first = ground_candidate(index, 1, GroundingCandidate(quote=quote), 0)
    second = ground_candidate(index, 1, GroundingCandidate(quote=quote), 1)

    assert first.occurrence == 0 and second.occurrence == 1
    assert first.char_start == page.text.find(quote)
    assert second.char_start == page.text.find(quote, first.char_start + 1)
    assert second.char_start > first.char_start


def test_grounding_is_idempotent(source) -> None:
    path, manifest, _ = source
    model = _reply(_candidate_json(QUOTE, metric="headcount"))
    first = propose_quotes(model, _request(path, manifest))
    second = propose_quotes(model, _request(path, manifest))

    assert first == second
    assert isinstance(first[0], GroundedSpan)


# --- negatives: one per refusal code ----------------------------------------


def test_a_repeated_quote_is_refused_without_an_occurrence(tmp_path: Path) -> None:
    path, manifest = _pdf(tmp_path, ("Revenue 100", "Revenue 100"))
    error = _refusal(
        lambda: propose_quotes(_reply(_candidate_json("Revenue 100")), _request(path, manifest))
    )

    assert error.code is GroundingCode.QUOTE_AMBIGUOUS


def test_a_quote_absent_from_the_page_is_refused_without_echoing_it(source) -> None:
    path, manifest, _ = source
    quote = f"{MARKER} is not on this page."
    error = _refusal(
        lambda: propose_quotes(_reply(_candidate_json(quote)), _request(path, manifest))
    )

    assert error.code is GroundingCode.QUOTE_NOT_FOUND
    assert MARKER not in str(error)


def test_a_blank_quote_is_refused(source) -> None:
    path, manifest, _ = source
    error = _refusal(
        lambda: propose_quotes(_reply(_candidate_json("   ")), _request(path, manifest))
    )

    assert error.code is GroundingCode.QUOTE_BLANK


def test_an_over_long_quote_is_refused(source) -> None:
    path, manifest, _ = source
    quote = "x" * (MAX_QUOTE_CHARS + 1)
    error = _refusal(
        lambda: propose_quotes(_reply(_candidate_json(quote)), _request(path, manifest))
    )

    assert error.code is GroundingCode.QUOTE_TOO_LONG
    assert str(MAX_QUOTE_CHARS) in str(error)


def test_an_occurrence_outside_the_hits_is_refused(source) -> None:
    _, _, index = source
    error = _refusal(lambda: ground_candidate(index, 1, GroundingCandidate(quote=QUOTE), 2))

    assert error.code is GroundingCode.OCCURRENCE_OUT_OF_RANGE


def test_offsets_that_disagree_with_the_location_are_refused(source) -> None:
    _, _, index = source
    start = index.page(1).text.find(QUOTE)
    candidate = GroundingCandidate(
        quote=QUOTE, char_start=start + 1, char_end=start + 1 + len(QUOTE)
    )
    error = _refusal(lambda: ground_candidate(index, 1, candidate))

    assert error.code is GroundingCode.OFFSET_DISAGREEMENT
    assert str(start) in str(error)


def test_a_token_without_a_box_is_refused() -> None:
    sha256 = "a" * 64
    page = PageIndex(
        page_number=1,
        width=100.0,
        height=100.0,
        text="hello world",
        words=(
            WordBox(text="hello", bbox=BBox(x0=1.0, y0=1.0, x1=10.0, y1=10.0)),
            WordBox(
                text="world",
                bbox=BBox(x0=12.0, y0=1.0, x1=20.0, y1=10.0),
                char_start=6,
                char_end=11,
            ),
        ),
    )
    index = DocumentIndex(doc_id=doc_id_for(sha256), sha256=sha256, pages=(page,), created_at=NOW)
    error = _refusal(lambda: ground_candidate(index, 1, GroundingCandidate(quote="hello world")))

    assert error.code is GroundingCode.TOKEN_NO_BOX


def test_a_changed_file_is_refused_by_hash(tmp_path: Path) -> None:
    path, manifest = _pdf(tmp_path)
    model = _reply(_candidate_json(QUOTE))
    propose_quotes(model, _request(path, manifest))
    path.write_bytes(path.read_bytes() + b" ")

    error = _refusal(lambda: propose_quotes(model, _request(path, manifest)))

    assert error.code is GroundingCode.HASH_MISMATCH


def test_a_page_outside_the_index_is_refused(source) -> None:
    path, manifest, _ = source
    error = _refusal(
        lambda: propose_quotes(_reply(_candidate_json(QUOTE)), _request(path, manifest, page=2))
    )

    assert error.code is GroundingCode.PAGE_OUTSIDE_INDEX


def test_a_page_count_mismatch_is_refused(tmp_path: Path) -> None:
    path, manifest = _pdf(tmp_path)
    wrong = manifest.model_copy(
        update={
            "text_layer": TextLayerStats(
                page_count=2, pages_with_text=1, total_chars=50, threshold_chars=200
            )
        }
    )
    error = _refusal(lambda: propose_quotes(_reply(_candidate_json(QUOTE)), _request(path, wrong)))

    assert error.code is GroundingCode.INDEX_MISMATCH


def test_an_html_document_has_no_text_layer(tmp_path: Path) -> None:
    path = tmp_path / "filing.htm"
    path.write_text("<html><body>Headcount 18,600</body></html>", encoding="utf-8")
    manifest = ingest_document(
        path,
        licence_class=LicenceClass.PUBLIC,
        retrieved_at=NOW,
        created_by="test",
        created_at=NOW,
    )
    error = _refusal(
        lambda: propose_quotes(_reply(_candidate_json(QUOTE)), _request(path, manifest))
    )

    assert error.code is GroundingCode.NO_TEXT_LAYER


def test_a_missing_file_is_refused(tmp_path: Path) -> None:
    path, manifest = _pdf(tmp_path)
    path.unlink()
    error = _refusal(
        lambda: propose_quotes(_reply(_candidate_json(QUOTE)), _request(path, manifest))
    )

    assert error.code is GroundingCode.DOCUMENT_UNREADABLE


def test_malformed_json_is_refused_without_echoing_it(source) -> None:
    path, manifest, _ = source
    error = _refusal(
        lambda: propose_quotes(_reply(f"{MARKER} is not JSON"), _request(path, manifest))
    )

    assert error.code is GroundingCode.MALFORMED_MODEL_OUTPUT
    assert MARKER not in str(error)


def test_a_model_proposed_value_is_refused_without_echoing_it(source) -> None:
    path, manifest, _ = source
    error = _refusal(
        lambda: propose_quotes(
            _reply({"candidates": [{"quote": QUOTE, "value": MARKER}]}),
            _request(path, manifest),
        )
    )

    assert error.code is GroundingCode.MODEL_PROPOSED_VALUE
    assert "values come from the parser" in str(error)
    assert MARKER not in str(error)


def test_an_unknown_candidate_field_is_refused(source) -> None:
    path, manifest, _ = source
    error = _refusal(
        lambda: propose_quotes(
            _reply({"candidates": [{"quote": QUOTE, "notes": MARKER}]}),
            _request(path, manifest),
        )
    )

    assert error.code is GroundingCode.UNKNOWN_FIELD
    assert "notes" in str(error)
    assert MARKER not in str(error)


def test_an_empty_proposal_is_refused(source) -> None:
    path, manifest, _ = source
    error = _refusal(lambda: propose_quotes(_reply({"candidates": []}), _request(path, manifest)))

    assert error.code is GroundingCode.NO_CANDIDATES


def test_a_model_failure_is_named_without_echoing_it(source) -> None:
    path, manifest, _ = source

    def broken(prompt: GroundingPrompt, /) -> str:
        raise RuntimeError(MARKER)

    error = _refusal(lambda: propose_quotes(broken, _request(path, manifest)))

    assert error.code is GroundingCode.MODEL_FAILED
    assert MARKER not in str(error)


# --- the page text stays out of reprs and parsers ---------------------------


def test_page_text_is_absent_from_reprs() -> None:
    prompt = GroundingPrompt(instruction="ground", page=1, page_text=MARKER)
    candidate = GroundingCandidate(quote=MARKER)

    assert MARKER not in repr(prompt)
    assert MARKER not in repr(candidate)


def test_parse_candidates_returns_frozen_proposals() -> None:
    candidates = parse_candidates(json.dumps(_candidate_json(QUOTE, metric="headcount")))

    assert len(candidates) == 1
    assert candidates[0].metric == "headcount"
    with pytest.raises(ValueError):
        candidates[0].metric = "revenue"  # type: ignore[misc]
