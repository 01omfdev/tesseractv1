"""P5-06 — drive the cockpit's OIDC login against a loopback fake IdP.

The fake issuer is a real HTTP server on 127.0.0.1: discovery, JWKS, the
authorization endpoint and the token endpoint. The cockpit is a real
``ThreadingHTTPServer`` from ``cddw.review_cockpit.api``; every request below
crosses a socket and carries a real signed cookie.

Exactly one review action is recorded (the partner's approve) to
``eval/reports/p5-sso-actions.jsonl``; no fact row is written anywhere.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit
from uuid import UUID, uuid4

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature

from cddw.governance.rbac import ActorRegistry, Role
from cddw.review_cockpit import (
    ActionLog,
    MaterialityPolicy,
    TimingLog,
    build_cards,
    new_claim,
)
from cddw.review_cockpit.api import EvidenceSources, build_server
from cddw.review_cockpit.oidc import (
    COOKIE_NAME,
    IdentityProvider,
    Jwks,
    JwtVerifier,
    OidcConfigError,
    OidcSettings,
    RoleMap,
    RoleMappingError,
    Session,
    TokenError,
    sign_session,
)
from cddw.source_ledger import (
    Basis,
    DocumentManifest,
    ExtractionMethod,
    Fact,
    LicenceClass,
    TextLayerStats,
    Unit,
)

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "eval" / "reports" / "p5-sso.md"
ACTIONS = ROOT / "eval" / "reports" / "p5-sso-actions.jsonl"
CLIENT_ID = "cddw-cockpit"
CLIENT_SECRET = "loopback-client-secret"
AUDIENCE = CLIENT_ID
TIMEOUT = 10

NOW = datetime.now(UTC)
RSA_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
EC_KEY = ec.generate_private_key(ec.SECP256R1())
RSA_KID = "rsa-1"
EC_KID = "ec-1"

USERS: dict[str, tuple[str, str, list[str]]] = {
    "consultants": ("u-cat", "cat", ["idp-consultants"]),
    "partners": ("u-pat", "pat", ["idp-partners"]),
    "admins": ("u-ada", "ada", ["idp-admins"]),
    "ems": ("u-eve", "eve", ["idp-ems"]),
}


def b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def int_b64(number: int) -> str:
    return b64(number.to_bytes((number.bit_length() + 7) // 8, "big"))


def public_jwk(key: rsa.RSAPrivateKey | ec.EllipticCurvePrivateKey, kid: str) -> dict[str, str]:
    if isinstance(key, rsa.RSAPrivateKey):
        numbers = key.public_key().public_numbers()
        return {
            "kty": "RSA",
            "kid": kid,
            "use": "sig",
            "alg": "RS256",
            "n": int_b64(numbers.n),
            "e": int_b64(numbers.e),
        }
    numbers = key.public_key().public_numbers()
    return {
        "kty": "EC",
        "kid": kid,
        "use": "sig",
        "alg": "ES256",
        "crv": "P-256",
        "x": int_b64(numbers.x),
        "y": int_b64(numbers.y),
    }


def jwks_document() -> bytes:
    document = {"keys": [public_jwk(RSA_KEY, RSA_KID), public_jwk(EC_KEY, EC_KID)]}
    return json.dumps(document).encode()


def encode_segment(document: Mapping[str, object]) -> str:
    return b64(json.dumps(document, separators=(",", ":")).encode())


def sign_token(
    claims_map: Mapping[str, object],
    *,
    key: rsa.RSAPrivateKey | ec.EllipticCurvePrivateKey = RSA_KEY,
    kid: str = RSA_KID,
    alg: str = "RS256",
    header: Mapping[str, object] | None = None,
) -> str:
    head = {"alg": alg, "kid": kid, "typ": "JWT"} if header is None else header
    signing_input = f"{encode_segment(head)}.{encode_segment(claims_map)}".encode("ascii")
    if alg == "RS256" and isinstance(key, rsa.RSAPrivateKey):
        signature = key.sign(signing_input, padding.PKCS1v15(), hashes.SHA256())
    elif alg == "ES256" and isinstance(key, ec.EllipticCurvePrivateKey):
        der = key.sign(signing_input, ec.ECDSA(hashes.SHA256()))
        r, s = decode_dss_signature(der)
        signature = r.to_bytes(32, "big") + s.to_bytes(32, "big")
    else:
        signature = b""
    return f"{signing_input.decode('ascii')}.{b64(signature)}"


def base_claims(issuer: str, **overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "iss": issuer,
        "aud": AUDIENCE,
        "azp": AUDIENCE,
        "sub": "u-cat",
        "iat": int(NOW.timestamp()),
        "exp": int((NOW + timedelta(minutes=5)).timestamp()),
        "nonce": "nonce",
        "groups": ["idp-consultants"],
        "preferred_username": "cat",
    }
    base.update(overrides)
    return {key: value for key, value in base.items() if value is not None}


# --- the fake identity provider --------------------------------------------


@dataclass
class IdpState:
    issuer: str
    client_id: str
    client_secret: str
    redirect_uris: set[str] = field(default_factory=set)
    codes: dict[str, dict[str, str]] = field(default_factory=dict)
    lock: threading.Lock = field(default_factory=threading.Lock)

    def mint(self, sub: str, name: str, groups: list[str], nonce: str) -> str:
        claims_map = base_claims(
            self.issuer,
            sub=sub,
            preferred_username=name,
            groups=groups,
            nonce=nonce,
            iat=int(NOW.timestamp()),
            exp=int((NOW + timedelta(minutes=5)).timestamp()),
        )
        return sign_token(claims_map)


class IdpHandler(BaseHTTPRequestHandler):
    state: IdpState

    def _send(self, status: int, body: object, *, location: str | None = None) -> None:
        raw = json.dumps(body, separators=(",", ":")).encode() if body is not None else b""
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        if location is not None:
            self.send_header("Location", location)
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:
        parts = urlsplit(self.path)
        if parts.path == "/.well-known/openid-configuration":
            self._send(
                200,
                {
                    "issuer": self.state.issuer,
                    "authorization_endpoint": self.state.issuer + "/authorize",
                    "token_endpoint": self.state.issuer + "/token",
                    "jwks_uri": self.state.issuer + "/jwks",
                    "response_types_supported": ["code"],
                    "subject_types_supported": ["public"],
                    "id_token_signing_alg_values_supported": ["RS256", "ES256"],
                    "code_challenge_methods_supported": ["S256"],
                },
            )
            return
        if parts.path == "/jwks":
            self._send(200, json.loads(jwks_document()))
            return
        if parts.path == "/authorize":
            self._authorize(parse_qs(parts.query))
            return
        self._send(404, {"error": "no route"})

    def _authorize(self, query: Mapping[str, list[str]]) -> None:
        def one(name: str) -> str:
            return (query.get(name) or [""])[0]

        if (
            one("client_id") != self.state.client_id
            or one("redirect_uri") not in self.state.redirect_uris
            or one("response_type") != "code"
            or one("code_challenge_method") != "S256"
            or not one("state")
            or not one("nonce")
            or not one("code_challenge")
        ):
            self._send(400, {"error": "invalid_request"})
            return
        user = one("login_hint") or "consultants"
        if user not in USERS:
            self._send(400, {"error": "unknown login_hint"})
            return
        code = "code-" + base64.urlsafe_b64encode(uuid4().bytes).decode().rstrip("=")
        with self.state.lock:
            self.state.codes[code] = {
                "nonce": one("nonce"),
                "challenge": one("code_challenge"),
                "redirect_uri": one("redirect_uri"),
                "user": user,
            }
        self._send(
            302,
            None,
            location=f"{one('redirect_uri')}?code={code}&state={one('state')}",
        )

    def do_POST(self) -> None:
        if urlsplit(self.path).path != "/token":
            self._send(404, {"error": "no route"})
            return
        length = int(self.headers.get("Content-Length", "0") or 0)
        form = parse_qs(self.rfile.read(length).decode("ascii"))

        def one(name: str) -> str:
            return (form.get(name) or [""])[0]

        if (
            one("grant_type") != "authorization_code"
            or one("client_id") != self.state.client_id
            or one("client_secret") != self.state.client_secret
            or one("redirect_uri") not in self.state.redirect_uris
        ):
            self._send(400, {"error": "invalid_client"})
            return
        with self.state.lock:
            record = self.state.codes.pop(one("code"), None)
        if record is None:
            self._send(400, {"error": "invalid_grant"})
            return
        digest = hashlib.sha256(one("code_verifier").encode("ascii")).digest()
        if b64(digest) != record["challenge"]:
            self._send(400, {"error": "invalid_grant", "error_description": "PKCE"})
            return
        sub, name, groups = USERS[record["user"]]
        token = self.state.mint(sub, name, groups, record["nonce"])
        self._send(
            200,
            {"id_token": token, "token_type": "Bearer", "expires_in": 300, "access_token": "x"},
        )

    def log_message(self, format: str, *args: object) -> None:
        return


def start_idp(port: int) -> tuple[ThreadingHTTPServer, IdpState]:
    issuer = f"http://127.0.0.1:{port}"
    state = IdpState(issuer, CLIENT_ID, CLIENT_SECRET)
    handler = type("BoundIdpHandler", (IdpHandler,), {"state": state})
    server = ThreadingHTTPServer(("127.0.0.1", port), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, state


# --- HTTP helpers ----------------------------------------------------------


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def http(
    port: int,
    method: str,
    target: str,
    *,
    headers: Mapping[str, str] | None = None,
    body: bytes | None = None,
) -> tuple[int, dict[str, str], bytes]:
    connection = HTTPConnection("127.0.0.1", port, timeout=TIMEOUT)
    try:
        connection.request(method, target, body=body, headers=dict(headers or {}))
        response = connection.getresponse()
        data = response.read()
        found = {name.lower(): value for name, value in response.getheaders()}
        return response.status, found, data
    finally:
        connection.close()


def path_of(url: str) -> str:
    parts = urlsplit(url)
    return parts.path + (f"?{parts.query}" if parts.query else "")


def begin_login(port: int) -> tuple[int, str]:
    status, headers, _ = http(port, "GET", "/auth/login")
    return status, headers.get("location", "")


def authorize(idp_port: int, location: str, user: str) -> tuple[int, str]:
    target = path_of(location) + "&login_hint=" + user
    status, headers, _ = http(idp_port, "GET", target)
    return status, headers.get("location", "")


def finish_login(port: int, callback: str) -> tuple[int, dict[str, str], dict[str, Any]]:
    status, headers, data = http(port, "GET", path_of(callback))
    payload: dict[str, Any] = {}
    if data:
        try:
            decoded = json.loads(data)
        except json.JSONDecodeError:
            decoded = {}
        if isinstance(decoded, dict):
            payload = decoded
    return status, headers, payload


def cookie_header(cookie: str) -> dict[str, str]:
    return {"Cookie": f"{COOKIE_NAME}={cookie}"}


def cookie_value(set_cookie: str) -> str:
    return set_cookie.split(";", 1)[0].split("=", 1)[1]


# --- the cockpit's synthetic deck ------------------------------------------


CLIENT = UUID(int=2)
ENGAGEMENT = UUID(int=3)
DOC = UUID(int=301)
POLICY = MaterialityPolicy(threshold=Decimal("2000"), currency="USD")


def build_deck() -> tuple[tuple[Any, ...], EvidenceSources, Fact, UUID]:
    fact = Fact.model_validate(
        {
            "fact_id": uuid4(),
            "client_id": CLIENT,
            "engagement_id": ENGAGEMENT,
            "entity_id": UUID(int=4),
            "metric_id": "revenue",
            "registry_version": 1,
            "period_start": date(2024, 1, 1),
            "period_end": date(2024, 12, 31),
            "value": Decimal("1500"),
            "unit": Unit.CURRENCY,
            "scale": 1,
            "currency": "USD",
            "basis": Basis.REPORTED,
            "source_doc_id": DOC,
            "source_locator": "ixbrl:check:Revenue|2024|USD",
            "extraction_method": ExtractionMethod.XBRL,
            "extractor_version": "p5-sso-check",
            "created_at": NOW,
            "created_by": "p5-sso-check",
        }
    )
    manifest = DocumentManifest(
        doc_id=DOC,
        sha256="a" * 64,
        filename="report.pdf",
        media_type="application/pdf",
        byte_size=100,
        text_layer=TextLayerStats(
            page_count=1, pages_with_text=1, total_chars=100, threshold_chars=10
        ),
        retrieved_at=datetime(2025, 6, 1, tzinfo=UTC),
        licence_class=LicenceClass.PUBLIC,
        created_at=NOW,
        created_by="p5-sso-check",
    )
    claim = new_claim(
        client_id=CLIENT,
        engagement_id=ENGAGEMENT,
        section_id="market_overview",
        assertion="The company operates in enterprise vertical software.",
        fact_ids=[fact.fact_id],
        created_at=NOW,
        created_by="p5-sso-check",
    )
    cards = build_cards([claim], [], {fact.fact_id: fact}, {DOC: manifest}, POLICY)
    sources = EvidenceSources(
        facts={fact.fact_id: fact},
        documents={},
        manifests={DOC: manifest},
    )
    return cards, sources, fact, cards[0].claim_id


# --- the report rows -------------------------------------------------------


@dataclass
class Row:
    number: int
    name: str
    layer: str
    expected: str
    observed: str
    passed: bool


@dataclass
class LiveRow:
    step: int
    actor: str
    request: str
    status: int
    note: str


@dataclass
class LauncherReport:
    port: int
    command: list[str]
    health: int | None
    anonymous_queue: int | None
    consultant_queue: int | None
    consultant_approve: int | None
    journal_rows: int
    terminated: bool
    port_free: bool
    secrets_absent: bool
    error: str | None = None

    @property
    def passed(self) -> bool:
        return (
            self.error is None
            and self.health is not None
            and self.anonymous_queue == 401
            and self.consultant_queue == 200
            and self.consultant_approve == 403
            and self.journal_rows == 0
            and self.terminated
            and self.port_free
            and self.secrets_absent
        )


def _wait_for_launcher(proc: subprocess.Popen[str], port: int) -> int | None:
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            return None
        try:
            status, _, _ = http(port, "GET", "/health")
        except OSError:
            time.sleep(0.25)
            continue
        return status
    return None


def _port_refused(port: int) -> bool:
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                time.sleep(0.2)
        except OSError:
            return True
    return False


def run_launcher(
    idp_state: IdpState, idp_port: int, workspace: Path, session_secret: str
) -> LauncherReport:
    port = free_port()
    redirect = f"http://127.0.0.1:{port}/auth/callback"
    idp_state.redirect_uris.add(redirect)
    actions_path = workspace / "launcher.jsonl"
    command = [
        sys.executable,
        str(ROOT / "scripts" / "intuit_cockpit.py"),
        "--serve",
        "--sso",
        "--port",
        str(port),
        "--cutoff",
        "2026-11-21",
        "--materiality",
        "1",
        "--currency",
        "USD",
        "--ledger",
        "memory",
        "--actions",
        str(actions_path),
        "--out",
        str(workspace / "launcher-cards.json"),
    ]
    env = dict(
        os.environ,
        CDDW_OIDC_ISSUER=idp_state.issuer,
        CDDW_OIDC_CLIENT_ID=CLIENT_ID,
        CDDW_OIDC_CLIENT_SECRET=CLIENT_SECRET,
        CDDW_OIDC_AUDIENCE=AUDIENCE,
        CDDW_OIDC_JWKS=str(workspace / "jwks.json"),
        CDDW_OIDC_ROLE_MAP=str(workspace / "roles.json"),
        CDDW_SESSION_SECRET=session_secret,
        CDDW_OIDC_REDIRECT_URI=redirect,
        CDDW_OIDC_ALLOW_INSECURE="1",
    )
    proc = subprocess.Popen(
        command,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        cwd=str(ROOT),
    )
    health: int | None = None
    anonymous: int | None = None
    consultant: int | None = None
    approve: int | None = None
    error: str | None = None
    try:
        health = _wait_for_launcher(proc, port)
        if health is None:
            error = "the launcher did not answer /health within 120 s"
        else:
            _, location = begin_login(port)
            _, callback = authorize(idp_port, location, "consultants")
            signed, headers, _ = finish_login(port, callback)
            cookie = cookie_value(headers.get("set-cookie", ""))
            if signed != 303 or not cookie:
                error = f"the launcher sign-in returned {signed}, not 303 with a cookie"
            else:
                anonymous, _, _ = http(port, "GET", "/queue")
                status, _, data = http(port, "GET", "/queue", headers=cookie_header(cookie))
                consultant = status
                claim_id = ""
                if status == 200:
                    payload = json.loads(data)
                    cards = payload.get("cards")
                    if isinstance(cards, list) and cards and isinstance(cards[0], dict):
                        claim_id = str(cards[0].get("claim_id", ""))
                if not claim_id:
                    error = "the launcher returned no card to approve against"
                else:
                    approve, _, _ = http(
                        port,
                        "POST",
                        f"/cards/{claim_id}/actions",
                        headers={
                            **cookie_header(cookie),
                            "Content-Type": "application/json",
                        },
                        body=json.dumps({"action": "approve"}).encode(),
                    )
    finally:
        if proc.poll() is None:
            proc.terminate()
        try:
            output, _ = proc.communicate(timeout=15)
        except subprocess.TimeoutExpired:
            proc.kill()
            output, _ = proc.communicate(timeout=10)
        terminated = proc.returncode is not None
        port_free = _port_refused(port)
        text = output or ""
        secrets_absent = CLIENT_SECRET not in text and session_secret not in text
        if health is None:
            last = next((line for line in reversed(text.splitlines()) if line.strip()), "")
            error = "the launcher did not answer /health"
            if last:
                error += f": {last.strip()}"
    journal_rows = 0
    if actions_path.exists():
        journal_rows = sum(
            1 for line in actions_path.read_text(encoding="utf-8").splitlines() if line.strip()
        )
    return LauncherReport(
        port,
        command,
        health,
        anonymous,
        consultant,
        approve,
        journal_rows,
        terminated,
        port_free,
        secrets_absent,
        error,
    )


def main(argv: list[str] | None = None) -> int:
    del argv
    run_at = datetime.now(UTC)
    checks: list[Row] = []
    live: list[LiveRow] = []
    ids: dict[str, str] = {}
    workspace = Path(tempfile.mkdtemp(prefix="cddw-sso-"))
    idp_server: ThreadingHTTPServer | None = None
    cockpit: ThreadingHTTPServer | None = None
    legacy: ThreadingHTTPServer | None = None
    try:
        idp_port = free_port()
        idp_server, idp_state = start_idp(idp_port)

        cockpit_port = free_port()
        redirect_uri = f"http://127.0.0.1:{cockpit_port}/auth/callback"
        idp_state.redirect_uris.add(redirect_uri)

        roles = workspace / "roles.json"
        roles.write_text(
            json.dumps(
                {
                    "idp-partners": "partner",
                    "idp-ems": "em",
                    "idp-consultants": "consultant",
                    "idp-admins": "admin",
                }
            ),
            encoding="utf-8",
        )
        jwks_path = workspace / "jwks.json"
        jwks_path.write_bytes(jwks_document())
        session_secret = base64.urlsafe_b64encode(uuid4().bytes + uuid4().bytes).decode()
        settings = OidcSettings(
            issuer=idp_state.issuer,
            client_id=CLIENT_ID,
            client_secret=CLIENT_SECRET,
            audience=AUDIENCE,
            jwks_source=str(jwks_path),
            role_map_path=roles,
            session_secret=session_secret,
            redirect_uri=redirect_uri,
            allow_insecure=True,
        )
        provider = IdentityProvider(settings, clock=lambda: NOW)
        cards, sources, fact, claim_id = build_deck()

        ACTIONS.parent.mkdir(parents=True, exist_ok=True)
        ACTIONS.unlink(missing_ok=True)
        journal = ActionLog(ACTIONS)
        cockpit = build_server(
            cards,
            sources=sources,
            log=journal,
            port=cockpit_port,
            timings=TimingLog(),
            rbac=ActorRegistry.empty(),
            identity=provider,
        )
        threading.Thread(target=cockpit.serve_forever, daemon=True).start()

        # --- live sign-ins and requests ---------------------------------
        cookies: dict[str, str] = {}
        sign_in_statuses: list[int] = []
        for name, label in (
            ("consultants", "consultant"),
            ("partners", "partner"),
            ("admins", "admin"),
        ):
            status, location = begin_login(cockpit_port)
            live.append(
                LiveRow(len(live) + 1, label, "GET /auth/login", status, "302 to the issuer")
            )
            code_status, callback = authorize(idp_port, location, name)
            live.append(
                LiveRow(len(live) + 1, label, "GET /authorize", code_status, "302 to the callback")
            )
            signed, headers, payload = finish_login(cockpit_port, callback)
            sign_in_statuses.append(signed)
            cookie = cookie_value(headers.get("set-cookie", ""))
            cookies[label] = cookie
            ids[label] = str(payload.get("subject", ""))
            live.append(
                LiveRow(
                    len(live) + 1,
                    label,
                    "GET /auth/callback",
                    signed,
                    f"303, HttpOnly cookie, role {payload.get('role')}",
                )
            )

        def request_as(
            label: str, method: str, target: str, *, body: object | None = None
        ) -> tuple[int, dict[str, Any]]:
            headers = cookie_header(cookies[label])
            raw = None
            if body is not None:
                raw = json.dumps(body).encode()
                headers["Content-Type"] = "application/json"
            status, _, data = http(cockpit_port, method, target, headers=headers, body=raw)
            parsed: dict[str, Any] = {}
            if data:
                try:
                    value = json.loads(data)
                except json.JSONDecodeError:
                    value = {}
                if isinstance(value, dict):
                    parsed = value
            live.append(LiveRow(len(live) + 1, label, f"{method} {target}", status, ""))
            return status, parsed

        cards_status, _ = request_as("consultant", "GET", "/cards")
        approve_body = {"action": "approve"}
        consultant_status, consultant_error = request_as(
            "consultant", "POST", f"/cards/{claim_id}/actions", body=approve_body
        )
        partner_status, _ = request_as(
            "partner", "POST", f"/cards/{claim_id}/actions", body=approve_body
        )
        admin_cards_status, _ = request_as("admin", "GET", f"/cards/{claim_id}")
        admin_evidence_status, _ = request_as("admin", "GET", f"/evidence/{fact.fact_id}")
        live[-1].note = "no read permission for admin"
        live[-2].note = "no read permission for admin"
        audit_status, _ = request_as("admin", "GET", "/audit")
        export_status, _ = request_as("partner", "GET", "/actions.csv")

        # --- 12-13: the role map ----------------------------------------
        role_map = RoleMap({"idp-partners": "partner", "idp-admins": "admin"})
        try:
            role_map.role_for(["idp-consultants"])
        except RoleMappingError as exc:
            checks.append(
                Row(12, "group not in the role map", "role map", "403", f"403: {exc}", True)
            )
        else:
            checks.append(Row(12, "group not in the role map", "role map", "403", "granted", False))
        try:
            RoleMap({"a": "partner", "b": "admin"}).role_for(["a", "b"])
        except RoleMappingError as exc:
            checks.append(Row(13, "two groups, two roles", "role map", "403", f"403: {exc}", True))
        else:
            checks.append(Row(13, "two groups, two roles", "role map", "403", "granted", False))

        # --- 1-11: the token verifier ----------------------------------
        verify = provider.verifier

        def refusal(
            number: int, name: str, token: str, expected: str, verifier: JwtVerifier = verify
        ) -> None:
            try:
                verifier.verify(token)
            except TokenError as exc:
                checks.append(Row(number, name, "token", expected, f"401 TokenError: {exc}", True))
            else:
                checks.append(Row(number, name, "token", expected, "accepted", False))

        valid = sign_token(base_claims(idp_state.issuer))
        head, _, signature = valid.split(".")
        forged = encode_segment(base_claims(idp_state.issuer, sub="u-admin"))
        refusal(1, "tampered payload", f"{head}.{forged}.{signature}", "401 signature")

        none_head = encode_segment({"alg": "none", "kid": RSA_KID})
        none_payload = encode_segment(base_claims(idp_state.issuer))
        refusal(2, "alg none", f"{none_head}.{none_payload}.eA", "401")

        numbers = RSA_KEY.public_key().public_numbers()
        secret = int_b64(numbers.n).encode() + b"." + int_b64(numbers.e).encode()
        hs_head = encode_segment({"alg": "HS256", "kid": RSA_KID})
        hs_input = f"{hs_head}.{none_payload}".encode()
        hs_sig = hmac.new(secret, hs_input, hashlib.sha256).digest()
        refusal(3, "HS256 key confusion", f"{hs_head}.{none_payload}.{b64(hs_sig)}", "401")

        refusal(
            4,
            "exp beyond leeway",
            sign_token(
                base_claims(idp_state.issuer, exp=int((NOW - timedelta(seconds=120)).timestamp()))
            ),
            "401",
        )
        inside = sign_token(
            base_claims(idp_state.issuer, exp=int((NOW - timedelta(seconds=30)).timestamp()))
        )
        inside_ok = verify.verify(inside).subject == "u-cat"

        refusal(
            5,
            "nbf beyond leeway",
            sign_token(
                base_claims(idp_state.issuer, nbf=int((NOW + timedelta(seconds=120)).timestamp()))
            ),
            "401",
        )
        refusal(
            6,
            "iat in the future",
            sign_token(
                base_claims(idp_state.issuer, iat=int((NOW + timedelta(seconds=120)).timestamp()))
            ),
            "401",
        )
        refusal(
            7,
            "wrong issuer",
            sign_token(base_claims("https://evil.example")),
            "401",
        )
        refusal(
            8,
            "wrong audience",
            sign_token(base_claims(idp_state.issuer, aud="another-client", azp=None)),
            "401",
        )

        calls: list[int] = []

        def fetch() -> bytes:
            calls.append(len(calls))
            return jwks_document()

        counting = JwtVerifier(
            issuer=idp_state.issuer,
            audience=AUDIENCE,
            jwks=Jwks(
                idp_state.issuer + "/jwks",
                allow_insecure=True,
                fetch=fetch,
                clock=lambda: NOW,
            ),
            clock=lambda: NOW,
        )
        try:
            counting.verify(
                sign_token(base_claims(idp_state.issuer), key=RSA_KEY, kid="rsa-cached")
            )
        except TokenError as exc:
            checks.append(
                Row(
                    9,
                    "unknown kid",
                    "token",
                    "401 after exactly one refetch",
                    f"401 after {len(calls)} fetches: {exc}",
                    len(calls) == 2,
                )
            )
        else:
            checks.append(Row(9, "unknown kid", "token", "401", "accepted", False))

        refusal(
            10,
            "token larger than 8 KiB",
            sign_token(base_claims(idp_state.issuer, padding="x" * 9000)),
            "401 before crypto",
        )
        refusal(
            11,
            "token without sub",
            sign_token(base_claims(idp_state.issuer, sub=None)),
            "401",
        )

        # --- 14-19: the HTTP boundary ----------------------------------
        status, _, _ = http(
            cockpit_port,
            "GET",
            "/auth/callback?code=x&state=not-the-state",
            headers={},
        )
        checks.append(Row(14, "state mismatch", "callback", "400", f"{status}", status == 400))
        _, replay_location = begin_login(cockpit_port)
        _, replay_callback = authorize(idp_port, replay_location, "consultants")
        first_status, _, _ = finish_login(cockpit_port, replay_callback)
        replay_status, _, _ = finish_login(cockpit_port, replay_callback)
        checks.append(
            Row(
                14,
                "replayed state (second use)",
                "callback",
                "400",
                f"{replay_status} after a {first_status} first call",
                replay_status == 400 and first_status == 303,
            )
        )

        _, nonce_location = begin_login(cockpit_port)
        parts = urlsplit(nonce_location)
        query = parse_qs(parts.query)
        query["nonce"] = ["tampered"]
        tampered_location = parts._replace(query=urlencode(query, doseq=True)).geturl()
        _, nonce_callback = authorize(idp_port, tampered_location, "consultants")
        nonce_status, nonce_headers, nonce_body = finish_login(cockpit_port, nonce_callback)
        checks.append(
            Row(
                15,
                "nonce mismatch",
                "callback",
                "401",
                f"{nonce_status}: {nonce_body.get('error')}",
                nonce_status == 401 and "set-cookie" not in nonce_headers,
            )
        )

        good = cookies["consultant"]
        tampered_cookie = good[:-2] + ("AA" if good[-2:] != "AA" else "BB")
        tampered_status, _, tampered_body = http(
            cockpit_port, "GET", "/queue", headers=cookie_header(tampered_cookie)
        )
        expired = sign_session(
            Session("u-cat", "cat", Role.CONSULTANT, NOW - timedelta(seconds=1)), session_secret
        )
        expired_status, _, expired_body = http(
            cockpit_port, "GET", "/queue", headers=cookie_header(expired)
        )
        checks.append(
            Row(
                16,
                "tampered cookie",
                "session",
                "401",
                f"{tampered_status}: {json.loads(tampered_body)['error']}",
                tampered_status == 401,
            )
        )
        checks.append(
            Row(
                16,
                "expired cookie",
                "session",
                "401",
                f"{expired_status}: {json.loads(expired_body)['error']}",
                expired_status == 401,
            )
        )

        header_status, _, header_body = http(
            cockpit_port, "GET", "/queue", headers={"X-Actor": "cat"}
        )
        query_status, _, query_body = http(cockpit_port, "GET", "/queue?actor=cat")
        expected_claim = "identity is asserted by the session"
        checks.append(
            Row(
                17,
                "X-Actor refused",
                "http",
                "400",
                f"{header_status}: {json.loads(header_body)['error']}",
                header_status == 400 and expected_claim in json.loads(header_body)["error"],
            )
        )
        checks.append(
            Row(
                17,
                "?actor= refused",
                "http",
                "400",
                f"{query_status}: {json.loads(query_body)['error']}",
                query_status == 400 and expected_claim in json.loads(query_body)["error"],
            )
        )

        checks.append(
            Row(
                18,
                "consultant approve",
                "http",
                "403 decide_card",
                f"{consultant_status}: {consultant_error.get('permission')} "
                f"({consultant_error.get('reason')})",
                consultant_status == 403 and consultant_error.get("permission") == "decide_card",
            )
        )
        checks.append(
            Row(
                19,
                "admin reads /cards and /evidence",
                "http",
                "403 both",
                f"/cards {admin_cards_status}; /evidence {admin_evidence_status}",
                admin_cards_status == 403 and admin_evidence_status == 403,
            )
        )

        # --- 20: the legacy path on a second, identity-free server ------
        legacy_port = free_port()
        legacy = build_server(
            cards,
            sources=sources,
            log=ActionLog(),
            port=legacy_port,
            rbac=ActorRegistry({"legacy-cat": Role.CONSULTANT}),
        )
        threading.Thread(target=legacy.serve_forever, daemon=True).start()
        legacy_status, _, _ = http(legacy_port, "GET", "/queue", headers={"X-Actor": "legacy-cat"})
        checks.append(
            Row(
                20,
                "identity disabled, X-Actor still works",
                "legacy",
                "200",
                f"{legacy_status}",
                legacy_status == 200,
            )
        )

        # --- 21: the journal row and the spoofer ------------------------
        actions = journal.actions()
        checks.append(
            Row(
                21,
                "partner approve records the verified sub",
                "journal",
                f"actor {ids['partner']}",
                f"{len(actions)} row(s), actor {actions[0].actor if actions else '-'}",
                len(actions) == 1 and actions[0].actor == ids["partner"],
            )
        )
        spoof_status, _, spoof_body = http(
            cockpit_port,
            "POST",
            f"/cards/{claim_id}/actions",
            headers={**cookie_header(cookies["partner"]), "X-Actor": "u-ada"},
            body=json.dumps(approve_body).encode(),
        )
        checks.append(
            Row(
                21,
                "X-Actor beside a session is refused",
                "http",
                "400",
                f"{spoof_status}: {json.loads(spoof_body)['error']}",
                spoof_status == 400 and len(journal.actions()) == 1,
            )
        )

        # --- 22: startup refusals --------------------------------------
        base_env = {
            "CDDW_OIDC_ISSUER": idp_state.issuer,
            "CDDW_OIDC_CLIENT_ID": CLIENT_ID,
            "CDDW_OIDC_CLIENT_SECRET": CLIENT_SECRET,
            "CDDW_OIDC_AUDIENCE": AUDIENCE,
            "CDDW_OIDC_JWKS": str(jwks_path),
            "CDDW_OIDC_ROLE_MAP": str(roles),
            "CDDW_SESSION_SECRET": session_secret,
            "CDDW_OIDC_ALLOW_INSECURE": "1",
        }
        for key in list(base_env):
            if key == "CDDW_OIDC_ALLOW_INSECURE":
                continue
            env = dict(base_env)
            del env[key]
            try:
                OidcSettings.from_env(env)
            except OidcConfigError as exc:
                checks.append(Row(22, f"missing {key}", "startup", "refused", str(exc), True))
            else:
                checks.append(Row(22, f"missing {key}", "startup", "refused", "accepted", False))
        plain = dict(base_env, CDDW_OIDC_ISSUER="http://127.0.0.1:9")
        plain.pop("CDDW_OIDC_ALLOW_INSECURE")
        try:
            OidcSettings.from_env(plain)
        except OidcConfigError as exc:
            checks.append(Row(22, "plain http issuer", "startup", "refused", str(exc), True))
        else:
            checks.append(Row(22, "plain http issuer", "startup", "refused", "accepted", False))

        # --- ES256 is accepted by the same verifier --------------------
        es256 = sign_token(base_claims(idp_state.issuer), key=EC_KEY, kid=EC_KID, alg="ES256")
        es_ok = verify.verify(es256).subject == "u-cat"

        # --- the real launcher, as a child process ---------------------
        launcher = run_launcher(idp_state, idp_port, workspace, session_secret)

        # --- results ----------------------------------------------------
        positive = [
            ("RS256 sign-in (three roles)", sign_in_statuses == [303, 303, 303]),
            ("ES256 token accepted", es_ok),
            ("exp inside leeway accepted", inside_ok),
            ("consultant reads /cards", cards_status == 200),
            ("partner approve", partner_status == 201),
            ("admin reads /audit", audit_status == 200),
            ("partner exports /actions.csv", export_status == 200),
            ("launcher serves signed OIDC sessions", launcher.passed),
        ]
        ok = (
            all(row.passed for row in checks)
            and all(item[1] for item in positive)
            and launcher.passed
        )
        write_report(
            run_at,
            idp_state.issuer,
            live,
            checks,
            positive,
            journal.actions(),
            cockpit_port,
            redirect_uri,
            launcher,
        )
        print(
            f"{len(checks)} negative check(s), {len(positive)} positive, "
            f"journal {len(journal.actions())} row(s), "
            f"launcher {'passed' if launcher.passed else 'FAILED'}, "
            f"result {'passed' if ok else 'FAILED'}"
        )
        return 0 if ok else 1
    finally:
        for server in (cockpit, legacy, idp_server):
            if server is not None:
                server.shutdown()
                server.server_close()
        shutil.rmtree(workspace, ignore_errors=True)


def _launcher_section(launcher: LauncherReport) -> list[str]:
    display: list[str] = []
    for index, part in enumerate(launcher.command):
        if index == 0:
            display.append("python")
        elif part.endswith("intuit_cockpit.py"):
            display.append("scripts/intuit_cockpit.py")
        elif part.endswith(("launcher.jsonl", "launcher-cards.json")):
            display.append("<tmp>/" + Path(part).name)
        else:
            display.append(part)

    def mark(ok: bool) -> str:
        return "passed" if ok else "FAILED"

    lines = [
        "",
        "## Launcher",
        "",
        "The real `scripts/intuit_cockpit.py --serve --sso` ran as a child process on "
        f"`127.0.0.1:{launcher.port}`. The fake IdP above served its discovery, JWKS, "
        "authorization and token endpoints; the child used no database "
        "(`--ledger memory`) and its journal is a temp file.",
        "",
        "Command (paths shortened, no secret on the command line):",
        "",
        "`" + " ".join(display) + "`",
        "",
        "Environment: the seven required `CDDW_OIDC_*`/`CDDW_SESSION_SECRET` keys, "
        "`CDDW_OIDC_REDIRECT_URI`, and `CDDW_OIDC_ALLOW_INSECURE=1`; no value is printed. "
        "`/health` answered 401 because identity is enabled: any HTTP answer means the "
        "child is up, and every data route needs a session.",
        "",
        "| Check | Observed | Result |",
        "|---|---|---|",
        f"| /health answers | {launcher.health} | {mark(launcher.health is not None)} |",
        f"| /queue without a cookie | {launcher.anonymous_queue} | "
        f"{mark(launcher.anonymous_queue == 401)} |",
        f"| consultant /queue | {launcher.consultant_queue} | "
        f"{mark(launcher.consultant_queue == 200)} |",
        f"| consultant approve | {launcher.consultant_approve} | "
        f"{mark(launcher.consultant_approve == 403)} |",
        f"| child stopped | {'yes' if launcher.terminated else 'no'} | "
        f"{mark(launcher.terminated)} |",
        f"| port {launcher.port} closed | {'yes' if launcher.port_free else 'no'} | "
        f"{mark(launcher.port_free)} |",
        f"| launcher journal rows (temp file) | {launcher.journal_rows} | "
        f"{mark(launcher.journal_rows == 0)} |",
        f"| no secret in child output | {'yes' if launcher.secrets_absent else 'no'} | "
        f"{mark(launcher.secrets_absent)} |",
        "",
    ]
    if launcher.error is not None:
        lines += [f"The launcher failed: {launcher.error}.", ""]
    return lines


def write_report(
    run_at: datetime,
    issuer: str,
    live: list[LiveRow],
    checks: list[Row],
    positive: list[tuple[str, bool]],
    actions: tuple[Any, ...],
    cockpit_port: int,
    redirect_uri: str,
    launcher: LauncherReport,
) -> None:
    passed = sum(1 for row in checks if row.passed)
    lines = [
        "# P5-06 — SSO (OIDC) on the review cockpit",
        "",
        f"**Run {run_at.isoformat()}.** Cockpit `http://127.0.0.1:{cockpit_port}`, "
        f"issuer `{issuer}`, redirect `{redirect_uri}`. "
        f"Negative checks: {passed}/{len(checks)} cells across 22 numbered "
        "negatives passed.",
        "",
        "Algorithms exercised: **RS256** for the live sign-ins (RSA-2048 key in the "
        "loopback JWKS) and **ES256** for one token verified by the same `JwtVerifier`.",
        "",
        "## Positive checks",
        "",
        "| Check | Result |",
        "|---|---|",
    ]
    for name, ok in positive:
        lines.append(f"| {name} | {'passed' if ok else 'FAILED'} |")
    lines += [
        "",
        "## Live request table",
        "",
        "| # | Actor | Request | Status | Note |",
        "|---:|---|---|---:|---|",
    ]
    for row in live:
        lines.append(f"| {row.step} | {row.actor} | `{row.request}` | {row.status} | {row.note} |")
    lines += [
        "",
        "## Journal",
        "",
        f"`eval/reports/p5-sso-actions.jsonl` holds **{len(actions)} row(s)** — the "
        "partner approve performed by this check, and nothing else.",
        "",
    ]
    for action in actions:
        lines.append(
            f"- action `{action.action_id}`, claim `{action.claim_id}`, "
            f"actor `{action.actor}`, action `{action.action.value}`, at {action.at.isoformat()}."
        )
    lines += [
        "",
        "No fact row was written. The cockpit's own journal, not PostgreSQL, holds it.",
        "",
        "## Negative checks",
        "",
        "| # | Check | Layer | Expected | Observed | Result |",
        "|---:|---|---|---|---|---|",
    ]
    for row in sorted(checks, key=lambda item: item.number):
        outcome = "passed" if row.passed else "FAILED"
        lines.append(
            f"| {row.number} | {row.name} | {row.layer} | {row.expected} | "
            f"{row.observed} | {outcome} |"
        )
    lines += [
        "",
        "The offline suite `tests/review_cockpit/test_oidc.py` pins the same refusals "
        "with generated keys and an injected clock; this table is the live run.",
        "",
    ]
    lines += _launcher_section(launcher)
    lines += [
        "## Limits",
        "",
        "- **OIDC only, no SAML.** B-S4 names both; this build implements OIDC "
        "authorization-code with PKCE, so B-S4 stays *partial*, not covered.",
        "- **One IdP and one client.** Discovery, issuer and audience are fixed at "
        "startup; there is no multi-tenant issuer routing.",
        "- **No refresh tokens, no userinfo, no logout/revocation endpoint.** The "
        "id_token is the only identity source; a session lives until its Max-Age.",
        "- **The session key is the environment secret plus process memory.** The "
        "cookie is a stateless HMAC-SHA256 token, so a cockpit restart keeps it "
        "valid until expiry and there is no server-side revocation list.",
        "- **Loopback http and a self-signed fake IdP.** `CDDW_OIDC_ALLOW_INSECURE=1` "
        "was used; a real issuer must be https and the cookie then carries `Secure`.",
        "- **No real IdP was contacted.** Discovery, JWKS, authorize and token "
        "endpoints were exercised only against the fake issuer this script starts.",
        "- **The journal row is a JSONL cockpit journal,** not the PostgreSQL audit "
        "table; no database connection was opened by this check.",
        "",
    ]
    REPORT.write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    raise SystemExit(main())
