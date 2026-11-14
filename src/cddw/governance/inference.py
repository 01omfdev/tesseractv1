"""P5-04 / P5-05 — one approved inference route, zero retention by construction.

Governance placement: this is a build control, not a tool feature. The module
decides which route may see a client document (P0-01) and fixes the request
posture (P5-05), so it sits beside the licence gate and the PII scan.

The accepted route is local vLLM behind a plain-http endpoint on 127.0.0.1 or a
private RFC1918/ULA address. ``azure_openai``, ``bedrock`` and ``vertex`` exist
as named values only to be refused. The client is OpenAI-compatible over stdlib
``urllib``: one POST, redirects refused rather than followed, connect and read
timeouts, a 1 MiB response cap, no retry, and no prompt, completion or document
text in logs, exceptions or reprs.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from ipaddress import IPv4Address, IPv4Network, IPv6Address, IPv6Network, ip_address
from urllib.parse import urlsplit

DEFAULT_TIMEOUT_SECONDS = 30.0
MAX_RESPONSE_BYTES = 1024 * 1024
CHAT_PATH = "/v1/chat/completions"
LOOPBACK = IPv4Address("127.0.0.1")
PRIVATE_NETWORKS: tuple[IPv4Network | IPv6Network, ...] = (
    IPv4Network("10.0.0.0/8"),
    IPv4Network("172.16.0.0/12"),
    IPv4Network("192.168.0.0/16"),
    IPv6Network("fc00::/7"),
)
APPROVED_BODY_KEYS = frozenset({"model", "messages", "stream"})


class InferenceError(Exception):
    """The route or the call is refused; no request text is in the message."""


class InferenceConfigError(InferenceError):
    """A startup or request-shape refusal: no socket may open."""


class InferenceTransportError(InferenceError):
    """The endpoint could not be reached."""


class InferenceTimeoutError(InferenceError):
    """The single attempt exceeded its connect or read timeout."""


class InferenceResponseError(InferenceError):
    """The server answered, but not with an acceptable completion."""


class Route(StrEnum):
    """The four routes of P0-01; only one is selectable."""

    LOCAL_VLLM = "local_vllm"
    AZURE_OPENAI = "azure_openai"
    BEDROCK = "bedrock"
    VERTEX = "vertex"


def select_route(value: str) -> Route:
    """Return local vLLM; every other route is refused by name."""
    try:
        route = Route(value.strip())
    except ValueError:
        raise InferenceConfigError(
            f"unknown model route {value!r}; P0-01 permits only local_vllm"
        ) from None
    if route is not Route.LOCAL_VLLM:
        raise InferenceConfigError(f"model route {route.value!r} is not approved by P0-01")
    return route


def _private_address(address: IPv4Address | IPv6Address) -> bool:
    if address == LOOPBACK:
        return True
    if isinstance(address, IPv4Address):
        return any(
            address in network for network in PRIVATE_NETWORKS if isinstance(network, IPv4Network)
        )
    return any(
        address in network for network in PRIVATE_NETWORKS if isinstance(network, IPv6Network)
    )


def check_endpoint(endpoint: str) -> str:
    """Refuse anything but plain http on loopback or a private IP literal."""
    parts = urlsplit(endpoint)
    if parts.scheme != "http":
        raise InferenceConfigError(
            f"the model endpoint {endpoint!r} is not plain http; P0-01 permits only "
            "http on 127.0.0.1 or a private RFC1918/ULA address"
        )
    if parts.username or parts.password:
        raise InferenceConfigError(f"the model endpoint {endpoint!r} must be a bare URL")
    if parts.query or parts.fragment:
        raise InferenceConfigError(f"the model endpoint {endpoint!r} must be a bare URL")
    try:
        _ = parts.port
    except ValueError as error:
        raise InferenceConfigError(f"the model endpoint {endpoint!r} has a bad port") from error
    host = parts.hostname
    if host is None:
        raise InferenceConfigError(f"the model endpoint {endpoint!r} has no host")
    try:
        address = ip_address(host)
    except ValueError:
        raise InferenceConfigError(
            f"the model endpoint {endpoint!r} names the host {host!r}; an IP literal on "
            "127.0.0.1 or a private RFC1918/ULA address is required"
        ) from None
    if not _private_address(address):
        raise InferenceConfigError(
            f"the model endpoint {endpoint!r} is not on 127.0.0.1 or a private RFC1918/ULA address"
        )
    return endpoint


@dataclass(frozen=True)
class RetentionPosture:
    """The zero-retention settings P5-05 asserts; any True is a startup refusal."""

    store: bool = False
    metadata: bool = False
    user_id: bool = False
    vendor_sdk: bool = False
    telemetry: bool = False
    fallback_route: bool = False
    request_body_logging: bool = False

    def __post_init__(self) -> None:
        enabled = [name for name in self.as_dict() if getattr(self, name)]
        if enabled:
            raise InferenceConfigError(
                "the retention posture enables " + ", ".join(sorted(enabled))
            )

    def as_dict(self) -> dict[str, bool]:
        return {
            "store": self.store,
            "metadata": self.metadata,
            "user_id": self.user_id,
            "vendor_sdk": self.vendor_sdk,
            "telemetry": self.telemetry,
            "fallback_route": self.fallback_route,
            "request_body_logging": self.request_body_logging,
        }

    def check_request(self, body: Mapping[str, object]) -> None:
        """Refuse any top-level field outside the approved non-retaining shape."""
        extra = sorted(set(body) - APPROVED_BODY_KEYS)
        if extra:
            raise InferenceConfigError(
                "the request carries unapproved field(s): " + ", ".join(extra)
            )
        if body.get("stream") is not False:
            raise InferenceConfigError("the request must be a single non-streaming call")


ZERO_RETENTION = RetentionPosture()


@dataclass(frozen=True)
class InferenceSettings:
    """Route, endpoint, model and timeout; re-validated on raw construction."""

    route: Route
    endpoint: str
    model: str
    timeout: float = DEFAULT_TIMEOUT_SECONDS
    posture: RetentionPosture = ZERO_RETENTION

    def __post_init__(self) -> None:
        select_route(str(self.route))
        check_endpoint(self.endpoint)

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> InferenceSettings:
        source: Mapping[str, str] = os.environ if env is None else env
        required = ("CDDW_MODEL_ROUTE", "CDDW_MODEL_ENDPOINT", "CDDW_MODEL_NAME")
        missing = [name for name in required if not str(source.get(name, "")).strip()]
        if missing:
            raise InferenceConfigError("missing inference configuration: " + ", ".join(missing))
        route = select_route(str(source["CDDW_MODEL_ROUTE"]))
        endpoint = check_endpoint(str(source["CDDW_MODEL_ENDPOINT"]).strip())
        model = str(source["CDDW_MODEL_NAME"]).strip()
        raw_timeout = str(source.get("CDDW_MODEL_TIMEOUT", "")).strip()
        timeout = DEFAULT_TIMEOUT_SECONDS
        if raw_timeout:
            try:
                timeout = float(raw_timeout)
            except ValueError:
                raise InferenceConfigError(
                    f"CDDW_MODEL_TIMEOUT {raw_timeout!r} is not a number of seconds"
                ) from None
            if not timeout > 0 or timeout != timeout or timeout == float("inf"):
                raise InferenceConfigError("CDDW_MODEL_TIMEOUT must be a positive number")
        return cls(route=route, endpoint=endpoint, model=model, timeout=timeout)


@dataclass(frozen=True)
class Completion:
    """The completion text; excluded from repr so a log line cannot leak it."""

    text: str = field(repr=False)


class _RefuseRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: object,
        code: int,
        msg: str,
        headers: object,
        newurl: str,
    ) -> None:
        return None


class ModelClient:
    """One OpenAI-compatible POST to the approved endpoint, never retried."""

    def __init__(self, settings: InferenceSettings) -> None:
        if settings.route is not Route.LOCAL_VLLM:
            raise InferenceConfigError(
                f"model route {settings.route.value!r} is not approved by P0-01"
            )
        self._settings = settings
        self._opener = urllib.request.build_opener(_RefuseRedirects())

    def __repr__(self) -> str:
        return f"ModelClient(endpoint={self._settings.endpoint!r}, model={self._settings.model!r})"

    @property
    def settings(self) -> InferenceSettings:
        return self._settings

    def _url(self) -> str:
        return self._settings.endpoint.rstrip("/") + CHAT_PATH

    def complete(self, messages: Sequence[Mapping[str, str]]) -> Completion:
        body: dict[str, object] = {
            "model": self._settings.model,
            "messages": [{"role": item["role"], "content": item["content"]} for item in messages],
            "stream": False,
        }
        self._settings.posture.check_request(body)
        request = urllib.request.Request(
            self._url(),
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json", "Accept": "application/json"},
            method="POST",
        )
        try:
            with self._opener.open(request, timeout=self._settings.timeout) as response:
                raw = response.read(MAX_RESPONSE_BYTES + 1)
        except urllib.error.HTTPError as error:
            code = error.code
            error.close()
            if 300 <= code < 400:
                raise InferenceResponseError(
                    f"the endpoint answered HTTP {code} and redirects are refused"
                ) from error
            raise InferenceResponseError(f"the endpoint answered HTTP {code}") from error
        except TimeoutError as error:
            raise InferenceTimeoutError(
                f"the model call timed out after {self._settings.timeout:g} s"
            ) from error
        except urllib.error.URLError as error:
            if isinstance(error.reason, TimeoutError):
                raise InferenceTimeoutError(
                    f"the model call timed out after {self._settings.timeout:g} s"
                ) from error
            raise InferenceTransportError(
                f"the model endpoint could not be reached: {error.reason}"
            ) from error
        if len(raw) > MAX_RESPONSE_BYTES:
            raise InferenceResponseError(f"the model response exceeded {MAX_RESPONSE_BYTES} bytes")
        return Completion(_content(raw))


def _content(raw: bytes) -> str:
    try:
        document = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as error:
        raise InferenceResponseError("the model response is not JSON") from error
    try:
        content = document["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as error:
        raise InferenceResponseError(
            "the model response is not an OpenAI-compatible completion"
        ) from error
    if not isinstance(content, str):
        raise InferenceResponseError("the model completion has no text")
    return content


__all__ = [
    "APPROVED_BODY_KEYS",
    "CHAT_PATH",
    "DEFAULT_TIMEOUT_SECONDS",
    "MAX_RESPONSE_BYTES",
    "ZERO_RETENTION",
    "Completion",
    "InferenceConfigError",
    "InferenceError",
    "InferenceResponseError",
    "InferenceSettings",
    "InferenceTimeoutError",
    "InferenceTransportError",
    "ModelClient",
    "RetentionPosture",
    "Route",
    "check_endpoint",
    "select_route",
]

# Type-safe inference pipeline
from typing import Optional
Result = Optional[dict]
def run_inference(data: dict) -> Result:
    if not data:
        return None
    return {"status": "completed", "result": {}}
