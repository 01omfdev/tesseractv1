"""T4 — read-only cards and evidence, plus recorded actions (P3-09 to P3-11).

The same stdlib server shape as the ledger: no framework, loopback by default.
The browser gets JSON, page images and one static page; every figure on it comes
from the ledger, not from the page. POST exists for the three review actions and
for recording that a fact's evidence was opened (B-M1). GET /timings and
/timings.csv export the per-fact timing rows; GET /actions.csv exports the
append-only action trail; GET /audit renders both logs as one read-only page.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, parse_qsl, urlencode, urlsplit
from uuid import UUID

from pdfplumber.utils.exceptions import PdfminerException
from pydantic import ValidationError

from ..governance.rbac import ActorRegistry, AuthorizationError, Permission
from ..source_ledger.api import render_page
from ..source_ledger.documents import DocumentManifest
from ..source_ledger.models import Fact
from .actions import ActionError, ActionKind, ActionLog, OverrideReason, actions_csv, record_action
from .audit_page import render_audit_page
from .cards import ClaimCard
from .evidence import EvidencePane, PaneStatus, evidence_pane
from .journal import JournalError, PgActionJournal
from .oidc import COOKIE_NAME, IdentityProvider, OidcError
from .queue import QueueFilterError, filter_cards, parse_queue_filter, queue_facets
from .timing import TimingLog, timings_csv

_STATIC = Path(__file__).with_name("static")
_MAX_BODY = 64 * 1024
_ACTOR_HEADER = "x-actor"
_ActionBackend = ActionLog | PgActionJournal
_FIXED_GET_PERMISSIONS: Mapping[str, Permission] = {
    "/audit": Permission.VIEW_AUDIT,
    "/health": Permission.VIEW_QUEUE,
    "/cards": Permission.READ_CARD,
    "/actions": Permission.VIEW_AUDIT,
    "/actions.csv": Permission.EXPORT_CSV,
    "/timings": Permission.VIEW_AUDIT,
    "/timings.csv": Permission.EXPORT_CSV,
}


@dataclass(frozen=True)
class Request:
    method: str
    target: str
    body: bytes = b""
    headers: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Response:
    status: int
    body: dict[str, Any] | bytes
    content_type: str = "application/json; charset=utf-8"
    headers: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class EvidenceSources:
    """What the pane needs: the fact, its manifest, and its file on disk."""

    facts: Mapping[UUID, Fact]
    documents: Mapping[UUID, Path]
    manifests: Mapping[UUID, DocumentManifest]


def _not_found(target: str) -> Response:
    return Response(404, {"error": f"no route for {target}"})


def _pane_for(fact: Fact, sources: EvidenceSources) -> EvidencePane:
    return evidence_pane(
        fact,
        sources.manifests.get(fact.source_doc_id),
        sources.documents.get(fact.source_doc_id),
    )


def _actor_from(headers: Mapping[str, str]) -> str | None:
    for name, value in headers.items():
        if name.lower() == _ACTOR_HEADER:
            actor = value.strip()
            return actor or None
    return None


def _cookie_from(headers: Mapping[str, str]) -> str | None:
    for name, value in headers.items():
        if name.lower() != "cookie":
            continue
        for part in value.split(";"):
            key, separator, cookie = part.strip().partition("=")
            if separator and key == COOKIE_NAME:
                return cookie
    return None


def _auth_route(request: Request, identity: IdentityProvider) -> Response | None:
    path = urlsplit(request.target).path.rstrip("/") or "/"
    if path not in ("/auth/login", "/auth/callback"):
        return None
    if request.method != "GET":
        return Response(405, {"error": "only GET is served for sign-in"})
    if path == "/auth/login":
        try:
            location = identity.authorization_url()
        except OidcError as exc:
            return Response(exc.status, {"error": str(exc)})
        return Response(302, {"status": "redirect"}, headers={"Location": location})
    try:
        session, cookie = identity.complete_login(parse_qs(urlsplit(request.target).query))
    except OidcError as exc:
        return Response(exc.status, {"error": str(exc)})
    return Response(
        303,
        {"status": "signed in", "subject": session.subject, "role": session.role.value},
        headers={"Location": "/", "Set-Cookie": identity.cookie_header(cookie)},
    )


def _actor_from_request(request: Request) -> str | None:
    header = _actor_from(request.headers)
    if header is not None:
        return header
    for value in parse_qs(urlsplit(request.target).query).get("actor", ()):
        actor = value.strip()
        if actor:
            return actor
    return None


def _without_actor_query(query: str) -> str:
    pairs = [
        (key, value) for key, value in parse_qsl(query, keep_blank_values=True) if key != "actor"
    ]
    return urlencode(pairs)


def _unauthorized(error: AuthorizationError) -> Response:
    return Response(
        403,
        {
            "error": str(error),
            "actor": error.actor,
            "permission": error.permission.value,
            "reason": error.reason,
        },
    )


def _authorize(
    rbac: ActorRegistry | None,
    actor: str | None,
    permission: Permission,
) -> Response | None:
    if rbac is None:
        return None
    try:
        rbac.authorize(actor or "", permission)
    except AuthorizationError as exc:
        return _unauthorized(exc)
    return None


def _action_permission(action: ActionKind) -> Permission:
    return Permission.OVERRIDE if action is ActionKind.OVERRIDE else Permission.DECIDE_CARD


def _queue_route(
    segments: list[str],
    query: str,
    cards: tuple[ClaimCard, ...],
    *,
    rbac: ActorRegistry | None = None,
    actor: str | None = None,
) -> Response | None:
    if segments != ["queue"]:
        return None
    try:
        criteria = parse_queue_filter(query)
    except QueueFilterError as exc:
        return Response(400, {"error": str(exc)})
    denied = _authorize(rbac, actor, Permission.VIEW_QUEUE)
    if denied is not None:
        return denied
    selected = filter_cards(cards, criteria)
    return Response(
        200,
        {
            "cards": [card.model_dump(mode="json") for card in selected],
            "total": len(cards),
            "matched": len(selected),
            "facets": queue_facets(cards).as_dict(),
        },
    )


def _evidence_route(
    segments: list[str],
    sources: EvidenceSources | None,
    *,
    rbac: ActorRegistry | None = None,
    actor: str | None = None,
) -> Response | None:
    if not segments or segments[0] != "evidence":
        return None

    if len(segments) == 2:
        try:
            fact_id = UUID(segments[1])
        except ValueError:
            return Response(400, {"error": "fact id is not a UUID"})
        denied = _authorize(rbac, actor, Permission.OPEN_EVIDENCE)
        if denied is not None:
            return denied
        if sources is None:
            return Response(404, {"error": "no evidence source is served"})
        fact = sources.facts.get(fact_id)
        if fact is None:
            return Response(404, {"error": "no fact for that id"})
        return Response(200, {"pane": _pane_for(fact, sources).model_dump(mode="json")})

    if len(segments) == 3 and segments[2] == "page.png":
        try:
            fact_id = UUID(segments[1])
        except ValueError:
            return Response(400, {"error": "fact id is not a UUID"})
        denied = _authorize(rbac, actor, Permission.OPEN_EVIDENCE)
        if denied is not None:
            return denied
        if sources is None:
            return Response(404, {"error": "no evidence source is served"})
        fact = sources.facts.get(fact_id)
        if fact is None:
            return Response(404, {"error": "no fact for that id"})
        pane = _pane_for(fact, sources)
        if pane.status is not PaneStatus.SHOWN or pane.page is None:
            return Response(404, {"error": pane.detail})
        path = sources.documents[fact.source_doc_id]
        try:
            png, _, _ = render_page(path, pane.page)
        except (PdfminerException, OSError) as exc:
            return Response(500, {"error": f"page render failed: {exc}"})
        return Response(200, png, "image/png")

    return None


def _open_route(
    request: Request,
    sources: EvidenceSources | None,
    timings: TimingLog | None,
    *,
    rbac: ActorRegistry | None = None,
    actor: str | None = None,
) -> Response | None:
    segments = [segment for segment in urlsplit(request.target).path.split("/") if segment]
    if len(segments) != 3 or segments[0] != "facts" or segments[2] != "opened":
        return None
    try:
        fact_id = UUID(segments[1])
    except ValueError:
        return Response(400, {"error": "fact id is not a UUID"})
    denied = _authorize(
        rbac,
        actor if actor is not None else _actor_from(request.headers),
        Permission.OPEN_EVIDENCE,
    )
    if denied is not None:
        return denied
    if sources is None or fact_id not in sources.facts:
        return Response(404, {"error": "no fact for that id"})
    if timings is None:
        return Response(503, {"error": "no timing log is served"})
    timings.opened(fact_id, datetime.now(UTC))
    return Response(200, {"status": "opened", "fact_id": str(fact_id)})


def _action_route(
    request: Request,
    cards: tuple[ClaimCard, ...],
    log: _ActionBackend | None,
    timings: TimingLog | None = None,
    *,
    rbac: ActorRegistry | None = None,
    verified_actor: str | None = None,
) -> Response | None:
    segments = [segment for segment in urlsplit(request.target).path.split("/") if segment]
    if len(segments) != 3 or segments[0] != "cards" or segments[2] != "actions":
        return None
    try:
        claim_id = UUID(segments[1])
    except ValueError:
        return Response(400, {"error": "claim id is not a UUID"})

    try:
        payload = json.loads(request.body or b"{}")
    except json.JSONDecodeError:
        return Response(400, {"error": "the body is not JSON"})
    if not isinstance(payload, dict):
        return Response(400, {"error": "the body must be a JSON object"})
    unknown = set(payload) - {"action", "actor", "reason", "comment"}
    if unknown:
        return Response(400, {"error": "unknown field(s): " + ", ".join(sorted(unknown))})
    action_raw = payload.get("action")
    body_actor = payload.get("actor")
    if not isinstance(action_raw, str):
        return Response(400, {"error": "action is a required string"})
    try:
        action = ActionKind(action_raw)
    except ValueError:
        return Response(400, {"error": f"unknown action {action_raw!r}"})
    if verified_actor is None:
        if not isinstance(body_actor, str):
            return Response(400, {"error": "action and actor are required strings"})
        if not body_actor.strip():
            return Response(400, {"error": "actor must be a non-blank name"})
        actor = body_actor
    else:
        if body_actor is not None and not isinstance(body_actor, str):
            return Response(400, {"error": "actor must be a string when sent"})
        if isinstance(body_actor, str) and body_actor.strip() not in ("", verified_actor):
            return _unauthorized(
                AuthorizationError(
                    verified_actor,
                    _action_permission(action),
                    f"the body names actor {body_actor.strip()!r}",
                )
            )
        actor = verified_actor

    reason: OverrideReason | None = None
    comment: str | None = None
    if action is ActionKind.OVERRIDE:
        reason_raw = payload.get("reason")
        comment_raw = payload.get("comment")
        if not isinstance(reason_raw, str) or not isinstance(comment_raw, str):
            return Response(400, {"error": "an override requires a reason code and a comment"})
        comment = comment_raw
        try:
            reason = OverrideReason(reason_raw)
        except ValueError:
            codes = ", ".join(code.value for code in OverrideReason)
            return Response(400, {"error": f"unknown reason code {reason_raw!r}; expected {codes}"})
    elif "reason" in payload or "comment" in payload:
        return Response(400, {"error": "only an override carries a reason code and comment"})

    permission = _action_permission(action)
    transport_actor = _actor_from(request.headers)
    if transport_actor is not None and transport_actor != actor:
        return _unauthorized(
            AuthorizationError(
                transport_actor,
                permission,
                f"the body names actor {actor!r}",
            )
        )
    denied = _authorize(rbac, actor, permission)
    if denied is not None:
        return denied

    card = next((item for item in cards if item.claim_id == claim_id), None)
    if card is None:
        return Response(404, {"error": "no card for that claim"})

    try:
        recorded = record_action(
            card, action, actor, datetime.now(UTC), reason=reason, comment=comment
        )
    except ActionError as exc:
        return Response(409, {"error": str(exc)})
    except ValidationError as exc:
        message = exc.errors()[0]["msg"].removeprefix("Value error, ")
        return Response(400, {"error": message})
    if log is None:
        return Response(503, {"error": "no action log is served"})
    try:
        log.append(recorded)
    except JournalError as exc:
        return Response(409, {"error": exc.detail})
    if timings is not None:
        timings.record(recorded)
    return Response(201, {"action": recorded.model_dump(mode="json")})


def handle_request(
    request: Request,
    cards: tuple[ClaimCard, ...],
    sources: EvidenceSources | None = None,
    log: _ActionBackend | None = None,
    timings: TimingLog | None = None,
    *,
    rbac: ActorRegistry | None = None,
    identity: IdentityProvider | None = None,
) -> Response:
    verified_actor: str | None = None
    if identity is not None:
        auth = _auth_route(request, identity)
        if auth is not None:
            return auth
        claimed = _actor_from_request(request)
        if claimed is not None:
            return Response(
                400,
                {"error": "identity is asserted by the session, not by the caller"},
            )
        if request.method == "GET":
            shell = urlsplit(request.target).path.rstrip("/") or "/"
            if shell in ("/", "/index.html"):
                page = _STATIC / "index.html"
                if not page.is_file():
                    return Response(500, {"error": "the page is missing from the build"})
                return Response(200, page.read_bytes(), "text/html; charset=utf-8")
        try:
            session = identity.authenticate(_cookie_from(request.headers))
        except OidcError as exc:
            return Response(exc.status, {"error": str(exc)})
        verified_actor = session.subject
        rbac = ActorRegistry({session.subject: session.role})

    if request.method == "POST":
        opened = _open_route(request, sources, timings, rbac=rbac, actor=verified_actor)
        if opened is not None:
            return opened
        action = _action_route(
            request, cards, log, timings, rbac=rbac, verified_actor=verified_actor
        )
        if action is None:
            return Response(405, {"error": "POST is served for opens and for actions only"})
        return action
    if request.method != "GET":
        return Response(405, {"error": "only GET is served"})

    path = urlsplit(request.target).path.rstrip("/") or "/"
    segments = [segment for segment in path.split("/") if segment]
    actor = verified_actor if identity is not None else _actor_from_request(request)

    queue = _queue_route(
        segments,
        _without_actor_query(urlsplit(request.target).query),
        cards,
        rbac=rbac,
        actor=actor,
    )
    if queue is not None:
        return queue

    # The static shell carries no ledger data and is where the reviewer name is
    # entered; every route that does carry data maps to one permission.
    if path in ("/", "/index.html"):
        page = _STATIC / "index.html"
        if not page.is_file():
            return Response(500, {"error": "the page is missing from the build"})
        return Response(200, page.read_bytes(), "text/html; charset=utf-8")

    fixed = _FIXED_GET_PERMISSIONS.get(path)
    if fixed is not None:
        denied = _authorize(rbac, actor, fixed)
        if denied is not None:
            return denied

    if path == "/audit":
        actions = () if log is None else log.actions()
        timing_rows = () if timings is None else timings.rows()
        return Response(
            200,
            render_audit_page(actions, timing_rows, actor=actor).encode(),
            "text/html; charset=utf-8",
        )

    if path == "/health":
        return Response(200, {"status": "ok", "cards": len(cards)})

    if path == "/cards":
        return Response(200, {"cards": [card.model_dump(mode="json") for card in cards]})

    if path == "/actions":
        actions = () if log is None else log.actions()
        return Response(200, {"actions": [action.model_dump(mode="json") for action in actions]})

    if path == "/actions.csv":
        actions = () if log is None else log.actions()
        return Response(200, actions_csv(actions).encode(), "text/csv; charset=utf-8")

    if path == "/timings":
        timings_rows = () if timings is None else timings.rows()
        return Response(200, {"timings": [row.as_export_row() for row in timings_rows]})

    if path == "/timings.csv":
        timings_rows = () if timings is None else timings.rows()
        return Response(200, timings_csv(timings_rows).encode(), "text/csv; charset=utf-8")

    if len(segments) == 2 and segments[0] == "cards":
        try:
            claim_id = UUID(segments[1])
        except ValueError:
            return Response(400, {"error": "claim id is not a UUID"})
        denied = _authorize(rbac, actor, Permission.READ_CARD)
        if denied is not None:
            return denied
        for card in cards:
            if card.claim_id == claim_id:
                return Response(200, {"card": card.model_dump(mode="json")})
        return Response(404, {"error": "no card for that claim"})

    if len(segments) == 3 and segments[0] == "cards" and segments[2] == "actions":
        return Response(405, {"error": "actions are recorded with POST"})

    if len(segments) == 3 and segments[0] == "facts" and segments[2] == "opened":
        return Response(405, {"error": "fact opens are recorded with POST"})

    evidence = _evidence_route(segments, sources, rbac=rbac, actor=actor)
    if evidence is not None:
        return evidence

    return _not_found(request.target)


def build_server(
    cards: tuple[ClaimCard, ...],
    sources: EvidenceSources | None = None,
    log: _ActionBackend | None = None,
    host: str = "127.0.0.1",
    port: int = 8001,
    timings: TimingLog | None = None,
    *,
    rbac: ActorRegistry,
    identity: IdentityProvider | None = None,
) -> ThreadingHTTPServer:
    """Build the loopback server without starting it; ``serve`` blocks on it."""
    session = ActionLog() if log is None else log
    clock = TimingLog() if timings is None else timings

    class Handler(BaseHTTPRequestHandler):
        def _respond(self, response: Response) -> None:
            body = (
                response.body
                if isinstance(response.body, bytes)
                else json.dumps(response.body).encode()
            )
            self.send_response(response.status)
            self.send_header("Content-Type", response.content_type)
            self.send_header("Content-Length", str(len(body)))
            for name, value in response.headers.items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)

        def _request(self, method: str, body: bytes = b"") -> Request:
            return Request(method, self.path, body, headers=dict(self.headers.items()))

        def do_GET(self) -> None:
            self._respond(
                handle_request(
                    self._request("GET"),
                    cards,
                    sources,
                    session,
                    clock,
                    rbac=rbac,
                    identity=identity,
                )
            )

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0") or 0)
            if length > _MAX_BODY:
                self._respond(Response(413, {"error": "the body is too large"}))
                return
            body = self.rfile.read(length) if length else b""
            self._respond(
                handle_request(
                    self._request("POST", body),
                    cards,
                    sources,
                    session,
                    clock,
                    rbac=rbac,
                    identity=identity,
                )
            )

        def log_message(self, format: str, *args: object) -> None:
            return

    return ThreadingHTTPServer((host, port), Handler)


def serve(
    cards: tuple[ClaimCard, ...],
    sources: EvidenceSources | None = None,
    log: _ActionBackend | None = None,
    host: str = "127.0.0.1",
    port: int = 8001,
    timings: TimingLog | None = None,
    *,
    rbac: ActorRegistry,
    identity: IdentityProvider | None = None,
) -> None:
    build_server(
        cards,
        sources,
        log,
        host,
        port,
        timings,
        rbac=rbac,
        identity=identity,
    ).serve_forever()

# API endpoint validation with Pydantic
from pydantic import BaseModel, Field
class APIRequest(BaseModel):
    endpoint: str = Field(...)
    payload: dict = Field(default_factory=dict)
