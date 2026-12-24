"""P5-06 — OIDC authorization-code login with PKCE and id_token verification.

An actor name is no longer a claim the caller may make: a session exists only
after a signed id_token has been verified against the issuer's JWKS, and the
role comes from the IdP's groups through an explicit group-to-role map. There
is no default role, no SAML, and no refresh token.

The module is deliberately split: ``JwtVerifier`` proves a token, ``Jwks``
owns key material and its cache, ``RoleMap`` turns groups into one of the four
roles, and ``IdentityProvider`` drives login, the code exchange and the signed
session cookie. ``api.py`` only asks the provider who the caller is.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from http.client import HTTPMessage
from pathlib import Path
from typing import Any, Final, Self
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import (
    HTTPRedirectHandler,
    OpenerDirector,
    build_opener,
)
from urllib.request import (
    Request as UrlRequest,
)

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

from ..governance.rbac import Role

Clock = Callable[[], datetime]
Discovery = Callable[[str], Mapping[str, Any]]
Exchange = Callable[[Mapping[str, str]], Mapping[str, Any]]
Fetcher = Callable[[], bytes]

MAX_TOKEN_BYTES: Final = 8 * 1024
MAX_DOCUMENT_BYTES: Final = 256 * 1024
SUPPORTED_ALGORITHMS: Final[frozenset[str]] = frozenset({"RS256", "ES256"})
DEFAULT_LEEWAY: Final = timedelta(seconds=60)
JWKS_TTL: Final = timedelta(minutes=5)
STATE_TTL: Final = timedelta(minutes=10)
DEFAULT_SESSION_TTL: Final = timedelta(hours=8)
COOKIE_NAME: Final = "cddw_session"
NETWORK_TIMEOUT: Final = 10.0
_ISSUER_SUFFIX: Final = "/.well-known/openid-configuration"
_PAD: Final = "="


class OidcError(RuntimeError):
    """A named refusal; ``status`` is the HTTP status the cockpit answers."""

    status: int = 500


class TokenError(OidcError):
    status = 401


class SessionError(OidcError):
    status = 401


class RoleMappingError(OidcError):
    status = 403


class LoginError(OidcError):
    status = 400


class DiscoveryError(OidcError):
    status = 502


class JwksError(OidcError):
    status = 502


class OidcConfigError(OidcError):
    """A startup refusal: the cockpit must not bind at all."""


# --- JSON and base64url ----------------------------------------------------


def _unique_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate key {key!r}")
        result[key] = value
    return result


def b64url_decode(segment: str) -> bytes:
    """Decode one unpadded base64url segment, refusing anything else."""
    if not segment or any(
        not ("A" <= char <= "Z" or "a" <= char <= "z" or "0" <= char <= "9" or char in "-_")
        for char in segment
    ):
        raise ValueError("not a base64url segment")
    padded = segment + _PAD * (-len(segment) % 4)
    return base64.b64decode(padded, altchars=b"-_", validate=True)


def b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _json_object(raw: bytes, label: str) -> dict[str, Any]:
    try:
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_pairs)
    except (UnicodeDecodeError, ValueError) as exc:
        raise TokenError(f"the {label} is not JSON: {exc}") from exc
    if not isinstance(value, dict):
        raise TokenError(f"the {label} is not a JSON object")
    return value


# --- JWKS ------------------------------------------------------------------


@dataclass(frozen=True)
class _PublicKey:
    kid: str | None
    algorithm: str
    key: rsa.RSAPublicKey | ec.EllipticCurvePublicKey


def _b64int(value: object, name: str) -> int:
    if not isinstance(value, str) or not value:
        raise ValueError(f"the JWK field {name!r} is missing")
    return int.from_bytes(b64url_decode(value), "big")


def _public_key(jwk: Mapping[str, Any]) -> _PublicKey:
    kind = jwk.get("kty")
    kid_raw = jwk.get("kid")
    kid = None if kid_raw is None else str(kid_raw)
    if kind == "RSA":
        rsa_numbers = rsa.RSAPublicNumbers(_b64int(jwk.get("e"), "e"), _b64int(jwk.get("n"), "n"))
        return _PublicKey(kid, "RS256", rsa_numbers.public_key())
    if kind == "EC":
        if jwk.get("crv") != "P-256":
            raise ValueError(f"the EC curve is {jwk.get('crv')!r}, not P-256")
        ec_numbers = ec.EllipticCurvePublicNumbers(
            _b64int(jwk.get("x"), "x"), _b64int(jwk.get("y"), "y"), ec.SECP256R1()
        )
        return _PublicKey(kid, "ES256", ec_numbers.public_key())
    raise ValueError(f"the key type {kind!r} is not RS256 or ES256")


def _source_is_url(source: str) -> bool:
    return source.startswith(("http://", "https://"))


class Jwks:
    """A cached key set read from an https URL or a local JSON file.

    The document is capped, cached for five minutes, and refetched at most once
    per verification when a token names an unknown ``kid``. Plain http is a
    startup refusal unless the caller explicitly allows it (tests only).
    """

    def __init__(
        self,
        source: str | Path,
        *,
        allow_insecure: bool = False,
        fetch: Fetcher | None = None,
        clock: Clock | None = None,
        ttl: timedelta = JWKS_TTL,
    ) -> None:
        text = str(source)
        if _source_is_url(text):
            if text.startswith("http://") and not allow_insecure:
                raise OidcConfigError(
                    f"the JWKS URL {text!r} is plain http and CDDW_OIDC_ALLOW_INSECURE is unset"
                )
            self._path: Path | None = None
            self._url: str | None = text
        else:
            self._path = Path(text)
            self._url = None
        self._fetch = fetch
        self._clock = clock or (lambda: datetime.now(UTC))
        self._ttl = ttl
        self._lock = threading.Lock()
        self._keys: dict[str, _PublicKey] = {}
        self._unnamed: list[_PublicKey] = []
        self._loaded_at: datetime | None = None

    @property
    def source(self) -> str:
        return self._url or str(self._path)

    def _read(self) -> bytes:
        if self._fetch is not None:
            return self._fetch()
        if self._url is not None:
            return _http_bytes(self._url)
        path = self._path
        if path is None:
            raise JwksError("the JWKS has no source")
        try:
            raw = path.read_bytes()
        except OSError as exc:
            raise JwksError(f"the JWKS file could not be read: {exc}") from exc
        if len(raw) > MAX_DOCUMENT_BYTES:
            raise JwksError("the JWKS document is larger than 256 KiB")
        return raw

    def _load(self) -> None:
        raw = self._read()
        if len(raw) > MAX_DOCUMENT_BYTES:
            raise JwksError("the JWKS document is larger than 256 KiB")
        try:
            document = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_pairs)
        except (UnicodeDecodeError, ValueError) as exc:
            raise JwksError(f"the JWKS is not JSON: {exc}") from exc
        if not isinstance(document, dict):
            raise JwksError("the JWKS is not a JSON object")
        entries = document.get("keys")
        if not isinstance(entries, list) or not entries:
            raise JwksError("the JWKS holds no keys")
        named: dict[str, _PublicKey] = {}
        unnamed: list[_PublicKey] = []
        for entry in entries:
            if not isinstance(entry, dict):
                raise JwksError("a JWKS entry is not an object")
            try:
                public = _public_key(entry)
            except ValueError as exc:
                raise JwksError(f"a JWKS key cannot be used: {exc}") from exc
            if public.kid is None:
                unnamed.append(public)
                continue
            if public.kid in named:
                raise JwksError(f"the JWKS names kid {public.kid!r} twice")
            named[public.kid] = public
        self._keys = named
        self._unnamed = unnamed
        self._loaded_at = self._clock()

    def _ensure(self) -> None:
        stale = self._loaded_at is None or self._clock() - self._loaded_at > self._ttl
        if stale:
            self._load()

    def refresh(self) -> None:
        with self._lock:
            self._load()

    def lookup(self, kid: str | None) -> _PublicKey | None:
        """One key by kid; with no kid the set must hold exactly one key."""
        with self._lock:
            self._ensure()
            if kid is not None:
                return self._keys.get(kid)
            total = len(self._keys) + len(self._unnamed)
            if total != 1:
                return None
            if self._unnamed:
                return self._unnamed[0]
            return next(iter(self._keys.values()))

    def key_count(self) -> int:
        with self._lock:
            self._ensure()
            return len(self._keys) + len(self._unnamed)


# --- the token verifier ----------------------------------------------------


@dataclass(frozen=True)
class Claims:
    subject: str
    display_name: str
    groups: tuple[str, ...]
    raw: Mapping[str, Any] = field(compare=False)


class JwtVerifier:
    """Verify a compact JWS and the OIDC claims that make it a login."""

    def __init__(
        self,
        *,
        issuer: str,
        audience: str,
        jwks: Jwks,
        groups_claim: str = "groups",
        leeway: timedelta = DEFAULT_LEEWAY,
        clock: Clock | None = None,
    ) -> None:
        if leeway < timedelta(0):
            raise ValueError("leeway must not be negative")
        self._issuer = issuer
        self._audience = audience
        self._jwks = jwks
        self._groups_claim = groups_claim
        self._leeway = leeway.total_seconds()
        self._clock = clock or (lambda: datetime.now(UTC))

    def _key_for(self, kid: str | None, algorithm: str) -> _PublicKey:
        entry = self._jwks.lookup(kid)
        if entry is None and kid is not None:
            self._jwks.refresh()
            entry = self._jwks.lookup(kid)
            if entry is None:
                raise TokenError(f"no key for kid {kid!r} after one refetch")
        if entry is None:
            count = self._jwks.key_count()
            raise TokenError(f"the token has no kid and the key set holds {count} keys")
        if entry.algorithm != algorithm:
            raise TokenError(f"kid {kid!r} is a {entry.algorithm} key, not {algorithm}")
        return entry

    @staticmethod
    def _verify_signature(
        entry: _PublicKey, algorithm: str, signing_input: bytes, signature: bytes
    ) -> None:
        key = entry.key
        try:
            if algorithm == "RS256":
                if not isinstance(key, rsa.RSAPublicKey):
                    raise TokenError("the key is not an RSA key")
                key.verify(signature, signing_input, padding.PKCS1v15(), hashes.SHA256())
                return
            if not isinstance(key, ec.EllipticCurvePublicKey):
                raise TokenError("the key is not an EC key")
            if len(signature) != 64:
                raise TokenError("an ES256 signature must be 64 bytes")
            r = int.from_bytes(signature[:32], "big")
            s = int.from_bytes(signature[32:], "big")
            key.verify(encode_dss_signature(r, s), signing_input, ec.ECDSA(hashes.SHA256()))
        except InvalidSignature as exc:
            raise TokenError("the signature does not verify") from exc

    def _epoch(self, payload: Mapping[str, Any], name: str) -> float:
        value = payload.get(name)
        if value is None:
            raise TokenError(f"the token has no {name}")
        if isinstance(value, bool) or not isinstance(value, int | float):
            raise TokenError(f"{name} is not a number")
        return float(value)

    def _optional_epoch(self, payload: Mapping[str, Any], name: str) -> float | None:
        if name not in payload:
            return None
        return self._epoch(payload, name)

    def _check_claims(self, payload: Mapping[str, Any]) -> Claims:
        issuer = payload.get("iss")
        if not isinstance(issuer, str) or issuer != self._issuer:
            raise TokenError(f"the issuer {issuer!r} is not {self._issuer!r}")
        audience = payload.get("aud")
        audiences = [audience] if isinstance(audience, str) else audience
        if (
            not isinstance(audiences, list)
            or not audiences
            or any(not isinstance(item, str) for item in audiences)
            or self._audience not in audiences
        ):
            raise TokenError(f"the audience does not contain {self._audience!r}")
        if "azp" in payload and payload.get("azp") != self._audience:
            raise TokenError("the authorized party is not this client")

        now = self._clock().timestamp()
        expires = self._epoch(payload, "exp")
        if now >= expires + self._leeway:
            raise TokenError("the token expired")
        not_before = self._optional_epoch(payload, "nbf")
        if not_before is not None and not_before > now + self._leeway:
            raise TokenError("the token is not valid yet")
        issued = self._epoch(payload, "iat")
        if issued > now + self._leeway:
            raise TokenError("the token was issued in the future")

        subject = payload.get("sub")
        if not isinstance(subject, str) or not subject.strip():
            raise TokenError("the token has no subject")
        if "\n" in subject or "\r" in subject:
            raise TokenError("the subject is not a usable actor name")

        groups_raw = payload.get(self._groups_claim, [])
        if not isinstance(groups_raw, list) or any(
            not isinstance(group, str) for group in groups_raw
        ):
            raise TokenError(f"the {self._groups_claim} claim is not a list of names")

        name = subject
        for claim in ("preferred_username", "email"):
            value = payload.get(claim)
            if isinstance(value, str) and value.strip():
                name = value
                break
        return Claims(subject.strip(), name, tuple(groups_raw), dict(payload))

    def verify(self, token: str) -> Claims:
        """Prove one compact token; every failure is a named ``TokenError``."""
        if not isinstance(token, str) or not token:
            raise TokenError("the token is empty")
        if len(token.encode("utf-8")) > MAX_TOKEN_BYTES:
            raise TokenError(f"the token is larger than {MAX_TOKEN_BYTES} bytes")
        parts = token.split(".")
        if len(parts) != 3 or any(not part for part in parts):
            raise TokenError("the token is not three non-empty segments")
        try:
            header = _json_object(b64url_decode(parts[0]), "header")
            payload = _json_object(b64url_decode(parts[1]), "payload")
            signature = b64url_decode(parts[2])
        except ValueError as exc:
            raise TokenError(f"the token is not base64url: {exc}") from exc

        algorithm = header.get("alg")
        if algorithm == "none":
            raise TokenError("alg none is refused")
        if not isinstance(algorithm, str) or algorithm not in SUPPORTED_ALGORITHMS:
            raise TokenError(f"the algorithm {algorithm!r} is not supported")
        critical = header.get("crit")
        if critical is not None:
            if not isinstance(critical, list) or not all(
                isinstance(item, str) for item in critical
            ):
                raise TokenError("the crit header is not a list of names")
            if critical:
                raise TokenError("an unknown critical header is refused: " + ", ".join(critical))
        kid_raw = header.get("kid")
        if kid_raw is not None and (not isinstance(kid_raw, str) or not kid_raw):
            raise TokenError("the kid header is not a name")

        entry = self._key_for(kid_raw, algorithm)
        signing_input = f"{parts[0]}.{parts[1]}".encode("ascii")
        self._verify_signature(entry, algorithm, signing_input, signature)
        return self._check_claims(payload)


# --- groups to roles -------------------------------------------------------


class RoleMap:
    """An explicit IdP-group to role map; nothing is implicit or default."""

    def __init__(self, mapping: Mapping[str, str | Role]) -> None:
        clean: dict[str, Role] = {}
        for group, role in mapping.items():
            if not isinstance(group, str) or not group.strip():
                raise OidcConfigError("the role map has a blank group name")
            try:
                clean[group] = Role(role)
            except ValueError as exc:
                raise OidcConfigError(f"group {group!r} maps to unknown role {role!r}") from exc
        self._mapping: Mapping[str, Role] = clean

    @classmethod
    def from_file(cls, path: Path) -> Self:
        try:
            raw = path.read_bytes()
        except OSError as exc:
            raise OidcConfigError(f"the role map could not be read: {exc}") from exc
        try:
            document = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_pairs)
        except (UnicodeDecodeError, ValueError) as exc:
            raise OidcConfigError(f"the role map is not JSON: {exc}") from exc
        if not isinstance(document, dict):
            raise OidcConfigError("the role map is not a JSON object")
        return cls(document)

    def role_for(self, groups: Sequence[str]) -> Role:
        if not groups:
            raise RoleMappingError("the token carries no group, so no role is granted")
        matched = {group: self._mapping[group] for group in groups if group in self._mapping}
        if not matched:
            raise RoleMappingError("no mapped group: " + ", ".join(sorted(groups)))
        roles = set(matched.values())
        if len(roles) > 1:
            detail = ", ".join(f"{group}->{role.value}" for group, role in sorted(matched.items()))
            raise RoleMappingError(f"groups map to different roles: {detail}")
        return next(iter(roles))


# --- sessions --------------------------------------------------------------


@dataclass(frozen=True)
class Session:
    subject: str
    display_name: str
    role: Role
    expires_at: datetime


def sign_session(session: Session, secret: str) -> str:
    payload = {
        "sub": session.subject,
        "name": session.display_name,
        "role": session.role.value,
        "exp": int(session.expires_at.timestamp()),
    }
    body = b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signature = hmac.new(secret.encode("utf-8"), body.encode("ascii"), hashlib.sha256)
    return f"{body}.{b64url_encode(signature.digest())}"


def read_session(cookie: str, secret: str, now: datetime) -> Session:
    parts = cookie.split(".")
    if len(parts) != 2 or any(not part for part in parts):
        raise SessionError("the session cookie is malformed")
    body, signature = parts
    expected = hmac.new(secret.encode("utf-8"), body.encode("ascii"), hashlib.sha256)
    if not hmac.compare_digest(signature, b64url_encode(expected.digest())):
        raise SessionError("the session signature does not verify")
    try:
        payload = json.loads(b64url_decode(body), object_pairs_hook=_unique_pairs)
    except (ValueError, UnicodeDecodeError) as exc:
        raise SessionError(f"the session payload is not JSON: {exc}") from exc
    if not isinstance(payload, dict):
        raise SessionError("the session payload is not an object")
    subject = payload.get("sub")
    name = payload.get("name")
    role = payload.get("role")
    expires = payload.get("exp")
    if (
        not isinstance(subject, str)
        or not subject.strip()
        or not isinstance(name, str)
        or not name.strip()
        or not isinstance(role, str)
        or isinstance(expires, bool)
        or not isinstance(expires, int)
    ):
        raise SessionError("the session payload is incomplete")
    try:
        parsed_role = Role(role)
    except ValueError as exc:
        raise SessionError(f"the session names unknown role {role!r}") from exc
    expires_at = datetime.fromtimestamp(expires, UTC)
    if now >= expires_at:
        raise SessionError("the session expired")
    return Session(subject.strip(), name.strip(), parsed_role, expires_at)


# --- settings and the provider ---------------------------------------------


@dataclass(frozen=True)
class OidcSettings:
    issuer: str
    client_id: str
    client_secret: str
    audience: str
    jwks_source: str
    role_map_path: Path
    session_secret: str
    redirect_uri: str = "http://127.0.0.1:8001/auth/callback"
    session_ttl: timedelta = DEFAULT_SESSION_TTL
    allow_insecure: bool = False
    groups_claim: str = "groups"

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Self:
        """Read the cockpit's SSO settings; name every missing key at once."""
        source: Mapping[str, str] = os.environ if env is None else env
        required = (
            "CDDW_OIDC_ISSUER",
            "CDDW_OIDC_CLIENT_ID",
            "CDDW_OIDC_CLIENT_SECRET",
            "CDDW_OIDC_AUDIENCE",
            "CDDW_OIDC_JWKS",
            "CDDW_OIDC_ROLE_MAP",
            "CDDW_SESSION_SECRET",
        )
        missing = [name for name in required if not str(source.get(name, "")).strip()]
        if missing:
            raise OidcConfigError("missing SSO configuration: " + ", ".join(missing))
        allow_insecure = str(source.get("CDDW_OIDC_ALLOW_INSECURE", "")).strip() == "1"
        issuer = str(source["CDDW_OIDC_ISSUER"]).strip()
        if not issuer.startswith(("https://", "http://")):
            raise OidcConfigError(f"the issuer {issuer!r} is not an http(s) URL")
        if issuer.startswith("http://") and not allow_insecure:
            raise OidcConfigError(
                f"the issuer {issuer!r} is plain http and CDDW_OIDC_ALLOW_INSECURE is unset"
            )
        ttl_raw = str(source.get("CDDW_SESSION_TTL", "")).strip()
        if ttl_raw:
            try:
                seconds = int(ttl_raw)
            except ValueError as exc:
                raise OidcConfigError(
                    f"CDDW_SESSION_TTL {ttl_raw!r} is not an integer number of seconds"
                ) from exc
            if seconds <= 0:
                raise OidcConfigError("CDDW_SESSION_TTL must be positive")
            session_ttl = timedelta(seconds=seconds)
        else:
            session_ttl = DEFAULT_SESSION_TTL
        return cls(
            issuer=issuer,
            client_id=str(source["CDDW_OIDC_CLIENT_ID"]).strip(),
            client_secret=str(source["CDDW_OIDC_CLIENT_SECRET"]),
            audience=str(source["CDDW_OIDC_AUDIENCE"]).strip(),
            jwks_source=str(source["CDDW_OIDC_JWKS"]).strip(),
            role_map_path=Path(str(source["CDDW_OIDC_ROLE_MAP"]).strip()),
            session_secret=str(source["CDDW_SESSION_SECRET"]),
            redirect_uri=str(
                source.get("CDDW_OIDC_REDIRECT_URI", "http://127.0.0.1:8001/auth/callback")
            ).strip(),
            session_ttl=session_ttl,
            allow_insecure=allow_insecure,
            groups_claim=str(source.get("CDDW_OIDC_GROUPS_CLAIM", "groups")).strip(),
        )


