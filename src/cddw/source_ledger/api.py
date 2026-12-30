from __future__ import annotations

import io
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, ClassVar
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

import pdfplumber
from pdfplumber.utils.exceptions import PdfminerException
from pydantic import ValidationError

from .enums import FactStatus
from .models import Fact
from .query import FactQuery, audit_fact, query_facts

_SINGLE_PARAMS = (
    "client_id",
    "engagement_id",
    "entity_id",
    "metric_id",
    "period_start",
    "period_end",
)
_ALLOWED_PARAMS = frozenset({*_SINGLE_PARAMS, "status"})
PAGE_SCALE = 2.0
_STATIC = Path(__file__).with_name("static")


@dataclass(frozen=True)
class Request:
    method: str
    target: str


@dataclass(frozen=True)
class Response:
    status: int
    body: dict[str, Any] | bytes
    content_type: str = "application/json; charset=utf-8"


def _single(params: dict[str, list[str]], name: str) -> str | None:
    values = params.get(name)
    if values is None:
        return None
    if len(values) != 1:
        raise ValueError(f"{name} may be given once")
    return values[0]


def _uuid_param(params: dict[str, list[str]], name: str) -> UUID | None:
    raw = _single(params, name)
    return UUID(raw) if raw is not None else None


def _date_param(params: dict[str, list[str]], name: str) -> date | None:
    raw = _single(params, name)
    return date.fromisoformat(raw) if raw is not None else None


def _parse_query(query: str) -> FactQuery:
    params = parse_qs(query, keep_blank_values=True)
    unknown = set(params) - _ALLOWED_PARAMS
    if unknown:
        raise ValueError("unknown query parameter(s): " + ", ".join(sorted(unknown)))
    try:
        return FactQuery(
            client_id=_uuid_param(params, "client_id"),
            engagement_id=_uuid_param(params, "engagement_id"),
            entity_id=_uuid_param(params, "entity_id"),
            metric_id=_single(params, "metric_id"),
            period_start=_date_param(params, "period_start"),
            period_end=_date_param(params, "period_end"),
            statuses=tuple(FactStatus(value) for value in params.get("status", ())),
        )
    except ValidationError as exc:
        raise ValueError(exc.errors()[0]["msg"]) from exc


def _facts_payload(facts: Iterable[Fact]) -> list[dict[str, Any]]:
    return [fact.model_dump(mode="json") for fact in facts]


def render_page(
    path: Path, page_number: int, *, scale: float = PAGE_SCALE
) -> tuple[bytes, float, float]:
    """Render one page to PNG at ``scale`` pixels per point; returns (png, width, height)."""
    with pdfplumber.open(str(path)) as pdf:
        if not 1 <= page_number <= len(pdf.pages):
            raise KeyError(f"page {page_number} is outside 1..{len(pdf.pages)}")
        page = pdf.pages[page_number - 1]
        image = page.to_image(resolution=72 * scale)
        buffer = io.BytesIO()
        image.original.save(buffer, format="PNG")
        return buffer.getvalue(), float(page.width), float(page.height)


def _document_page(segments: list[str], documents: Mapping[UUID, Path]) -> Response:
    doc_id = UUID(segments[1])
    name = segments[3]
    page_number = int(name.rsplit(".", 1)[0])
    path = documents.get(doc_id)
    if path is None:
        raise KeyError(f"{doc_id}: document is not served")
    if name.endswith(".json"):
        _, width, height = render_page(path, page_number)
        return Response(
            200,
            {
                "doc_id": str(doc_id),
                "page": page_number,
                "width": width,
                "height": height,
                "image": f"/documents/{doc_id}/pages/{page_number}.png",
            },
        )
    png, _, _ = render_page(path, page_number)
    return Response(200, png, content_type="image/png")


def handle_request(
    request: Request,
    facts: tuple[Fact, ...],
    documents: Mapping[UUID, Path] | None = None,
) -> Response:
    """Route one request. No auth: the listener is loopback-only by default."""
    if request.method != "GET":
        return Response(405, {"error": "only GET is supported"})
    parts = urlsplit(request.target)
    segments = [segment for segment in parts.path.split("/") if segment]
    served = documents or {}
    try:
        if segments in ([], ["index.html"]):
            return Response(
                200,
                (_STATIC / "index.html").read_bytes(),
                content_type="text/html; charset=utf-8",
            )
        if segments == ["health"]:
            return Response(200, {"status": "ok"})
        if segments == ["facts"]:
            query = _parse_query(parts.query)
            return Response(200, {"facts": _facts_payload(query_facts(facts, query))})
        if len(segments) == 3 and segments[0] == "facts" and segments[2] == "audit":
            fact_id = UUID(segments[1])
            audit = audit_fact(fact_id, facts)
            return Response(200, audit.model_dump(mode="json"))
        if len(segments) == 4 and segments[0] == "documents" and segments[2] == "pages":
            if not segments[3].endswith((".png", ".json")):
                raise ValueError(f"unsupported page format {segments[3]!r}")
            return _document_page(segments, served)
    except ValueError as exc:
        return Response(400, {"error": str(exc)})
    except KeyError as exc:
        return Response(404, {"error": str(exc.args[0])})
    except (PdfminerException, OSError) as exc:
        return Response(500, {"error": f"page render failed: {exc}"})
    return Response(404, {"error": f"no route for {parts.path}"})


def load_facts(path: Path) -> tuple[Fact, ...]:
    """Read a fact list from JSON: either a list or an object with a ``facts`` list."""
    raw: Any = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(raw, dict):
        raw = raw.get("facts")
    if not isinstance(raw, list):
        raise ValueError(f"{path.name}: expected a list of facts")
    return tuple(Fact.model_validate(item) for item in raw)


class _Handler(BaseHTTPRequestHandler):
    facts: ClassVar[tuple[Fact, ...]] = ()
    documents: ClassVar[dict[UUID, Path]] = {}

    def do_GET(self) -> None:
        response = handle_request(
            Request(method="GET", target=self.path), self.facts, self.documents
        )
        body = (
            response.body
            if isinstance(response.body, bytes)
            else json.dumps(response.body, ensure_ascii=False).encode("utf-8")
        )
        self.send_response(response.status)
        self.send_header("Content-Type", response.content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def serve(
    facts: Iterable[Fact],
    documents: Mapping[UUID, Path] | None = None,
    *,
    host: str = "127.0.0.1",
    port: int = 8000,
) -> None:
    """Serve the ledger UI and read API. Loopback by default; there is no auth yet."""
    _Handler.facts = tuple(facts)
    _Handler.documents = dict(documents or {})
    with ThreadingHTTPServer((host, port), _Handler) as server:
        server.serve_forever()

# API endpoint rate limiting
API_RATE_LIMIT = 100
