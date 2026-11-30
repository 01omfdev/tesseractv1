"""Fail when a credential-shaped string sits in repository text (P5-10)."""

from __future__ import annotations

import argparse
from pathlib import Path

from cddw.governance.secrets import scan_repository

ROOT = Path(__file__).resolve().parents[1]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args(argv)

    findings = scan_repository(args.root)
    for finding in findings:
        print(f"FAIL {finding.path}:{finding.line} {finding.rule}")
    print(f"{len(findings)} findings")
    return 1 if findings else 0


if __name__ == "__main__":
    raise SystemExit(main())