@dataclass(frozen=True)
class _Pending:
    nonce: str
    verifier: str
    expires_at: datetime


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(
        self,
        req: Any,
        fp: Any,
        code: Any,
        msg: Any,
        headers: HTTPMessage,
        newurl: Any,
    ) -> None:
        return None


def _opener() -> OpenerDirector:
    return build_opener(_NoRedirect())


def _http_bytes(url: str) -> bytes:
    request = UrlRequest(url, headers={"Accept": "application/json"}, method="GET")
    try:
        with _opener().open(request, timeout=NETWORK_TIMEOUT) as response:
            data: bytes = response.read(MAX_DOCUMENT_BYTES + 1)
    except (HTTPError, URLError, OSError) as exc:
        raise DiscoveryError(f"the identity provider could not be reached: {exc}") from exc
    if len(data) > MAX_DOCUMENT_BYTES:
        raise DiscoveryError("the identity provider response is larger than 256 KiB")
    return data


def _http_form(url: str, fields: Mapping[str, str]) -> Mapping[str, Any]:
    body = urlencode(fields).encode("ascii")
    request = UrlRequest(
        url,
        data=body,
        headers={
            "Accept": "application/json",
            "Content-Type": "application/x-www-form-urlencoded",
        },
        method="POST",
    )
    try:
        with _opener().open(request, timeout=NETWORK_TIMEOUT) as response:
            data: bytes = response.read(MAX_DOCUMENT_BYTES + 1)
    except (HTTPError, URLError, OSError) as exc:
        raise LoginError(f"the token endpoint could not be reached: {exc}") from exc
    if len(data) > MAX_DOCUMENT_BYTES:
        raise LoginError("the token response is larger than 256 KiB")
    try:
        document = json.loads(data.decode("utf-8"), object_pairs_hook=_unique_pairs)
    except (ValueError, UnicodeDecodeError) as exc:
        raise LoginError(f"the token response is not JSON: {exc}") from exc
    if not isinstance(document, dict):
        raise LoginError("the token response is not a JSON object")
    return document


