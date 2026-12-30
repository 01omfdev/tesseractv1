"""P1-04 — quote grounding: a model-proposed quote to a page span and bbox.

The model may propose a metric, entity, period and a verbatim quote, and nothing
else (F4). ``propose_quotes`` builds the page index from the manifest (which
re-hashes the file), asks an injected callable for candidates, and locates each
quote case-sensitively in the normalised page text. Counts, offsets and boxes
come from the index, never from the model; every ambiguity is a named refusal.

Nothing is written here: the returned frozen span can later be dressed into a
PROPOSED fact and handed to ``write_fact``. Production wiring is
``ModelClientQuotes(ModelClient(...))``; the client in ``governance.inference``
refuses every vendor route. Page text is kept out of every repr, log line and
error message.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from enum import StrEnum
from pathlib import Path
from typing import Protocol, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from ..governance.inference import ModelClient
from .documents import DocumentManifest
from .index import DocumentIndex, IndexBuildError, IndexIntegrityError, PageIndex, build_index
from .models import BBox

MAX_QUOTE_CHARS = 2000
VALUE_FIELDS = frozenset({"value", "values", "amount", "amounts", "number", "numbers"})
INSTRUCTION = (
    'Return JSON only: {"candidates": [{"metric": "...", "entity": "...", '
    '"period": "...", "quote": "..."}]}. The quote must be verbatim from the page. '
    "Do not propose a value, amount or number; values come from the parser, not the model."
)


class GroundingCode(StrEnum):
    """Stable refusal codes; one negative test pins each."""

    NO_TEXT_LAYER = "no_text_layer"
    PAGE_OUTSIDE_INDEX = "page_outside_index"
    HASH_MISMATCH = "hash_mismatch"
    INDEX_MISMATCH = "index_mismatch"
    DOCUMENT_UNREADABLE = "document_unreadable"
    QUOTE_BLANK = "quote_blank"
    QUOTE_TOO_LONG = "quote_too_long"
    QUOTE_NOT_FOUND = "quote_not_found"
    QUOTE_AMBIGUOUS = "quote_ambiguous"
    OCCURRENCE_OUT_OF_RANGE = "occurrence_out_of_range"
    OFFSET_DISAGREEMENT = "offset_disagreement"
    TOKEN_NO_BOX = "token_no_box"
    UNKNOWN_FIELD = "unknown_field"
    MALFORMED_MODEL_OUTPUT = "malformed_model_output"
    MODEL_PROPOSED_VALUE = "model_proposed_value"
    NO_CANDIDATES = "no_candidates"
    MODEL_FAILED = "model_failed"


class GroundingError(Exception):
    """A quote cannot be grounded; no page text is in the message."""

    def __init__(self, code: GroundingCode, detail: str) -> None:
        super().__init__(f"{code.value}: {detail}")
        self.code = code
        self.detail = detail


class GroundingPrompt(BaseModel):
    """What the model sees; the page text is present but never in its repr."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    instruction: str = Field(min_length=1)
    page: int = Field(ge=1)
    metrics: tuple[str, ...] = ()
    page_text: str = Field(repr=False, min_length=1)


class QuoteModel(Protocol):
    """A callable that answers one grounding prompt with JSON text."""

    def __call__(self, prompt: GroundingPrompt, /) -> str: ...


class GroundingCandidate(BaseModel):
    """The only fields a model may propose (F4); a value is a refusal, not a field."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    quote: str = Field(repr=False, min_length=1)
    metric: str | None = None
    entity: str | None = None
    period: str | None = None
    char_start: int | None = Field(default=None, ge=0)
    char_end: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def _offsets(self) -> Self:
        if (self.char_start is None) != (self.char_end is None):
            raise ValueError("char_start and char_end are both set or both None")
        if (
            self.char_start is not None
            and self.char_end is not None
            and self.char_end <= self.char_start
        ):
            raise ValueError("char_end must exceed char_start")
        return self


class GroundedSpan(BaseModel):
    """A quote's exact place on one page, measured from the index."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    doc_id: UUID
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    page: int = Field(ge=1)
    occurrence: int = Field(ge=0)
    quote: str = Field(repr=False, min_length=1)
    char_start: int = Field(ge=0)
    char_end: int = Field(ge=1)
    bbox: BBox
    line_bands: tuple[BBox, ...] = ()
    metric: str | None = None
    entity: str | None = None
    period: str | None = None


