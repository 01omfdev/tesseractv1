"""P5-04 / P5-05 - the route refusals and the zero-retention client, offline.

Every test runs against a loopback fake OpenAI-compatible server or against pure
parsing. No weights, no GPU and no vendor host are contacted.
"""

from __future__ import annotations

import http.server
import json
import logging
import threading
import time
import urllib.error
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from typing import Any

import pytest

from cddw.governance.inference import (
    APPROVED_BODY_KEYS,
    CHAT_PATH,
    MAX_RESPONSE_BYTES,
    ZERO_RETENTION,
    Completion,
    InferenceConfigError,
    InferenceResponseError,
    InferenceSettings,
    InferenceTimeoutError,
    InferenceTransportError,
    ModelClient,
    RetentionPosture,
    Route,
    check_endpoint,
    select_route,
)

PROMPT = "PROMPT-MARKER-7f3c: client page text"
MESSAGES: list[dict[str, str]] = [{"role": "user", "content": PROMPT}]
ENDPOINT = "http://127.0.0.1:8000"
VENDOR_ROUTES = (Route.AZURE_OPENAI, Route.BEDROCK, Route.VERTEX)


@dataclass
class _Record:
    method: str
    path: str
    headers: dict[str, str]
    body: bytes


@dataclass
class _Response:
    status: int = 200
    body: bytes = b""
    delay: float = 0.0
    headers: dict[str, str] = field(default_factory=dict)


def _completion(text: str) -> bytes:
    return json.dumps({"choices": [{"message": {"role": "assistant", "content": text}}]}).encode(
        "utf-8"
    )


class _Handler(http.server.BaseHTTPRequestHandler):
    server: _FakeServer

    def log_message(self, format: str, *args: Any) -> None:
        pass

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length)
        self.server.records.append(
            _Record(
                method=self.command,
                path=self.path,
                headers={name.lower(): value for name, value in self.headers.items()},
                body=body,
            )
        )
        response = self.server.plan(len(self.server.records))
        if response.delay:
            time.sleep(response.delay)
        self.send_response(response.status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(response.body)))
        for name, value in response.headers.items():
            self.send_header(name, value)
        self.end_headers()
        with suppress(OSError):
            self.wfile.write(response.body)


class _FakeServer(http.server.ThreadingHTTPServer):
    daemon_threads = True
    records: list[_Record]
    plan: Callable[[int], _Response]


@contextmanager
def _serve(plan: Callable[[int], _Response]) -> Iterator[_FakeServer]:
    server = _FakeServer(("127.0.0.1", 0), _Handler)
    server.records = []
    server.plan = plan
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def _port(server: _FakeServer) -> int:
    return int(server.server_address[1])


def _settings(port: int, *, timeout: float = 5.0) -> InferenceSettings:
    return InferenceSettings(
        route=Route.LOCAL_VLLM,
        endpoint=f"http://127.0.0.1:{port}",
        model="local-test-model",
        timeout=timeout,
    )


def _env(route: str = "local_vllm", endpoint: str = ENDPOINT) -> dict[str, str]:
    return {
        "CDDW_MODEL_ROUTE": route,
        "CDDW_MODEL_ENDPOINT": endpoint,
        "CDDW_MODEL_NAME": "local-test-model",
    }


class _BrokenOpener:
    """Simulates a refused connection without depending on OS firewall behaviour."""

    def open(self, request: object, timeout: float | None = None) -> object:
        raise urllib.error.URLError(ConnectionRefusedError(10061, "connection refused"))


def test_route_unset_is_refused_and_all_missing_keys_are_named() -> None:
    with pytest.raises(InferenceConfigError) as refused:
        InferenceSettings.from_env({})

    message = str(refused.value)
    for key in ("CDDW_MODEL_ROUTE", "CDDW_MODEL_ENDPOINT", "CDDW_MODEL_NAME"):
        assert key in message


@pytest.mark.parametrize("route", VENDOR_ROUTES)
def test_vendor_routes_are_refused_before_any_socket(route: Route) -> None:
    with (
        _serve(lambda count: _Response(body=_completion("unused"))) as server,
        pytest.raises(InferenceConfigError) as refused,
    ):
        InferenceSettings.from_env(_env(route.value, f"http://127.0.0.1:{_port(server)}"))

    assert f"model route {route.value!r} is not approved by P0-01" in str(refused.value)
    assert server.records == []


