"""Write eval/reports/p5-model.md: route refusals and the loopback client trace.

No weights, no GPU and no vendor host: the only socket is the fake
OpenAI-compatible server on 127.0.0.1 started by this script. Prompt text is
counted, never printed.
"""

from __future__ import annotations

import ast
import contextlib
import http.server
import json
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from cddw.governance.inference import (
    CHAT_PATH,
    ZERO_RETENTION,
    InferenceConfigError,
    InferenceResponseError,
    InferenceSettings,
    ModelClient,
    Route,
    check_endpoint,
)

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "eval" / "reports" / "p5-model.md"
TESTS = ROOT / "tests" / "governance" / "test_inference.py"
MEMO_TESTS = ROOT / "tests" / "governance" / "test_inference_memo.py"
PROMPT = "Synthetic prompt marker for the P5-04 trace; no client text."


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
    headers: dict[str, str] | None = None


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
        self.send_response(response.status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(response.body)))
        for name, value in (response.headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        with contextlib.suppress(OSError):
            self.wfile.write(response.body)


class _FakeServer(http.server.ThreadingHTTPServer):
    daemon_threads = True
    records: list[_Record]
    plan: Callable[[int], _Response]


def _start(plan: Callable[[int], _Response]) -> tuple[_FakeServer, threading.Thread]:
    server = _FakeServer(("127.0.0.1", 0), _Handler)
    server.records = []
    server.plan = plan
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread


def _stop(server: _FakeServer, thread: threading.Thread) -> None:
    server.shutdown()
    server.server_close()
    thread.join(timeout=5)


def _port(server: _FakeServer) -> int:
    return int(server.server_address[1])


def _refusal(call: Callable[[], object]) -> str:
    try:
        call()
    except InferenceConfigError as error:
        return str(error)
    return "NOT REFUSED"


def _env(route: str = "local_vllm", endpoint: str = "http://127.0.0.1:8000") -> dict[str, str]:
    return {
        "CDDW_MODEL_ROUTE": route,
        "CDDW_MODEL_ENDPOINT": endpoint,
        "CDDW_MODEL_NAME": "local-test-model",
    }


def _settings(port: int) -> InferenceSettings:
    return InferenceSettings(
        route=Route.LOCAL_VLLM, endpoint=f"http://127.0.0.1:{port}", model="local-test-model"
    )


def _test_names(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return sorted(
        node.name
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name.startswith("test_")
    )


def main() -> int:
    run_at = datetime.now(UTC)
    checks: list[tuple[str, bool]] = []

    refusals: list[tuple[str, str, str]] = []

    def add_refusal(label: str, call: Callable[[], object], expected: str) -> None:
        message = _refusal(call)
        refusals.append((label, message, expected))
        checks.append((label, expected in message))

    add_refusal(
        "route unset",
        lambda: InferenceSettings.from_env({}),
        "missing inference configuration: CDDW_MODEL_ROUTE",
    )
    for route in (Route.AZURE_OPENAI, Route.BEDROCK, Route.VERTEX):
        add_refusal(
            f"route {route.value}",
            lambda route=route: InferenceSettings.from_env(_env(route.value)),
            f"model route {route.value!r} is not approved by P0-01",
        )
    add_refusal(
        "https vendor URL",
        lambda: check_endpoint("https://api.openai.com"),
        "not plain http",
    )
    add_refusal(
        "public IP",
        lambda: check_endpoint("http://8.8.8.8:8000"),
        "not on 127.0.0.1 or a private",
    )
    add_refusal(
        "hostname",
        lambda: check_endpoint("http://localhost:8000"),
        "names the host 'localhost'",
    )

    server, thread = _start(lambda count: _Response(body=_completion("the fake answer")))
    try:
        completion = ModelClient(_settings(_port(server))).complete(
            [{"role": "user", "content": PROMPT}]
        )
    finally:
        _stop(server, thread)

    record = server.records[0]
    body = json.loads(record.body)
    checks.append(
        ("one POST to the chat path", record.method == "POST" and record.path == CHAT_PATH)
    )
    checks.append(
        ("body keys exactly model/messages/stream", sorted(body) == ["messages", "model", "stream"])
    )
    checks.append(("no store/metadata/user", not ({"store", "metadata", "user"} & set(body))))
    checks.append(("stream false", body["stream"] is False))
    checks.append(("completion parsed", completion.text == "the fake answer"))
    checks.append(("attempts", len(server.records) == 1))

    failure_server, failure_thread = _start(lambda count: _Response(status=500, body=b"{}"))
    try:
        error_500 = _refusal_error(
            lambda: ModelClient(_settings(_port(failure_server))).complete(
                [{"role": "user", "content": PROMPT}]
            )
        )
    finally:
        _stop(failure_server, failure_thread)

    target, target_thread = _start(lambda count: _Response(body=_completion("redirect target")))
    location = f"http://127.0.0.1:{_port(target)}/elsewhere"
    origin, origin_thread = _start(
        lambda count: _Response(status=302, headers={"Location": location})
    )
    try:
        error_redirect = _refusal_error(
            lambda: ModelClient(_settings(_port(origin))).complete(
                [{"role": "user", "content": PROMPT}]
            )
        )
    finally:
        _stop(origin, origin_thread)
        _stop(target, target_thread)

    checks.append(("HTTP 500 named", "HTTP 500" in error_500))
    checks.append(("500 attempts once", len(failure_server.records) == 1))
    checks.append(("redirect named", "redirects are refused" in error_redirect))
    checks.append(("redirect not followed", target.records == [] and len(origin.records) == 1))

    posture = ZERO_RETENTION.as_dict()
    checks.append(("posture all false", not any(posture.values())))

    prompt_chars = len(PROMPT)
    passed = all(result for _, result in checks)
    test_names = _test_names(TESTS)
    memo_names = _test_names(MEMO_TESTS)

    lines = [
        "# P5-04 / P5-05 — one approved route, zero retention by construction",
        "",
        f"Run: {run_at.isoformat()}. No weights, no GPU and no vendor host: the only "
        "socket is the fake OpenAI-compatible server on 127.0.0.1 started by "
        "`scripts/p5_model_report.py`. Prompt text is counted, never printed.",
        "",
        "## Route refusals",
        "",
        "| Input | Result |",
        "|---|---|",
    ]
    for label, message, expected in refusals:
        lines.append(f"| {label} | {'refused: ' + message if expected in message else message} |")
    lines += [
        "",
        "## Loopback request trace",
        "",
        "| Reading | Value |",
        "|---|---|",
        f"| method | {record.method} |",
        f"| path | `{record.path}` |",
        f"| `content-type` | {record.headers.get('content-type')} |",
        f"| body keys | {', '.join(sorted(body))} (exactly three) |",
        f"| `stream` | {json.dumps(body['stream'])} |",
        f"| model | {body['model']} |",
        f"| message roles | {', '.join(item['role'] for item in body['messages'])} |",
        f"| message text | elided ({prompt_chars} characters sent, not printed) |",
        f"| completion text | elided ({len(completion.text)} characters parsed) |",
        f"| attempts | {len(server.records)} |",
        "",
        "## Failure traces",
        "",
        "| Scenario | Error | Attempts |",
        "|---|---|---|",
        f"| server 500 | {error_500} | {len(failure_server.records)} |",
        f"| redirect 302 | {error_redirect} | origin {len(origin.records)}, "
        f"target {len(target.records)} |",
        "",
        "## Zero-retention posture",
        "",
        "| Setting | Value |",
        "|---|---|",
    ]
    lines += [f"| {name} | {str(value).lower()} |" for name, value in posture.items()]
    lines += [
        "",
        "## Tests",
        "",
        f"`tests/governance/test_inference.py` — {len(test_names)} test functions "
        "(run by pytest, not by this script):",
        "",
    ]
    lines += [f"- `{name}`" for name in test_names]
    lines += [
        "",
        f"`tests/governance/test_inference_memo.py` — {len(memo_names)} test functions "
        "pin the accepted memo and its decision sentence.",
        "",
        "## Limits",
        "",
        "- No real vLLM: the server is a fake that returns a fixed completion.",
        "- No GPU and no model weights; no latency or throughput figure is claimed.",
        "- No vendor route is built, configured or contacted; the three refusals are "
        "the whole evidence that they are closed.",
        "- No streaming and no tools/function calling; one non-streaming request shape.",
        "- No model-quality claim: the parsed text is the fake server's constant.",
        f"- Result: {'passed' if passed else 'FAILED'} — "
        f"{sum(result for _, result in checks)}/{len(checks)} checks.",
        "",
    ]
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text("\n".join(lines), encoding="utf-8")
    print(
        f"{sum(result for _, result in checks)}/{len(checks)} checks -> {REPORT.relative_to(ROOT)}"
    )
    return 0 if passed else 1


def _refusal_error(call: Callable[[], object]) -> str:
    try:
        call()
    except InferenceResponseError as error:
        return str(error)
    return "NOT REFUSED"


if __name__ == "__main__":
    raise SystemExit(main())
