"""P5-06 — every way a signed token, a login or a session may be refused.

All keys are generated here, the clock is injected, and no network is used.
The numbered docstrings follow BRIEF U's negative list.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
from collections.abc import Mapping
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from uuid import UUID, uuid4

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature

from cddw.governance.rbac import ActorRegistry, Role
from cddw.review_cockpit import ActionLog, MaterialityPolicy, build_cards, new_claim
from cddw.review_cockpit.api import EvidenceSources, Request, Response, handle_request
from cddw.review_cockpit.oidc import (
    COOKIE_NAME,
    IdentityProvider,
    Jwks,
    JwtVerifier,
    LoginError,
    OidcConfigError,
    OidcSettings,
    RoleMap,
    RoleMappingError,
    Session,
    SessionError,
    TokenError,
    read_session,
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

NOW = datetime(2026, 11, 24, 12, 0, tzinfo=UTC)
ISSUER = "https://idp.example"
AUDIENCE = "cddw-cockpit"
CLIENT_ID = "cddw-client"
CLIENT_SECRET = "client-secret-for-tests"
SESSION_SECRET = "session-secret-for-tests-0123456789"
REDIRECT = "https://app.example/auth/callback"

RSA_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
RSA_OTHER = rsa.generate_private_key(public_exponent=65537, key_size=2048)
EC_KEY = ec.generate_private_key(ec.SECP256R1())


def clock() -> datetime:
    return NOW


def b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def int_b64(number: int) -> str:
    return b64(number.to_bytes((number.bit_length() + 7) // 8, "big"))


def jwk(key: rsa.RSAPrivateKey | ec.EllipticCurvePrivateKey, kid: str) -> dict[str, str]:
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


def jwks_document(*keys: tuple[rsa.RSAPrivateKey | ec.EllipticCurvePrivateKey, str]) -> bytes:
    return json.dumps({"keys": [jwk(key, kid) for key, kid in keys]}).encode()


def encode_segment(document: Mapping[str, object]) -> str:
    return b64(json.dumps(document, separators=(",", ":")).encode())


def sign(
    claims: Mapping[str, object],
    *,
    key: rsa.RSAPrivateKey | ec.EllipticCurvePrivateKey = RSA_KEY,
    kid: str = "rsa-1",
    alg: str = "RS256",
    header: Mapping[str, object] | None = None,
) -> str:
    head = {"alg": alg, "kid": kid, "typ": "JWT"} if header is None else header
    signing_input = f"{encode_segment(head)}.{encode_segment(claims)}".encode("ascii")
    if alg == "RS256" and isinstance(key, rsa.RSAPrivateKey):
        signature = key.sign(signing_input, padding.PKCS1v15(), hashes.SHA256())
    elif alg == "ES256" and isinstance(key, ec.EllipticCurvePrivateKey):
        der = key.sign(signing_input, ec.ECDSA(hashes.SHA256()))
        r, s = decode_dss_signature(der)
        signature = r.to_bytes(32, "big") + s.to_bytes(32, "big")
    else:
        signature = b""
    return f"{signing_input.decode('ascii')}.{b64(signature)}"


def claims(**overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "iss": ISSUER,
        "aud": AUDIENCE,
        "sub": "u-cat",
        "iat": int(NOW.timestamp()),
        "exp": int((NOW + timedelta(minutes=5)).timestamp()),
        "nonce": "nonce-1",
        "groups": ["g-consultant"],
        "preferred_username": "cat",
    }
    base.update(overrides)
    return {key: value for key, value in base.items() if value is not None}


@pytest.fixture
def jwks_file(tmp_path: Path) -> Path:
    path = tmp_path / "jwks.json"
    path.write_bytes(jwks_document((RSA_KEY, "rsa-1")))
    return path


def verifier_for(path: Path, *, groups_claim: str = "groups") -> JwtVerifier:
    return JwtVerifier(
        issuer=ISSUER,
        audience=AUDIENCE,
        jwks=Jwks(path, clock=clock),
        groups_claim=groups_claim,
        leeway=timedelta(seconds=60),
        clock=clock,
    )


# --- 1-11: the token verifier ----------------------------------------------


def test_1_a_tampered_payload_is_refused(jwks_file: Path) -> None:
    token = sign(claims())
    head, _payload, signature = token.split(".")
    forged = encode_segment(claims(sub="u-admin"))
    with pytest.raises(TokenError, match="signature does not verify"):
        verifier_for(jwks_file).verify(f"{head}.{forged}.{signature}")


def test_2_alg_none_is_refused(jwks_file: Path) -> None:
    head = encode_segment({"alg": "none", "kid": "rsa-1"})
    payload = encode_segment(claims())
    with pytest.raises(TokenError, match="alg none"):
        verifier_for(jwks_file).verify(f"{head}.{payload}.eA")

    with pytest.raises(TokenError, match="three non-empty segments"):
        verifier_for(jwks_file).verify(f"{head}.{payload}.")


def test_3_hs256_signed_with_the_public_key_bytes_is_refused(jwks_file: Path) -> None:
    numbers = RSA_KEY.public_key().public_numbers()
    public_bytes = int_b64(numbers.n).encode() + b"." + int_b64(numbers.e).encode()
    head = encode_segment({"alg": "HS256", "kid": "rsa-1"})
    payload = encode_segment(claims())
    signature = hmac.new(public_bytes, f"{head}.{payload}".encode(), hashlib.sha256).digest()
    with pytest.raises(TokenError, match="not supported"):
        verifier_for(jwks_file).verify(f"{head}.{payload}.{b64(signature)}")


def test_4_exp_outside_leeway_is_refused_and_inside_is_accepted(jwks_file: Path) -> None:
    verifier = verifier_for(jwks_file)
    inside = sign(claims(exp=int((NOW - timedelta(seconds=30)).timestamp())))
    assert verifier.verify(inside).subject == "u-cat"

    outside = sign(claims(exp=int((NOW - timedelta(seconds=120)).timestamp())))
    with pytest.raises(TokenError, match="expired"):
        verifier.verify(outside)


def test_5_nbf_in_the_future_is_refused(jwks_file: Path) -> None:
    late = sign(claims(nbf=int((NOW + timedelta(seconds=120)).timestamp())))
    with pytest.raises(TokenError, match="not valid yet"):
        verifier_for(jwks_file).verify(late)

    almost = sign(claims(nbf=int((NOW + timedelta(seconds=30)).timestamp())))
    assert verifier_for(jwks_file).verify(almost).subject == "u-cat"


def test_6_iat_in_the_future_is_refused(jwks_file: Path) -> None:
    early = sign(claims(iat=int((NOW + timedelta(seconds=120)).timestamp())))
    with pytest.raises(TokenError, match="issued in the future"):
        verifier_for(jwks_file).verify(early)

    almost = sign(claims(iat=int((NOW + timedelta(seconds=30)).timestamp())))
    assert verifier_for(jwks_file).verify(almost).subject == "u-cat"


def test_7_a_wrong_issuer_is_refused(jwks_file: Path) -> None:
    with pytest.raises(TokenError, match="issuer"):
        verifier_for(jwks_file).verify(sign(claims(iss="https://evil.example")))


def test_8_a_wrong_audience_is_refused(jwks_file: Path) -> None:
    with pytest.raises(TokenError, match="audience"):
        verifier_for(jwks_file).verify(sign(claims(aud="another-client")))
    with pytest.raises(TokenError, match="authorized party"):
        verifier_for(jwks_file).verify(
            sign(claims(aud=[AUDIENCE, "another-client"], azp="another"))
        )


def test_9_an_unknown_kid_triggers_exactly_one_refetch(tmp_path: Path) -> None:
    documents = [
        jwks_document((RSA_KEY, "rsa-1")),
        jwks_document((RSA_KEY, "rsa-1"), (RSA_OTHER, "rsa-2")),
    ]
    calls: list[int] = []

    def fetch() -> bytes:
        calls.append(len(calls))
        return documents[min(len(calls) - 1, len(documents) - 1)]

    jwks = Jwks("https://idp.example/jwks", fetch=fetch, clock=clock)
    verifier = JwtVerifier(issuer=ISSUER, audience=AUDIENCE, jwks=jwks, clock=clock)
    accepted = sign(claims(), key=RSA_OTHER, kid="rsa-2")
    assert verifier.verify(accepted).subject == "u-cat"
    assert len(calls) == 2

    missing = sign(claims(), key=RSA_OTHER, kid="rsa-missing")
    with pytest.raises(TokenError, match="after one refetch"):
        verifier.verify(missing)
    assert len(calls) == 3


def test_10_a_token_over_8_kib_is_refused(jwks_file: Path) -> None:
    oversized = sign(claims(padding="x" * 9000))
    assert len(oversized.encode()) > 8 * 1024
    with pytest.raises(TokenError, match="larger than 8192 bytes"):
        verifier_for(jwks_file).verify(oversized)


def test_11_a_token_without_sub_is_refused(jwks_file: Path) -> None:
    with pytest.raises(TokenError, match="no subject"):
        verifier_for(jwks_file).verify(sign(claims(sub=None)))


def test_the_es256_algorithm_is_supported(tmp_path: Path) -> None:
    path = tmp_path / "jwks.json"
    path.write_bytes(jwks_document((EC_KEY, "ec-1")))
    token = sign(claims(), key=EC_KEY, kid="ec-1", alg="ES256")
    assert verifier_for(path).verify(token).subject == "u-cat"


def test_an_unknown_critical_header_is_refused(jwks_file: Path) -> None:
    token = sign(claims(), header={"alg": "RS256", "kid": "rsa-1", "crit": ["exp"]})
    with pytest.raises(TokenError, match="critical"):
        verifier_for(jwks_file).verify(token)


# --- 12-13: groups to roles ------------------------------------------------


def test_12_a_group_outside_the_map_grants_no_role() -> None:
    roles = RoleMap({"g-partner": "partner"})
    with pytest.raises(RoleMappingError, match="no mapped group"):
        roles.role_for(["g-consultant"])
    with pytest.raises(RoleMappingError, match="carries no group"):
        roles.role_for([])


def test_13_two_groups_mapping_to_two_roles_are_refused() -> None:
    roles = RoleMap({"g-partner": "partner", "g-admin": "admin"})
    with pytest.raises(RoleMappingError, match="different roles"):
        roles.role_for(["g-partner", "g-admin"])


def test_two_groups_naming_the_same_role_are_accepted() -> None:
    roles = RoleMap({"a": "partner", "b": "partner"})
    assert roles.role_for(["a", "b"]) is Role.PARTNER


def test_the_role_map_refuses_an_unknown_role_string(tmp_path: Path) -> None:
    path = tmp_path / "roles.json"
    path.write_text(json.dumps({"g-owner": "owner"}), encoding="utf-8")
    with pytest.raises(OidcConfigError, match="unknown role"):
        RoleMap.from_file(path)


def test_the_role_map_refuses_duplicate_groups(tmp_path: Path) -> None:
    path = tmp_path / "roles.json"
    path.write_text('{"g": "partner", "g": "admin"}', encoding="utf-8")
    with pytest.raises(OidcConfigError, match="duplicate"):
        RoleMap.from_file(path)


# --- the cockpit deck used by the HTTP tests -------------------------------

CLIENT = UUID(int=2)
ENGAGEMENT = UUID(int=3)
DOC = UUID(int=301)
POLICY = MaterialityPolicy(threshold=Decimal("2000"), currency="USD")


def manifest() -> DocumentManifest:
    return DocumentManifest(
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
        created_by="tester",
    )


def fact() -> Fact:
    return Fact.model_validate(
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
            "source_locator": "ixbrl:test:Revenue|2024|USD",
            "extraction_method": ExtractionMethod.XBRL,
            "extractor_version": "test-0",
            "created_at": NOW,
            "created_by": "tester",
        }
    )


class Deck:
    def __init__(self) -> None:
        self.fact = fact()
        self.claim = new_claim(
            client_id=CLIENT,
            engagement_id=ENGAGEMENT,
            section_id="market_overview",
            assertion="The company operates in industrial software.",
            fact_ids=[self.fact.fact_id],
            created_at=NOW,
            created_by="analyst",
        )
        cards = build_cards(
            [self.claim],
            [],
            {self.fact.fact_id: self.fact},
            {DOC: manifest()},
            POLICY,
        )
        self.card = cards[0]
        self.cards = cards

    def sources(self) -> EvidenceSources:
        return EvidenceSources(
            facts={self.fact.fact_id: self.fact},
            documents={},
            manifests={DOC: manifest()},
        )


@pytest.fixture
def deck() -> Deck:
    return Deck()


# --- the provider and its login flow ---------------------------------------


class FakeIdp:
    def __init__(self) -> None:
        self.token: str | None = None
        self.exchanges: list[Mapping[str, str]] = []

    def exchange(self, fields: Mapping[str, str]) -> Mapping[str, object]:
        self.exchanges.append(dict(fields))
        if self.token is None:
            raise LoginError("the token endpoint was not primed")
        return {"id_token": self.token}

    @staticmethod
    def discovery(url: str) -> Mapping[str, object]:
        assert url.endswith("/.well-known/openid-configuration")
        return {
            "issuer": ISSUER,
            "authorization_endpoint": ISSUER + "/authorize",
            "token_endpoint": ISSUER + "/token",
        }


class Flow:
    def __init__(self, tmp_path: Path) -> None:
        self.idp = FakeIdp()
        roles = tmp_path / "roles.json"
        roles.write_text(
            json.dumps(
                {
                    "g-partner": "partner",
                    "g-em": "em",
                    "g-consultant": "consultant",
                    "g-admin": "admin",
                }
            ),
            encoding="utf-8",
        )
        self.jwks = tmp_path / "jwks.json"
        self.jwks.write_bytes(jwks_document((RSA_KEY, "rsa-1")))
        self.roles = roles
        self.provider = IdentityProvider(
            OidcSettings(
                issuer=ISSUER,
                client_id=CLIENT_ID,
                client_secret=CLIENT_SECRET,
                audience=AUDIENCE,
                jwks_source=str(self.jwks),
                role_map_path=roles,
                session_secret=SESSION_SECRET,
                redirect_uri=REDIRECT,
            ),
            clock=clock,
            discovery=self.idp.discovery,
            exchange=self.idp.exchange,
        )

    def start(self) -> dict[str, list[str]]:
        response = handle_request(
            Request("GET", "/auth/login"),
            (),
            identity=self.provider,
        )
        assert response.status == 302
        assert response.headers["Location"].startswith(ISSUER + "/authorize?")
        return parse_qs(urlsplit(response.headers["Location"]).query)

    def callback(
        self,
        params: Mapping[str, list[str]],
        *,
        nonce: str | None = None,
        code: str = "code-1",
        state: str | None = None,
    ) -> Response:
        self.idp.token = sign(claims(nonce=nonce if nonce is not None else params["nonce"][0]))
        chosen_state = state if state is not None else params["state"][0]
        target = f"/auth/callback?code={code}&state={chosen_state}"
        return handle_request(Request("GET", target), (), identity=self.provider)


def cookie_of(response: Response) -> str:
    header = response.headers["Set-Cookie"]
    return header.split(";", 1)[0]


def session_cookie(subject: str, role: Role, *, expires_in: timedelta = timedelta(hours=1)) -> str:
    session = Session(subject, subject, role, NOW + expires_in)
    return sign_session(session, SESSION_SECRET)


def with_cookie(
    cookie: str, method: str = "GET", target: str = "/queue", body: bytes = b""
) -> Request:
    return Request(method, target, body, headers={"Cookie": f"{COOKIE_NAME}={cookie}"})


# --- 14-21: the HTTP boundary ----------------------------------------------


def test_14_state_mismatch_and_replay_are_400(tmp_path: Path) -> None:
    flow = Flow(tmp_path)
    params = flow.start()
    mismatch = flow.callback(params, state="not-the-state")
    assert mismatch.status == 400
    assert "state" in mismatch.body["error"]

    first = flow.callback(params)
    assert first.status == 303
    replay = flow.callback(params)
    assert replay.status == 400
    assert "already been used" in replay.body["error"]


def test_15_a_nonce_mismatch_is_401(tmp_path: Path) -> None:
    flow = Flow(tmp_path)
    params = flow.start()
    response = flow.callback(params, nonce="another-nonce")
    assert response.status == 401
    assert "nonce" in response.body["error"]
    assert "Set-Cookie" not in response.headers


def test_a_signed_in_consultant_gets_a_session_cookie(tmp_path: Path) -> None:
    flow = Flow(tmp_path)
    params = flow.start()
    response = flow.callback(params)
    assert response.status == 303
    assert response.body["role"] == "consultant"
    cookie = cookie_of(response)
    assert f"{COOKIE_NAME}=" in cookie
    assert "HttpOnly" in response.headers["Set-Cookie"]
    assert "SameSite=Lax" in response.headers["Set-Cookie"]
    assert flow.idp.exchanges[0]["code_verifier"]
    assert flow.idp.exchanges[0]["grant_type"] == "authorization_code"


def test_the_authorization_url_uses_pkce_s256_and_a_single_use_state(tmp_path: Path) -> None:
    flow = Flow(tmp_path)
    params = flow.start()
    assert params["response_type"] == ["code"]
    assert params["code_challenge_method"] == ["S256"]
    assert params["client_id"] == [CLIENT_ID]
    assert params["nonce"][0] != params["state"][0]
    assert len(params["code_challenge"][0]) == 43


def test_16_a_tampered_or_expired_cookie_is_401(tmp_path: Path, deck: Deck) -> None:
    flow = Flow(tmp_path)
    cookie = session_cookie("u-cat", Role.CONSULTANT)
    tampered = cookie[:-2] + ("AA" if cookie[-2:] != "AA" else "BB")
    response = handle_request(with_cookie(tampered), deck.cards, identity=flow.provider)
    assert response.status == 401
    assert "signature" in response.body["error"]

    expired = session_cookie("u-cat", Role.CONSULTANT, expires_in=timedelta(seconds=-1))
    response = handle_request(with_cookie(expired), deck.cards, identity=flow.provider)
    assert response.status == 401
    assert "expired" in response.body["error"]

    with pytest.raises(SessionError, match="no session cookie"):
        flow.provider.authenticate(None)


def test_17_identity_enabled_refuses_a_claimed_actor(tmp_path: Path, deck: Deck) -> None:
    flow = Flow(tmp_path)
    header = handle_request(
        Request("GET", "/queue", headers={"X-Actor": "cat"}),
        deck.cards,
        identity=flow.provider,
    )
    assert header.status == 400
    assert header.body["error"] == "identity is asserted by the session, not by the caller"

    query = handle_request(Request("GET", "/queue?actor=cat"), deck.cards, identity=flow.provider)
    assert query.status == 400


def test_18_the_role_comes_from_the_token_not_the_body(tmp_path: Path, deck: Deck) -> None:
    flow = Flow(tmp_path)
    cookie = session_cookie("u-cat", Role.CONSULTANT)
    response = handle_request(
        with_cookie(
            cookie,
            "POST",
            f"/cards/{deck.card.claim_id}/actions",
            json.dumps({"action": "approve"}).encode(),
        ),
        deck.cards,
        log=ActionLog(),
        identity=flow.provider,
    )
    assert response.status == 403
    assert response.body["permission"] == "decide_card"
    assert response.body["actor"] == "u-cat"


def test_19_an_admin_token_cannot_read_cards_or_evidence(tmp_path: Path, deck: Deck) -> None:
    flow = Flow(tmp_path)
    cookie = session_cookie("u-ada", Role.ADMIN)
    for target in (f"/cards/{deck.card.claim_id}", f"/evidence/{deck.fact.fact_id}"):
        response = handle_request(
            with_cookie(cookie, target=target),
            deck.cards,
            deck.sources(),
            identity=flow.provider,
        )
        assert response.status == 403, target
        assert response.body["actor"] == "u-ada"

    audit = handle_request(with_cookie(cookie, target="/audit"), deck.cards, identity=flow.provider)
    assert audit.status == 200


def test_20_identity_disabled_keeps_the_claimed_actor_path(deck: Deck) -> None:
    registry = ActorRegistry({"cat": Role.CONSULTANT})
    legacy = handle_request(
        Request("GET", "/queue", headers={"X-Actor": "cat"}),
        deck.cards,
        rbac=registry,
    )
    assert legacy.status == 200
    denied = handle_request(Request("GET", "/queue"), deck.cards, rbac=registry)
    assert denied.status == 403


def test_21_a_partner_approve_records_the_verified_subject(tmp_path: Path, deck: Deck) -> None:
    flow = Flow(tmp_path)
    log = ActionLog()
    cookie = session_cookie("u-pat", Role.PARTNER)
    body = json.dumps({"action": "approve", "actor": "u-pat"}).encode()
    response = handle_request(
        with_cookie(cookie, "POST", f"/cards/{deck.card.claim_id}/actions", body),
        deck.cards,
        log=log,
        identity=flow.provider,
    )
    assert response.status == 201
    assert log.actions()[0].actor == "u-pat"

    spoof = Request(
        "POST",
        f"/cards/{deck.card.claim_id}/actions",
        body,
        headers={"Cookie": f"{COOKIE_NAME}={cookie}", "X-Actor": "u-admin"},
    )
    refused = handle_request(spoof, deck.cards, log=log, identity=flow.provider)
    assert refused.status == 400
    assert len(log.actions()) == 1


def test_a_body_actor_that_differs_from_the_session_is_403(tmp_path: Path, deck: Deck) -> None:
    flow = Flow(tmp_path)
    cookie = session_cookie("u-pat", Role.PARTNER)
    body = json.dumps({"action": "approve", "actor": "u-admin"}).encode()
    response = handle_request(
        with_cookie(cookie, "POST", f"/cards/{deck.card.claim_id}/actions", body),
        deck.cards,
        log=ActionLog(),
        identity=flow.provider,
    )
    assert response.status == 403
    assert "body names actor" in response.body["reason"]


# --- 22: startup refuses, and the cookie/session details --------------------

BASE_ENV = {
    "CDDW_OIDC_ISSUER": ISSUER,
    "CDDW_OIDC_CLIENT_ID": CLIENT_ID,
    "CDDW_OIDC_CLIENT_SECRET": CLIENT_SECRET,
    "CDDW_OIDC_AUDIENCE": AUDIENCE,
    "CDDW_OIDC_JWKS": "https://idp.example/jwks",
    "CDDW_OIDC_ROLE_MAP": "roles.json",
    "CDDW_SESSION_SECRET": SESSION_SECRET,
}


@pytest.mark.parametrize(
    "key",
    [
        "CDDW_OIDC_ISSUER",
        "CDDW_OIDC_CLIENT_ID",
        "CDDW_OIDC_CLIENT_SECRET",
        "CDDW_OIDC_AUDIENCE",
        "CDDW_OIDC_JWKS",
        "CDDW_OIDC_ROLE_MAP",
        "CDDW_SESSION_SECRET",
    ],
)
def test_22_each_missing_key_is_named_and_refused(key: str) -> None:
    env = dict(BASE_ENV)
    del env[key]
    with pytest.raises(OidcConfigError, match=key):
        OidcSettings.from_env(env)


def test_22_a_plain_http_issuer_is_refused_without_the_insecure_flag() -> None:
    env = dict(BASE_ENV, CDDW_OIDC_ISSUER="http://idp.example")
    with pytest.raises(OidcConfigError, match="plain http"):
        OidcSettings.from_env(env)

    allowed = OidcSettings.from_env(dict(env, CDDW_OIDC_ALLOW_INSECURE="1"))
    assert allowed.issuer == "http://idp.example"
    assert allowed.allow_insecure is True


def test_22_a_bad_session_ttl_is_refused_by_name() -> None:
    with pytest.raises(OidcConfigError, match="CDDW_SESSION_TTL"):
        OidcSettings.from_env(dict(BASE_ENV, CDDW_SESSION_TTL="soon"))


def test_a_plain_http_jwks_is_refused_unless_allowed(tmp_path: Path) -> None:
    with pytest.raises(OidcConfigError, match="plain http"):
        Jwks("http://idp.example/jwks")
    allowed = Jwks(
        "http://idp.example/jwks",
        allow_insecure=True,
        fetch=lambda: jwks_document((RSA_KEY, "rsa-1")),
    )
    assert allowed.lookup("rsa-1") is not None


def test_the_cookie_is_httponly_lax_and_secure_only_for_https(tmp_path: Path) -> None:
    flow = Flow(tmp_path)
    header = flow.provider.cookie_header("body.signature")
    assert "HttpOnly" in header
    assert "SameSite=Lax" in header
    assert "Secure" in header
    assert f"Max-Age={8 * 3600}" in header

    insecure = OidcSettings(
        issuer="http://127.0.0.1:9000",
        client_id=CLIENT_ID,
        client_secret=CLIENT_SECRET,
        audience=AUDIENCE,
        jwks_source=str(flow.jwks),
        role_map_path=flow.roles,
        session_secret=SESSION_SECRET,
        allow_insecure=True,
    )
    provider = IdentityProvider(insecure, clock=clock, discovery=FakeIdp.discovery)
    assert "Secure" not in provider.cookie_header("body.signature")


def test_a_session_signed_with_another_secret_is_refused() -> None:
    session = Session("u-cat", "cat", Role.CONSULTANT, NOW + timedelta(hours=1))
    cookie = sign_session(session, "another-secret")
    with pytest.raises(SessionError, match="signature"):
        read_session(cookie, SESSION_SECRET, NOW)
    accepted = read_session(sign_session(session, SESSION_SECRET), SESSION_SECRET, NOW)
    assert accepted.role is Role.CONSULTANT


def test_the_static_shell_stays_public_and_data_routes_need_a_session(
    tmp_path: Path, deck: Deck
) -> None:
    flow = Flow(tmp_path)
    shell = handle_request(Request("GET", "/"), deck.cards, identity=flow.provider)
    assert shell.status == 200
    missing = handle_request(Request("GET", "/queue"), deck.cards, identity=flow.provider)
    assert missing.status == 401
    assert "no session cookie" in missing.body["error"]


def test_login_and_callback_refuse_a_post(tmp_path: Path) -> None:
    flow = Flow(tmp_path)
    for target in ("/auth/login", "/auth/callback"):
        response = handle_request(Request("POST", target, b"{}"), (), identity=flow.provider)
        assert response.status == 405, target


def test_an_idp_error_on_the_callback_is_a_named_400(tmp_path: Path) -> None:
    flow = Flow(tmp_path)
    response = handle_request(
        Request("GET", "/auth/callback?error=access_denied&error_description=no"),
        (),
        identity=flow.provider,
    )
    assert response.status == 400
    assert "access_denied" in response.body["error"]


def test_an_unmapped_group_at_the_callback_is_403_with_no_cookie(tmp_path: Path) -> None:
    flow = Flow(tmp_path)
    params = flow.start()
    flow.idp.token = sign(claims(groups=["g-unknown"], nonce=params["nonce"][0]))
    response = handle_request(
        Request(
            "GET",
            f"/auth/callback?code=c&state={params['state'][0]}",
        ),
        (),
        identity=flow.provider,
    )
    assert response.status == 403
    assert "Set-Cookie" not in response.headers


def test_the_display_name_falls_back_to_email_then_subject(jwks_file: Path) -> None:
    verifier = verifier_for(jwks_file)
    email = verifier.verify(sign(claims(preferred_username=None, email="cat@example.com")))
    assert email.display_name == "cat@example.com"
    bare = verifier.verify(sign(claims(preferred_username=None)))
    assert bare.display_name == "u-cat"


def test_duplicate_json_keys_in_a_token_are_refused(jwks_file: Path) -> None:
    raw_payload = b'{"iss":"x","iss":"y"}'
    head = encode_segment({"alg": "RS256", "kid": "rsa-1"})
    payload = b64(raw_payload)
    with pytest.raises(TokenError, match="duplicate"):
        verifier_for(jwks_file).verify(f"{head}.{payload}.{b64(b'sig')}")


def test_the_jwks_cache_is_refreshed_after_its_ttl(tmp_path: Path) -> None:
    moments: list[datetime] = [NOW]

    def moving_clock() -> datetime:
        return moments[0]

    documents = [jwks_document((RSA_KEY, "rsa-1")), jwks_document((RSA_OTHER, "rsa-1"))]
    calls: list[bytes] = []

    def fetch() -> bytes:
        calls.append(documents[min(len(calls), 1)])
        return calls[-1]

    jwks = Jwks("https://idp.example/jwks", fetch=fetch, clock=moving_clock)
    assert jwks.lookup("rsa-1") is not None
    moments[0] = NOW + timedelta(minutes=6)
    assert jwks.lookup("rsa-1") is not None
    assert len(calls) == 2
