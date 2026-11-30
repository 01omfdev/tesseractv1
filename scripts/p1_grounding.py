"""P1-04 — live grounding over the Intuit FY2026 10-K rendition, page 12.

A stand-in model returns the published headcount sentence. There are no local
vLLM weights on this machine and no socket is opened, so this run proves the
wiring and the refusals, not extraction quality. The quote is grounded against a
fresh index (which re-hashes the PDF), checked with the existing verifier, and
three refusals are recorded. The run writes no fact, action or journal row and
does not open the database.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from cddw.analysis.registry import PeriodType
from cddw.source_ledger.documents import DocumentManifest
from cddw.source_ledger.enums import ExtractionMethod, Unit
from cddw.source_ledger.grounding import (
    GroundedSpan,
    GroundingError,
    GroundingPrompt,
    GroundingRequest,
    ground_candidate,
    parse_candidates,
    propose_quotes,
)
from cddw.source_ledger.index import DocumentIndex, load_index
from cddw.source_ledger.models import BBox
from cddw.source_ledger.normalise import normalise_period
from cddw.source_ledger.pdfevidence import narrative_figure, page_fact
from cddw.source_ledger.verify import verify_fact

ROOT = Path(__file__).resolve().parents[1]
D2 = ROOT / "eval" / "source_ledger" / "d2"
FILENAME = "INTU-10K-FY2026-0000896878-26-000037.pdf"
PDF = D2 / "renditions" / FILENAME
MANIFEST = D2 / "manifests" / f"{FILENAME.removesuffix('.pdf')}.manifest.json"
INDEX = D2 / "indices" / "4472967627eca8e461bfdf03a9fed66c394035af2361beb5d07ff4a6c0ef8160.json"
REPORT_MD = ROOT / "eval" / "reports" / "p1-04-grounding.md"
REPORT_JSON = ROOT / "eval" / "reports" / "p1-04-grounding.json"
PAGE = 12
QUOTE = "As of July 31, 2026, we had approximately 18,600 employees in seven countries."
FIGURE = r"approximately ([\d,]+) employees"
NOW = datetime(2026, 11, 27, tzinfo=UTC)


class RunError(RuntimeError):
    """A check in the live run did not hold."""


def _reply(quote: str, **extra: object):
    text = json.dumps({"candidates": [{"quote": quote, **extra}]})

    def model(prompt: GroundingPrompt, /) -> str:
        return text

    return model


def _contains(outer: BBox, inner: BBox) -> bool:
    return (
        outer.x0 <= inner.x0
        and outer.y0 <= inner.y0
        and outer.x1 >= inner.x1
        and outer.y1 >= inner.y1
    )


def _refuse(index: DocumentIndex, raw: str) -> dict[str, str]:
    try:
        candidates = parse_candidates(raw)
        ground_candidate(index, PAGE, candidates[0])
    except GroundingError as error:
        return {"code": error.code.value, "detail": error.detail}
    return {"code": "not_refused", "detail": "the case was expected to be refused"}


def _verification(index: DocumentIndex, manifest: DocumentManifest, span: GroundedSpan) -> bool:
    page = index.page(PAGE)
    figure = narrative_figure(QUOTE, FIGURE, unit=Unit.COUNT)
    fact = page_fact(
        page=page,
        doc_id=manifest.doc_id,
        quote=QUOTE,
        metric_id="headcount",
        period=normalise_period("2026-07-31", period_type=PeriodType.INSTANT),
        value=figure.value,
        unit=Unit.COUNT,
        currency=None,
        scale=1,
        extraction_method=ExtractionMethod.TEXT,
        extractor_version="p1-04-grounding/verifier-only",
        registry_version=1,
        client_id=uuid5(NAMESPACE_URL, "cddw:demo:client:integrals"),
        engagement_id=uuid5(NAMESPACE_URL, "cddw:demo:engagement:intuit-fy2026"),
        entity_id=uuid5(NAMESPACE_URL, "cddw:entity:cik:896878"),
        created_at=datetime.now(UTC),
        created_by="agent:p1-04-grounding",
    )
    verification = verify_fact(fact, index)
    return verification.passed and (fact.quote_char_start, fact.quote_char_end) == (
        span.char_start,
        span.char_end,
    )


def build() -> dict[str, object]:
    if not (PDF.is_file() and MANIFEST.is_file() and INDEX.is_file()):
        raise RunError("the D2 Intuit rendition, manifest or saved index is missing")
    manifest = DocumentManifest.model_validate_json(MANIFEST.read_text(encoding="utf-8"))
    saved = load_index(INDEX)
    if saved.sha256 != manifest.sha256 or saved.doc_id != manifest.doc_id:
        raise RunError("the saved index does not belong to the manifest")

    request = GroundingRequest(path=PDF, manifest=manifest, page=PAGE, metrics=("headcount",))
    model = _reply(QUOTE, metric="headcount", entity="Intuit Inc.", period="2026-07-31")
    spans = propose_quotes(model, request)
    again = propose_quotes(model, request)
    if len(spans) != 1:
        raise RunError(f"the model proposed {len(spans)} spans, expected one")
    span = spans[0]

    page = saved.page(PAGE)
    if page.text[span.char_start : span.char_end] != QUOTE or span.quote != QUOTE:
        raise RunError("the grounded quote does not sit at its offsets")
    words = page.words_covering(span.char_start, span.char_end)
    if not words or not _contains(span.bbox, words[0].bbox):
        raise RunError("the bbox does not contain the first token box")
    if not _contains(span.bbox, words[-1].bbox):
        raise RunError("the bbox does not contain the last token box")
    if not _verification(saved, manifest, span):
        raise RunError("the existing verifier did not pass the grounded span")
    if again != spans:
        raise RunError("a rerun produced a different span")

    refusals = [
        {
            "expected": "quote_not_found",
            "probe": "a sentence absent from the page",
            **_refuse(
                saved,
                json.dumps({"candidates": [{"quote": "No such sentence appears in this filing."}]}),
            ),
        },
        {
            "expected": "model_proposed_value",
            "probe": "the model also returned a value",
            **_refuse(saved, json.dumps({"candidates": [{"quote": QUOTE, "value": "18,600"}]})),
        },
        {
            "expected": "quote_ambiguous",
            "probe": "the quote occurs more than once",
            **_refuse(saved, json.dumps({"candidates": [{"quote": "2026"}]})),
        },
    ]
    for refusal in refusals:
        if refusal["code"] != refusal["expected"]:
            raise RunError(f"refusal {refusal['expected']} came back as {refusal['code']}")
        if QUOTE in str(refusal["detail"]):
            raise RunError("a refusal echoed the quote")

    return {
        "run_at": datetime.now(UTC).isoformat(),
        "document": {
            "filename": manifest.filename,
            "sha256": manifest.sha256,
            "doc_id": str(manifest.doc_id),
            "source_url": manifest.source_url,
            "page": PAGE,
        },
        "model": {
            "stand_in": True,
            "weights_present": False,
            "note": "a fake callable returned the published sentence; no socket opened",
        },
        "grounded": {
            "quote": span.quote,
            "char_start": span.char_start,
            "char_end": span.char_end,
            "bbox": span.bbox.model_dump(),
            "line_bands": [band.model_dump() for band in span.line_bands],
            "occurrence": span.occurrence,
            "metric": span.metric,
            "entity": span.entity,
            "period": span.period,
        },
        "checks": {
            "quote_at_offsets": True,
            "bbox_contains_first_and_last_token": True,
            "verifier_passed": True,
            "idempotent": True,
            "saved_index_agrees": True,
        },
        "refusals": refusals,
        "wrote": {"fact": False, "action": False, "journal": False},
        "database_opened": False,
    }


def _render(record: dict[str, object]) -> None:
    document = record["document"]
    grounded = record["grounded"]
    model = record["model"]
    checks = record["checks"]
    refusals = record["refusals"]
    assert isinstance(document, dict) and isinstance(grounded, dict)
    assert isinstance(model, dict) and isinstance(checks, dict)
    assert isinstance(refusals, list)
    bbox = grounded["bbox"]
    assert isinstance(bbox, dict)
    lines = [
        "# P1-04 — quote grounding on a real page (partial)",
        "",
        f"**Run {record['run_at']}.** Intuit FY2026 10-K rendition "
        f"`{document['filename']}`, physical page {document['page']}. "
        f"Document sha256 `{document['sha256']}`.",
        "",
        "**The model call is a stand-in.** No local-vLLM weights exist on this "
        "machine and no socket was opened. This run proves the wiring, the exact "
        "offsets and bbox, and the refusals; it does **not** measure extraction "
        "quality and P1-04 stays `[~]`.",
        "",
        "## Grounded span",
        "",
        f"- Quote: {grounded['quote']}",
        f"- Character offsets: {grounded['char_start']}..{grounded['char_end']} "
        f"(occurrence {grounded['occurrence']})",
        f"- Bbox: x0 {bbox['x0']}, y0 {bbox['y0']}, x1 {bbox['x1']}, y1 {bbox['y1']}",
        f"- Line bands: {len(grounded['line_bands'])}",
        f"- Model proposals: metric `{grounded['metric']}`, entity "
        f"`{grounded['entity']}`, period `{grounded['period']}`",
        "",
        "The value is not in the span: the model proposed no number. The verifier "
        "check below uses the existing narrative parser to read 18,600 from the "
        "quote, exactly as P1-20 does.",
        "",
        "## Checks",
        "",
        "| Check | Result |",
        "| --- | --- |",
        *[f"| {name} | {value} |" for name, value in checks.items()],
        "",
        "## Refused cases",
        "",
        "| Expected | Returned | Probe | Detail |",
        "| --- | --- | --- | --- |",
        *[
            f"| {item['expected']} | {item['code']} | {item['probe']} | {item['detail']} |"
            for item in refusals
        ],
        "",
        "## What this does not prove",
        "",
        "- Extraction quality: the quote was supplied by a stand-in, not found by a model.",
        "- A real local-vLLM round trip: no weights or server are configured on this machine.",
        "- Catalogue coverage: one quote on one page is not the 200-page reference set.",
        "- Anything was written: the run wrote no fact, action or journal row and did "
        "not open the database.",
        "",
    ]
    REPORT_MD.write_text("\n".join(lines), encoding="utf-8")
    REPORT_JSON.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def main() -> int:
    try:
        record = build()
    except (RunError, GroundingError) as error:
        print(f"FAIL {error}")
        return 2
    _render(record)
    grounded = record["grounded"]
    assert isinstance(grounded, dict)
    print(
        f"grounded page {PAGE}: {grounded['char_start']}..{grounded['char_end']}, "
        f"bbox {grounded['bbox']}, refusals 3/3"
    )
    print(f"report: {REPORT_MD.relative_to(ROOT).as_posix()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
