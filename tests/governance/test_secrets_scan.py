"""P5-10 - the scan catches a key, ignores placeholders and keeps the repo clean."""

from __future__ import annotations

from pathlib import Path

from cddw.governance.secrets import scan_repository, scan_text

ROOT = Path(__file__).resolve().parents[2]


def test_a_known_format_key_is_found() -> None:
    key = "AKIA" + "IOSFODNN7EXAMPLE"

    findings = scan_text(f'aws_access_key_id = "{key}"\n')

    assert [(finding.line, finding.rule) for finding in findings] == [(1, "aws-access-key-id")]


def test_a_private_key_header_is_found() -> None:
    header = "-----BEGIN " + "RSA PRIVATE KEY-----"
    findings = scan_text(header + "\n")

    assert [finding.rule for finding in findings] == ["private-key"]


def test_a_clean_line_has_no_finding() -> None:
    assert scan_text("revenue = 1250\n") == ()


def test_a_placeholder_assignment_is_not_a_finding() -> None:
    assert scan_text('password = "test-key"\n') == ()


def test_an_assigned_secret_is_found() -> None:
    line = 'api_key = "' + "8f3k2m9q1z" + '"\n'
    findings = scan_text(line)

    assert [finding.rule for finding in findings] == ["assigned-secret"]


def test_a_key_in_a_temp_tree_is_found(tmp_path: Path) -> None:
    key = "AKIA" + "IOSFODNN7EXAMPLE"
    (tmp_path / "config.env").write_text(f"AWS_KEY={key}\n", encoding="utf-8")

    findings = scan_repository(tmp_path)

    assert [(finding.path, finding.rule) for finding in findings] == [
        ("config.env", "aws-access-key-id")
    ]


def test_the_repository_is_clean() -> None:
    assert scan_repository(ROOT) == ()


def test_the_gitignore_blocks_key_material() -> None:
    text = (ROOT / ".gitignore").read_text(encoding="utf-8")
    lines = {line.strip() for line in text.splitlines()}

    assert {".env", "*.pem", "*.key", "secrets/", "credentials*.json"} <= lines