class IdentityProvider:
    """Login, callback and session for one OIDC issuer and one client."""

    def __init__(
        self,
        settings: OidcSettings,
        *,
        clock: Clock | None = None,
        jwks_fetch: Fetcher | None = None,
        discovery: Discovery | None = None,
        exchange: Exchange | None = None,
    ) -> None:
        self.settings = settings
        self._clock = clock or (lambda: datetime.now(UTC))
        self.jwks = Jwks(
            settings.jwks_source,
            allow_insecure=settings.allow_insecure,
            fetch=jwks_fetch,
            clock=self._clock,
        )
        self.verifier = JwtVerifier(
            issuer=settings.issuer,
            audience=settings.audience,
            jwks=self.jwks,
            groups_claim=settings.groups_claim,
            clock=self._clock,
        )
        self.role_map = RoleMap.from_file(settings.role_map_path)
        self._discovery = discovery
        self._exchange = exchange
        self._endpoints: tuple[str, str] | None = None
        self._pending: dict[str, _Pending] = {}
        self._lock = threading.Lock()

    def _endpoints_for(self) -> tuple[str, str]:
        if self._endpoints is not None:
            return self._endpoints
        url = self.settings.issuer.rstrip("/") + _ISSUER_SUFFIX
        if self._discovery is not None:
            document = self._discovery(url)
        else:
            try:
                document = json.loads(
                    _http_bytes(url).decode("utf-8"), object_pairs_hook=_unique_pairs
                )
            except (ValueError, UnicodeDecodeError) as exc:
                raise DiscoveryError(f"the discovery document is not JSON: {exc}") from exc
        if not isinstance(document, dict):
            raise DiscoveryError("the discovery document is not a JSON object")
        if document.get("issuer") != self.settings.issuer:
            raise DiscoveryError("the discovery document names another issuer")
        authorization = document.get("authorization_endpoint")
        token = document.get("token_endpoint")
        if not isinstance(authorization, str) or not isinstance(token, str):
            raise DiscoveryError("the discovery document lacks an endpoint")
        for endpoint in (authorization, token):
            if endpoint.startswith("http://") and not self.settings.allow_insecure:
                raise DiscoveryError(
                    f"the endpoint {endpoint!r} is plain http and CDDW_OIDC_ALLOW_INSECURE is unset"
                )
        self._endpoints = (authorization, token)
        return self._endpoints

    def _prune(self, now: datetime) -> None:
        expired = [state for state, item in self._pending.items() if now >= item.expires_at]
        for state in expired:
            del self._pending[state]

    def authorization_url(self) -> str:
        """Start a login: a single-use state, a nonce and a PKCE S256 challenge."""
        authorization, _ = self._endpoints_for()
        state = secrets.token_urlsafe(32)
        nonce = secrets.token_urlsafe(32)
        verifier = secrets.token_urlsafe(48)
        challenge = b64url_encode(hashlib.sha256(verifier.encode("ascii")).digest())
        now = self._clock()
        with self._lock:
            self._prune(now)
            self._pending[state] = _Pending(nonce, verifier, now + STATE_TTL)
        params = {
            "response_type": "code",
            "client_id": self.settings.client_id,
            "redirect_uri": self.settings.redirect_uri,
            "scope": "openid profile email",
            "state": state,
            "nonce": nonce,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
        separator = "&" if "?" in authorization else "?"
        return authorization + separator + urlencode(params)

    def complete_login(self, query: Mapping[str, list[str]]) -> tuple[Session, str]:
        """Verify the callback and return the session plus its signed cookie."""
        if "error" in query:
            description = (query.get("error_description") or [""])[0]
            raise LoginError(f"the identity provider returned {query['error'][0]}: {description}")
        state = (query.get("state") or [""])[0]
        code = (query.get("code") or [""])[0]
        if not state or not code:
            raise LoginError("the callback needs both code and state")
        now = self._clock()
        with self._lock:
            self._prune(now)
            pending = self._pending.pop(state, None)
        if pending is None:
            raise LoginError("the state is unknown or has already been used")
        if now >= pending.expires_at:
            raise LoginError("the login state expired")
        _, token_endpoint = self._endpoints_for()
        fields = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": self.settings.redirect_uri,
            "client_id": self.settings.client_id,
            "client_secret": self.settings.client_secret,
            "code_verifier": pending.verifier,
        }
        response = (
            self._exchange(fields)
            if self._exchange is not None
            else _http_form(token_endpoint, fields)
        )
        id_token = response.get("id_token")
        if not isinstance(id_token, str) or not id_token:
            raise LoginError("the token endpoint returned no id_token")
        claims = self.verifier.verify(id_token)
        nonce = claims.raw.get("nonce")
        if nonce != pending.nonce:
            raise TokenError("the token nonce does not match the login")
        role = self.role_map.role_for(claims.groups)
        session = Session(
            subject=claims.subject,
            display_name=claims.display_name,
            role=role,
            expires_at=now + self.settings.session_ttl,
        )
        return session, sign_session(session, self.settings.session_secret)

    def authenticate(self, cookie: str | None) -> Session:
        if not cookie:
            raise SessionError("no session cookie; sign in at /auth/login")
        return read_session(cookie, self.settings.session_secret, self._clock())

    def cookie_header(self, cookie: str) -> str:
        parts = [
            f"{COOKIE_NAME}={cookie}",
            "Path=/",
            "HttpOnly",
            "SameSite=Lax",
            f"Max-Age={int(self.settings.session_ttl.total_seconds())}",
        ]
        if self.settings.issuer.startswith("https://"):
            parts.append("Secure")
        return "; ".join(parts)


__all__ = [
    "COOKIE_NAME",
    "Claims",
    "IdentityProvider",
    "Jwks",
    "JwtVerifier",
    "LoginError",
    "OidcConfigError",
    "OidcError",
    "OidcSettings",
    "RoleMap",
    "RoleMappingError",
    "Session",
    "SessionError",
    "TokenError",
    "b64url_decode",
    "b64url_encode",
    "read_session",
    "sign_session",
]

# OIDC token validation with refresh handling
OIDC_TOKEN_VALIDATION = "strict"
