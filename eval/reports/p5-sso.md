# P5-06 — SSO (OIDC) on the review cockpit

**Run 2026-11-24T11:32:05.823355+00:00.** Cockpit `http://127.0.0.1:51696`, issuer `http://127.0.0.1:51695`, redirect `http://127.0.0.1:51696/auth/callback`. Negative checks: 33/33 cells across 22 numbered negatives passed.

Algorithms exercised: **RS256** for the live sign-ins (RSA-2048 key in the loopback JWKS) and **ES256** for one token verified by the same `JwtVerifier`.

## Positive checks

| Check | Result |
|---|---|
| RS256 sign-in (three roles) | passed |
| ES256 token accepted | passed |
| exp inside leeway accepted | passed |
| consultant reads /cards | passed |
| partner approve | passed |
| admin reads /audit | passed |
| partner exports /actions.csv | passed |
| launcher serves signed OIDC sessions | passed |

## Live request table

| # | Actor | Request | Status | Note |
|---:|---|---|---:|---|
| 1 | consultant | `GET /auth/login` | 302 | 302 to the issuer |
| 2 | consultant | `GET /authorize` | 302 | 302 to the callback |
| 3 | consultant | `GET /auth/callback` | 303 | 303, HttpOnly cookie, role consultant |
| 4 | partner | `GET /auth/login` | 302 | 302 to the issuer |
| 5 | partner | `GET /authorize` | 302 | 302 to the callback |
| 6 | partner | `GET /auth/callback` | 303 | 303, HttpOnly cookie, role partner |
| 7 | admin | `GET /auth/login` | 302 | 302 to the issuer |
| 8 | admin | `GET /authorize` | 302 | 302 to the callback |
| 9 | admin | `GET /auth/callback` | 303 | 303, HttpOnly cookie, role admin |
| 10 | consultant | `GET /cards` | 200 |  |
| 11 | consultant | `POST /cards/dff763ee-c7df-5be5-966c-03a2e03d83ba/actions` | 403 |  |
| 12 | partner | `POST /cards/dff763ee-c7df-5be5-966c-03a2e03d83ba/actions` | 201 |  |
| 13 | admin | `GET /cards/dff763ee-c7df-5be5-966c-03a2e03d83ba` | 403 | no read permission for admin |
| 14 | admin | `GET /evidence/991fb66d-2b12-4f4a-af1f-ecadea7a0af6` | 403 | no read permission for admin |
| 15 | admin | `GET /audit` | 200 |  |
| 16 | partner | `GET /actions.csv` | 200 |  |

## Journal

`eval/reports/p5-sso-actions.jsonl` holds **1 row(s)** — the partner approve performed by this check, and nothing else.

- action `991eae4c-0894-5873-a8b8-825e5b378ec5`, claim `dff763ee-c7df-5be5-966c-03a2e03d83ba`, actor `u-pat`, action `approve`, at 2026-11-24T11:32:06.563842+00:00.

No fact row was written. The cockpit's own journal, not PostgreSQL, holds it.

## Negative checks