def test_a_known_route_value_is_the_only_accepted_one() -> None:
    assert select_route("local_vllm") is Route.LOCAL_VLLM
    with pytest.raises(InferenceConfigError, match="unknown model route"):
        select_route("openai")


@pytest.mark.parametrize(
    ("endpoint", "reason"),
    [
        ("https://api.openai.com", "not plain http"),
        ("https://127.0.0.1:8000", "not plain http"),
        ("http://8.8.8.8:8000", "not on 127.0.0.1 or a private"),
        ("http://localhost:8000", "names the host 'localhost'"),
        ("http://127.0.0.1:8000/v1?key=1", "bare URL"),
    ],
)
def test_public_or_named_endpoints_are_refused_by_name(endpoint: str, reason: str) -> None:
    with pytest.raises(InferenceConfigError) as refused:
        check_endpoint(endpoint)

    assert endpoint in str(refused.value)
    assert reason in str(refused.value)


@pytest.mark.parametrize(
    "endpoint",
    [
        "http://127.0.0.1:8000",
        "http://10.1.2.3:8000",
        "http://172.16.5.4:8000",
        "http://192.168.1.10:8000",
        "http://[fd00::1]:8000",
    ],
)
def test_loopback_and_private_endpoints_are_accepted(endpoint: str) -> None:
    assert check_endpoint(endpoint) == endpoint
    settings = InferenceSettings.from_env(_env(endpoint=endpoint))
    assert settings.route is Route.LOCAL_VLLM
    assert settings.endpoint == endpoint
    assert settings.timeout == 30.0
    assert settings.posture == ZERO_RETENTION


def test_loopback_server_completion_and_request_shape() -> None:
    with _serve(lambda count: _Response(body=_completion("the answer"))) as server:
        client = ModelClient(_settings(_port(server)))
        completion = client.complete(MESSAGES)

    assert isinstance(completion, Completion)
    assert completion.text == "the answer"
    assert len(server.records) == 1
    record = server.records[0]
    assert record.method == "POST"
    assert record.path == CHAT_PATH
    assert record.headers["content-type"] == "application/json"
    body = json.loads(record.body)
    assert set(body) == APPROVED_BODY_KEYS
    assert body["model"] == "local-test-model"
    assert body["messages"] == MESSAGES
    assert body["stream"] is False


def test_request_carries_no_store_metadata_or_user_and_no_extra_fields() -> None:
    with _serve(lambda count: _Response(body=_completion("ok"))) as server:
        ModelClient(_settings(_port(server))).complete(MESSAGES)
        body = json.loads(server.records[0].body)

    for forbidden in ("store", "metadata", "user"):
        assert forbidden not in body
    assert set(body) == {"model", "messages", "stream"}
    with pytest.raises(InferenceConfigError, match="unapproved field"):
        ZERO_RETENTION.check_request({"model": "m", "messages": [], "stream": False, "store": True})


def test_a_retention_flag_turns_on_refuses_startup() -> None:
    with pytest.raises(InferenceConfigError, match="retention posture enables store"):
        RetentionPosture(store=True)
    assert ZERO_RETENTION.as_dict() == {
        "store": False,
        "metadata": False,
        "user_id": False,
        "vendor_sdk": False,
        "telemetry": False,
        "fallback_route": False,
        "request_body_logging": False,
    }


def test_a_vendor_route_is_refused_at_construction_and_by_the_client() -> None:
    with pytest.raises(InferenceConfigError, match="not approved by P0-01"):
        InferenceSettings(route=Route.BEDROCK, endpoint=ENDPOINT, model="m")

    settings = InferenceSettings(route=Route.LOCAL_VLLM, endpoint=ENDPOINT, model="m")
    object.__setattr__(settings, "route", Route.BEDROCK)
    with pytest.raises(InferenceConfigError, match="not approved by P0-01"):
        ModelClient(settings)


