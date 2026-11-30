"""P5-06 launcher — `--sso` refuses by name before binding and serves with identity.

Every refusal happens before `load_intuit` or any socket, so these tests need no
database, no IdP and no port. The script is imported as a real module and `serve`
is monkeypatched, so the valid-env case stops at the call and records what the
launcher passed.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from cddw.governance.rbac import ActorRegistry

ROOT = Path(__file__).resolve().parents[2]
CLIENT_SECRET = "client-secret-that-must-not-print"
SESSION_SECRET = "session-secret-that-must-not-print"
ISSUER = "https://idp.example.test"
ENV_KEYS = (
    "CDDW_OIDC_ISSUER",
    "CDDW_OIDC_CLIENT_ID",
    "CDDW_OIDC_CLIENT_SECRET",
    "CDDW_OIDC_AUDIENCE",
    "CDDW_OIDC_JWKS",
    "CDDW_OIDC_ROLE_MAP",
    "CDDW_SESSION_SECRET",
    "CDDW_OIDC_REDIRECT_URI",
    "CDDW_OIDC_ALLOW_INSECURE",
    "CDDW_OIDC_GROUPS_CLAIM",
    "CDDW_SESSION_TTL",
)


class _ServeRecorder:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def __call__(self, *args: Any, **kwargs: Any) -> None:
        self.calls.append({"args": args, "kwargs": kwargs})


def _load_cockpit(name: str) -> ModuleType:
    """Import the script as a real module so monkeypatching reaches main's globals."""
    scripts = str(ROOT / "scripts")
    if scripts not in sys.path:
        sys.path.insert(0, scripts)
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / "intuit_cockpit.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def cockpit(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    module = _load_cockpit(f"intuit_cockpit_{request.node.name}")
    for key in ENV_KEYS:
        monkeypatch.delenv(key, raising=False)
    return module


@pytest.fixture
def sso_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    jwks = tmp_path / "jwks.json"
    jwks.write_text(json.dumps({"keys": []}), encoding="utf-8")
    roles = tmp_path / "roles.json"
    roles.write_text(json.dumps({"consultants": "consultant"}), encoding="utf-8")
    values = {
        "CDDW_OIDC_ISSUER": ISSUER,
        "CDDW_OIDC_CLIENT_ID": "cockpit-client",
        "CDDW_OIDC_CLIENT_SECRET": CLIENT_SECRET,
        "CDDW_OIDC_AUDIENCE": "cddw-cockpit",
        "CDDW_OIDC_JWKS": str(jwks),
        "CDDW_OIDC_ROLE_MAP": str(roles),
        "CDDW_SESSION_SECRET": SESSION_SECRET,
        "CDDW_OIDC_REDIRECT_URI": "https://cockpit.example.test/auth/callback",
    }
    for key, value in values.items():
        monkeypatch.setenv(key, value)
    return values


def _argv(tmp_path: Path, *extra: str) -> list[str]:
    return [
        "--cutoff",
        "2026-11-21",
        "--materiality",
        "1",
        "--currency",
        "USD",
        "--out",
        str(tmp_path / "cards.json"),
        "--actions",
        str(tmp_path / "actions.jsonl"),
        *extra,
    ]


def test_sso_without_serve_is_refused_by_name(
    cockpit: ModuleType, tmp_path: Path, capsys: Any
) -> None:
    code = cockpit.main(_argv(tmp_path, "--sso"))

    printed = capsys.readouterr().out
    assert code == 2
    assert "--sso needs --serve" in printed


def test_sso_with_reviewer_is_refused_by_name(
    cockpit: ModuleType, tmp_path: Path, capsys: Any
) -> None:
    code = cockpit.main(_argv(tmp_path, "--serve", "--sso", "--reviewer", "a:partner"))

    printed = capsys.readouterr().out
    assert code == 2
    assert "--sso and --reviewer cannot be combined" in printed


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
def test_missing_sso_key_is_named_and_serve_is_not_called(
    cockpit: ModuleType,
    sso_env: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: Any,
    key: str,
) -> None:
    recorder = _ServeRecorder()
    monkeypatch.setattr(cockpit, "serve", recorder)
    monkeypatch.delenv(key)

    code = cockpit.main(_argv(tmp_path, "--serve", "--sso"))

    printed = capsys.readouterr().out
    assert code == 2
    assert key in printed
    assert recorder.calls == []
    assert not (tmp_path / "cards.json").exists()