class GroundingRequest(BaseModel):
    """A document, a page, and the metrics the model may propose."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    path: Path
    manifest: DocumentManifest
    page: int = Field(ge=1)
    metrics: tuple[str, ...] = ()
    occurrence: int | None = Field(default=None, ge=0)


class ModelClientQuotes:
    """The production callable: one non-streaming completion over the approved route."""

    def __init__(self, client: ModelClient) -> None:
        self._client = client

    def __repr__(self) -> str:
        settings = self._client.settings
        return f"ModelClientQuotes(endpoint={settings.endpoint!r}, model={settings.model!r})"

    def __call__(self, prompt: GroundingPrompt, /) -> str:
        messages = (
            {"role": "system", "content": prompt.instruction},
            {"role": "user", "content": prompt.page_text},
        )
        return self._client.complete(messages).text


def parse_candidates(raw: str) -> tuple[GroundingCandidate, ...]:
    """The model's JSON into candidates; every shape problem is a named refusal."""
    try:
        document: object = json.loads(raw)
    except ValueError:
        raise GroundingError(
            GroundingCode.MALFORMED_MODEL_OUTPUT, "the model response is not JSON"
        ) from None

    if isinstance(document, list):
        items: object = document
    elif isinstance(document, dict):
        if "candidates" not in document:
            raise GroundingError(
                GroundingCode.MALFORMED_MODEL_OUTPUT,
                "the model response must be a list or an object with candidates",
            )
        extra = sorted(str(key) for key in document if key != "candidates")
        if extra:
            raise GroundingError(
                GroundingCode.UNKNOWN_FIELD,
                "the model envelope carries field(s) the contract does not allow: "
                + ", ".join(extra),
            )
        items = document["candidates"]
    else:
        raise GroundingError(
            GroundingCode.MALFORMED_MODEL_OUTPUT, "the model response is not a JSON container"
        )

    if not isinstance(items, list):
        raise GroundingError(
            GroundingCode.MALFORMED_MODEL_OUTPUT, "the candidates field is not a list"
        )
    if not items:
        raise GroundingError(GroundingCode.NO_CANDIDATES, "the model proposed no quote")

    candidates: list[GroundingCandidate] = []
    for item in items:
        if not isinstance(item, dict):
            raise GroundingError(
                GroundingCode.MALFORMED_MODEL_OUTPUT, "a candidate is not a JSON object"
            )
        proposed = {str(key).casefold() for key in item}
        if proposed & VALUE_FIELDS:
            raise GroundingError(
                GroundingCode.MODEL_PROPOSED_VALUE,
                "the model proposed a value; values come from the parser, not the model",
            )
        try:
            candidates.append(GroundingCandidate.model_validate(item))
        except ValidationError as error:
            unknown = sorted(
                {
                    str(problem["loc"][0])
                    for problem in error.errors()
                    if problem.get("type") == "extra_forbidden" and problem.get("loc")
                }
            )
            if unknown:
                raise GroundingError(
                    GroundingCode.UNKNOWN_FIELD,
                    "the candidate carries field(s) the contract does not allow: "
                    + ", ".join(unknown),
                ) from None
            raise GroundingError(
                GroundingCode.MALFORMED_MODEL_OUTPUT,
                "the model candidate does not match the grounding contract",
            ) from None
    return tuple(candidates)


def propose_quotes(model: QuoteModel, request: GroundingRequest) -> tuple[GroundedSpan, ...]:
    """Index the document, ask the model, and ground every proposed quote."""
    index = _index(request)
    page = _page(index, request.page)
    prompt = _prompt(page, request.metrics)
    try:
        raw = model(prompt)
    except Exception as error:
        raise GroundingError(
            GroundingCode.MODEL_FAILED, f"the model call failed with {type(error).__name__}"
        ) from None
    if not isinstance(raw, str):
        raise GroundingError(GroundingCode.MALFORMED_MODEL_OUTPUT, "the model returned no text")
    return ground_all(index, request.page, parse_candidates(raw), occurrence=request.occurrence)


def ground_all(
    index: DocumentIndex,
    page: int,
    candidates: Sequence[GroundingCandidate],
    occurrence: int | None = None,
) -> tuple[GroundedSpan, ...]:
    """Ground every candidate against one page; an empty proposal is refused."""
    if not candidates:
        raise GroundingError(GroundingCode.NO_CANDIDATES, "no candidate was supplied")
    return tuple(ground_candidate(index, page, candidate, occurrence) for candidate in candidates)