@pytest.mark.parametrize(
    "endpoint",
    [
        "https://api.openai.com",
        "http://8.8.8.8:8000",
        "http://localhost:8000",
    ],
)
def test_a_bad_endpoint_is_refused_by_raw_construction_before_any_socket(endpoint: str) -> None:
    with _serve(lambda count: _Response(body=_completion("unexpected"))) as server:
        with pytest.raises(InferenceConfigError, match="the model endpoint"):
            InferenceSettings(route=Route.LOCAL_VLLM, endpoint=endpoint, model="m")
        with pytest.raises(InferenceConfigError, match="must be a bare URL"):
            InferenceSettings(
                route=Route.LOCAL_VLLM,
                endpoint=f"http://127.0.0.1:{_port(server)}/v1?key=1",
                model="m",
            )
        assert server.records == []


def test_http_500_is_named_and_attempted_once() -> None:
    with _serve(lambda count: _Response(status=500, body=b"{}")) as server:
        client = ModelClient(_settings(_port(server)))
        with pytest.raises(InferenceResponseError, match="HTTP 500"):
            client.complete(MESSAGES)

    assert len(server.records) == 1


def test_an_oversized_response_is_named_and_attempted_once() -> None:
    with _serve(lambda count: _Response(body=b"x" * (MAX_RESPONSE_BYTES + 1))) as server:
        client = ModelClient(_settings(_port(server)))
        with pytest.raises(InferenceResponseError, match=f"exceeded {MAX_RESPONSE_BYTES}"):
            client.complete(MESSAGES)

    assert len(server.records) == 1


def test_a_read_timeout_is_named_and_attempted_once() -> None:
    with _serve(lambda count: _Response(body=_completion("too late"), delay=0.6)) as server:
        client = ModelClient(_settings(_port(server), timeout=0.2))
        with pytest.raises(InferenceTimeoutError, match=r"timed out after 0\.2 s"):
            client.complete(MESSAGES)

    assert len(server.records) == 1


def test_a_redirect_is_refused_and_not_followed() -> None:
    with _serve(lambda count: _Response(body=_completion("target"))) as target:
        location = f"http://127.0.0.1:{_port(target)}/elsewhere"
        with _serve(lambda count: _Response(status=302, headers={"Location": location})) as origin:
            client = ModelClient(_settings(_port(origin)))
            with pytest.raises(InferenceResponseError, match="redirects are refused"):
                client.complete(MESSAGES)

            assert len(origin.records) == 1
            assert target.records == []


def test_a_failure_is_not_retried() -> None:
    def plan(count: int) -> _Response:
        if count == 1:
            return _Response(status=503, body=b"{}")
        return _Response(body=_completion("second attempt"))

    with _serve(plan) as server:
        client = ModelClient(_settings(_port(server)))
        with pytest.raises(InferenceResponseError, match="HTTP 503"):
            client.complete(MESSAGES)

    assert len(server.records) == 1


def test_errors_and_reprs_never_carry_the_prompt(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    errors: list[str] = []

    with _serve(lambda count: _Response(status=500, body=PROMPT.encode("utf-8"))) as server:
        client = ModelClient(_settings(_port(server)))
        with pytest.raises(InferenceResponseError) as refused:
            client.complete(MESSAGES)
        errors.append(str(refused.value))
        errors.append(repr(client))

    client = ModelClient(
        InferenceSettings(route=Route.LOCAL_VLLM, endpoint=ENDPOINT, model="m", timeout=2)
    )
    client._opener = _BrokenOpener()  # type: ignore[assignment]
    with pytest.raises(InferenceTransportError) as unreachable:
        client.complete(MESSAGES)
    errors.append(str(unreachable.value))

    assert all(PROMPT not in text for text in errors)
    assert PROMPT not in caplog.text
    assert PROMPT not in repr(Completion(PROMPT))


def test_the_timeout_setting_is_optional_and_validated() -> None:
    assert InferenceSettings.from_env(_env()).timeout == 30.0
    env = _env()
    env["CDDW_MODEL_TIMEOUT"] = "1.5"
    assert InferenceSettings.from_env(env).timeout == 1.5
    for bad in ("soon", "0", "-2"):
        env["CDDW_MODEL_TIMEOUT"] = bad
        with pytest.raises(InferenceConfigError, match="CDDW_MODEL_TIMEOUT"):
            InferenceSettings.from_env(env)