| # | Check | Layer | Expected | Observed | Result |
|---:|---|---|---|---|---|
| 1 | tampered payload | token | 401 signature | 401 TokenError: the signature does not verify | passed |
| 2 | alg none | token | 401 | 401 TokenError: alg none is refused | passed |
| 3 | HS256 key confusion | token | 401 | 401 TokenError: the algorithm 'HS256' is not supported | passed |
| 4 | exp beyond leeway | token | 401 | 401 TokenError: the token expired | passed |
| 5 | nbf beyond leeway | token | 401 | 401 TokenError: the token is not valid yet | passed |
| 6 | iat in the future | token | 401 | 401 TokenError: the token was issued in the future | passed |
| 7 | wrong issuer | token | 401 | 401 TokenError: the issuer 'https://evil.example' is not 'http://127.0.0.1:51695' | passed |
| 8 | wrong audience | token | 401 | 401 TokenError: the audience does not contain 'cddw-cockpit' | passed |
| 9 | unknown kid | token | 401 after exactly one refetch | 401 after 2 fetches: no key for kid 'rsa-cached' after one refetch | passed |
| 10 | token larger than 8 KiB | token | 401 before crypto | 401 TokenError: the token is larger than 8192 bytes | passed |
| 11 | token without sub | token | 401 | 401 TokenError: the token has no subject | passed |
| 12 | group not in the role map | role map | 403 | 403: no mapped group: idp-consultants | passed |
| 13 | two groups, two roles | role map | 403 | 403: groups map to different roles: a->partner, b->admin | passed |
| 14 | state mismatch | callback | 400 | 400 | passed |
| 14 | replayed state (second use) | callback | 400 | 400 after a 303 first call | passed |
| 15 | nonce mismatch | callback | 401 | 401: the token nonce does not match the login | passed |
| 16 | tampered cookie | session | 401 | 401: the session signature does not verify | passed |
| 16 | expired cookie | session | 401 | 401: the session expired | passed |
| 17 | X-Actor refused | http | 400 | 400: identity is asserted by the session, not by the caller | passed |
| 17 | ?actor= refused | http | 400 | 400: identity is asserted by the session, not by the caller | passed |
| 18 | consultant approve | http | 403 decide_card | 403: decide_card (role consultant does not grant it) | passed |
| 19 | admin reads /cards and /evidence | http | 403 both | /cards 403; /evidence 403 | passed |
| 20 | identity disabled, X-Actor still works | legacy | 200 | 200 | passed |
| 21 | partner approve records the verified sub | journal | actor u-pat | 1 row(s), actor u-pat | passed |
| 21 | X-Actor beside a session is refused | http | 400 | 400: identity is asserted by the session, not by the caller | passed |
| 22 | missing CDDW_OIDC_ISSUER | startup | refused | missing SSO configuration: CDDW_OIDC_ISSUER | passed |
| 22 | missing CDDW_OIDC_CLIENT_ID | startup | refused | missing SSO configuration: CDDW_OIDC_CLIENT_ID | passed |
| 22 | missing CDDW_OIDC_CLIENT_SECRET | startup | refused | missing SSO configuration: CDDW_OIDC_CLIENT_SECRET | passed |
| 22 | missing CDDW_OIDC_AUDIENCE | startup | refused | missing SSO configuration: CDDW_OIDC_AUDIENCE | passed |
| 22 | missing CDDW_OIDC_JWKS | startup | refused | missing SSO configuration: CDDW_OIDC_JWKS | passed |
| 22 | missing CDDW_OIDC_ROLE_MAP | startup | refused | missing SSO configuration: CDDW_OIDC_ROLE_MAP | passed |
| 22 | missing CDDW_SESSION_SECRET | startup | refused | missing SSO configuration: CDDW_SESSION_SECRET | passed |
| 22 | plain http issuer | startup | refused | the issuer 'http://127.0.0.1:9' is plain http and CDDW_OIDC_ALLOW_INSECURE is unset | passed |

The offline suite `tests/review_cockpit/test_oidc.py` pins the same refusals with generated keys and an injected clock; this table is the live run.


## Launcher

The real `scripts/intuit_cockpit.py --serve --sso` ran as a child process on `127.0.0.1:51738`. The fake IdP above served its discovery, JWKS, authorization and token endpoints; the child used no database (`--ledger memory`) and its journal is a temp file.

Command (paths shortened, no secret on the command line):

`python scripts/intuit_cockpit.py --serve --sso --port 51738 --cutoff 2026-11-21 --materiality 1 --currency USD --ledger memory --actions <tmp>/launcher.jsonl --out <tmp>/launcher-cards.json`

Environment: the seven required `CDDW_OIDC_*`/`CDDW_SESSION_SECRET` keys, `CDDW_OIDC_REDIRECT_URI`, and `CDDW_OIDC_ALLOW_INSECURE=1`; no value is printed. `/health` answered 401 because identity is enabled: any HTTP answer means the child is up, and every data route needs a session.

| Check | Observed | Result |
|---|---|---|
| /health answers | 401 | passed |
| /queue without a cookie | 401 | passed |
| consultant /queue | 200 | passed |
| consultant approve | 403 | passed |
| child stopped | yes | passed |
| port 51738 closed | yes | passed |
| launcher journal rows (temp file) | 0 | passed |
| no secret in child output | yes | passed |

## Limits

- **OIDC only, no SAML.** B-S4 names both; this build implements OIDC authorization-code with PKCE, so B-S4 stays *partial*, not covered.
- **One IdP and one client.** Discovery, issuer and audience are fixed at startup; there is no multi-tenant issuer routing.
- **No refresh tokens, no userinfo, no logout/revocation endpoint.** The id_token is the only identity source; a session lives until its Max-Age.
- **The session key is the environment secret plus process memory.** The cookie is a stateless HMAC-SHA256 token, so a cockpit restart keeps it valid until expiry and there is no server-side revocation list.
- **Loopback http and a self-signed fake IdP.** `CDDW_OIDC_ALLOW_INSECURE=1` was used; a real issuer must be https and the cookie then carries `Secure`.
- **No real IdP was contacted.** Discovery, JWKS, authorize and token endpoints were exercised only against the fake issuer this script starts.
- **The journal row is a JSONL cockpit journal,** not the PostgreSQL audit table; no database connection was opened by this check.