def ground_candidate(
    index: DocumentIndex,
    page: int,
    candidate: GroundingCandidate,
    occurrence: int | None = None,
) -> GroundedSpan:
    """Locate one quote exactly, then take the bbox from its first and last tokens.

    ``occurrence`` is the only way a repeated quote is grounded; the first hit is
    never guessed.
    """
    page_index = _page(index, page)
    quote = candidate.quote
    if quote.strip() == "":
        raise GroundingError(GroundingCode.QUOTE_BLANK, "the proposed quote is blank")
    if len(quote) > MAX_QUOTE_CHARS:
        raise GroundingError(
            GroundingCode.QUOTE_TOO_LONG,
            f"the proposed quote is {len(quote)} characters; the limit is {MAX_QUOTE_CHARS}",
        )

    hits = _hits(page_index.text, quote)
    if not hits:
        raise GroundingError(
            GroundingCode.QUOTE_NOT_FOUND,
            f"the quote is not on page {page_index.page_number}",
        )
    if len(hits) > 1 and occurrence is None:
        raise GroundingError(
            GroundingCode.QUOTE_AMBIGUOUS,
            f"the quote occurs {len(hits)} times on page {page_index.page_number}; "
            "an occurrence index is required",
        )
    used = 0 if occurrence is None else occurrence
    if used >= len(hits):
        raise GroundingError(
            GroundingCode.OCCURRENCE_OUT_OF_RANGE,
            f"occurrence {used} is outside 0..{len(hits) - 1}",
        )
    start = hits[used]
    end = start + len(quote)

    if (candidate.char_start is not None or candidate.char_end is not None) and (
        candidate.char_start != start or candidate.char_end != end
    ):
        raise GroundingError(
            GroundingCode.OFFSET_DISAGREEMENT,
            f"the model claimed offsets {candidate.char_start}..{candidate.char_end}; "
            f"the quote sits at {start}..{end}",
        )

    words = page_index.words_covering(start, end)
    tokens = quote.split()
    if not words or words[0].text != tokens[0] or words[-1].text != tokens[-1]:
        raise GroundingError(
            GroundingCode.TOKEN_NO_BOX,
            "the quote's first or last token has no word box on the page",
        )

    first, last = words[0].bbox, words[-1].bbox
    bbox = BBox(
        x0=min(first.x0, last.x0),
        y0=min(first.y0, last.y0),
        x1=max(first.x1, last.x1),
        y1=max(first.y1, last.y1),
    )
    return GroundedSpan(
        doc_id=index.doc_id,
        sha256=index.sha256,
        page=page_index.page_number,
        occurrence=used,
        quote=page_index.text[start:end],
        char_start=start,
        char_end=end,
        bbox=bbox,
        line_bands=_line_bands(tuple(word.bbox for word in words)),
        metric=candidate.metric,
        entity=candidate.entity,
        period=candidate.period,
    )


def _hits(text: str, quote: str) -> tuple[int, ...]:
    found: list[int] = []
    start = 0
    while (at := text.find(quote, start)) != -1:
        found.append(at)
        start = at + 1
    return tuple(found)


def _line_bands(boxes: tuple[BBox, ...]) -> tuple[BBox, ...]:
    bands: list[BBox] = []
    for box in boxes:
        if bands and box.y0 <= bands[-1].y1 and box.y1 >= bands[-1].y0:
            prior = bands[-1]
            bands[-1] = BBox(
                x0=min(prior.x0, box.x0),
                y0=min(prior.y0, box.y0),
                x1=max(prior.x1, box.x1),
                y1=max(prior.y1, box.y1),
            )
        else:
            bands.append(box)
    return tuple(bands)


def _page(index: DocumentIndex, number: int) -> PageIndex:
    if not 1 <= number <= index.page_count:
        raise GroundingError(
            GroundingCode.PAGE_OUTSIDE_INDEX, f"page {number} is outside 1..{index.page_count}"
        )
    return index.page(number)


def _prompt(page: PageIndex, metrics: Sequence[str]) -> GroundingPrompt:
    instruction = INSTRUCTION
    if metrics:
        instruction += " Metrics allowed: " + ", ".join(metrics) + "."
    return GroundingPrompt(
        instruction=instruction,
        page=page.page_number,
        metrics=tuple(metrics),
        page_text=page.text,
    )


def _index(request: GroundingRequest) -> DocumentIndex:
    try:
        return build_index(request.path, request.manifest)
    except IndexIntegrityError as error:
        if "sha256" in str(error):
            raise GroundingError(
                GroundingCode.HASH_MISMATCH,
                f"{request.path.name}: the file changed since its manifest was recorded",
            ) from None
        raise GroundingError(
            GroundingCode.INDEX_MISMATCH,
            f"{request.path.name}: the indexed page count does not match the manifest",
        ) from None
    except IndexBuildError:
        raise GroundingError(
            GroundingCode.NO_TEXT_LAYER,
            f"{request.path.name}: the document has no indexable PDF text layer",
        ) from None
    except ValidationError:
        raise GroundingError(
            GroundingCode.INDEX_MISMATCH,
            f"{request.path.name}: the index does not match its manifest",
        ) from None
    except OSError:
        raise GroundingError(
            GroundingCode.DOCUMENT_UNREADABLE, f"{request.path.name}: the file cannot be read"
        ) from None


__all__ = [
    "INSTRUCTION",
    "MAX_QUOTE_CHARS",
    "VALUE_FIELDS",
    "GroundedSpan",
    "GroundingCandidate",
    "GroundingCode",
    "GroundingError",
    "GroundingPrompt",
    "GroundingRequest",
    "ModelClientQuotes",
    "QuoteModel",
    "ground_all",
    "ground_candidate",
    "parse_candidates",
    "propose_quotes",
]

# Grounding reference validation with URI scheme
GROUNDING_URI_SCHEMES = ["http", "https", "ftp", "file"]