def test_missing_role_map_file_is_refused_by_name(
    cockpit: ModuleType,
    sso_env: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: Any,
) -> None:
    recorder = _ServeRecorder()
    monkeypatch.setattr(cockpit, "serve", recorder)
    monkeypatch.setenv("CDDW_OIDC_ROLE_MAP", str(tmp_path / "no-such-roles.json"))

    code = cockpit.main(_argv(tmp_path, "--serve", "--sso"))

    printed = capsys.readouterr().out
    assert code == 2
    assert "the role map could not be read" in printed
    assert recorder.calls == []


def test_plain_http_issuer_without_insecure_flag_is_refused(
    cockpit: ModuleType,
    sso_env: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: Any,
) -> None:
    recorder = _ServeRecorder()
    monkeypatch.setattr(cockpit, "serve", recorder)
    monkeypatch.setenv("CDDW_OIDC_ISSUER", "http://127.0.0.1:9999")

    code = cockpit.main(_argv(tmp_path, "--serve", "--sso"))

    printed = capsys.readouterr().out
    assert code == 2
    assert "plain http" in printed
    assert "CDDW_OIDC_ALLOW_INSECURE" in printed
    assert recorder.calls == []


def test_plain_http_jwks_without_insecure_flag_is_refused(
    cockpit: ModuleType,
    sso_env: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: Any,
) -> None:
    recorder = _ServeRecorder()
    monkeypatch.setattr(cockpit, "serve", recorder)
    monkeypatch.setenv("CDDW_OIDC_JWKS", "http://127.0.0.1:9999/jwks.json")

    code = cockpit.main(_argv(tmp_path, "--serve", "--sso"))

    printed = capsys.readouterr().out
    assert code == 2
    assert "plain http" in printed
    assert recorder.calls == []


def test_valid_env_serves_with_identity_and_no_hand_written_registry(
    cockpit: ModuleType,
    sso_env: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: Any,
) -> None:
    recorder = _ServeRecorder()
    monkeypatch.setattr(cockpit, "serve", recorder)

    code = cockpit.main(_argv(tmp_path, "--serve", "--sso"))

    printed = capsys.readouterr().out
    assert code == 0
    assert len(recorder.calls) == 1
    kwargs = recorder.calls[0]["kwargs"]
    identity = kwargs["identity"]
    assert identity is not None
    assert identity.settings.issuer == ISSUER
    assert identity.settings.client_id == "cockpit-client"
    registry = kwargs["rbac"]
    assert isinstance(registry, ActorRegistry)
    assert registry.actors() == ()
    assert CLIENT_SECRET not in printed
    assert SESSION_SECRET not in printed
    assert f"issuer: {ISSUER}" in printed
    assert "audience: cddw-cockpit" in printed
    assert "redirect: https://cockpit.example.test/auth/callback" in printed
    assert f"role map: {sso_env['CDDW_OIDC_ROLE_MAP']}" in printed
    assert "identity: signed OIDC sessions" in printed


def test_default_path_still_requires_a_named_reviewer(
    cockpit: ModuleType, tmp_path: Path, capsys: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    recorder = _ServeRecorder()
    monkeypatch.setattr(cockpit, "serve", recorder)

    code = cockpit.main(_argv(tmp_path, "--serve"))

    printed = capsys.readouterr().out
    assert code == 2
    assert "needs at least one --reviewer" in printed
    assert recorder.calls == []


def test_hand_written_reviewer_path_passes_identity_none(
    cockpit: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    recorder = _ServeRecorder()
    monkeypatch.setattr(cockpit, "serve", recorder)

    code = cockpit.main(_argv(tmp_path, "--serve", "--reviewer", "ana:partner"))

    assert code == 0
    assert len(recorder.calls) == 1
    kwargs = recorder.calls[0]["kwargs"]
    assert kwargs["identity"] is None
    assert kwargs["rbac"].actors() == ("ana",)
