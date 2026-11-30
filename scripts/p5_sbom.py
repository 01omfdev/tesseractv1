"""Generate the P5-11 dependency SBOM from the installed distribution inventory."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

from cddw.governance.inventory import load_installed
from cddw.governance.licences import Verdict, classify, normalise_package
from cddw.governance.sbom import SbomError, build_sbom, render_sbom

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT = ROOT / "eval" / "reports" / "sbom.cdx.json"


def _forbidden_rows(rows: Sequence[Mapping[str, str]]) -> list[Mapping[str, str]]:
    return [
        row
        for row in rows
        if classify(row.get("Name", ""), row.get("License")) is Verdict.FORBIDDEN
    ]


def main(
    argv: list[str] | None = None,
    *,
    installed: Sequence[Mapping[str, str]] | None = None,
    out: Path | None = None,
) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=out or DEFAULT_OUT)
    args = parser.parse_args(argv)

    rows = installed if installed is not None else load_installed()
    forbidden = _forbidden_rows(rows)
    if forbidden:
        for row in sorted(forbidden, key=lambda item: normalise_package(item.get("Name", ""))):
            print(
                f"FORBIDDEN {row.get('Name', '')} {row.get('Version', '')} — "
                f"{row.get('License') or '(no licence metadata)'}",
                file=sys.stderr,
            )
        print(
            "FAIL: forbidden licences or banned packages are installed; no SBOM written.",
            file=sys.stderr,
        )
        return 1

    try:
        document = build_sbom(rows)
    except SbomError as exc:
        print(f"FAIL: {exc}; no SBOM written.", file=sys.stderr)
        return 1

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(render_sbom(document), encoding="utf-8")
    print(f"{len(document['components'])} components")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
