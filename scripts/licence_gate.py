"""Fail the build when the installed environment contains a forbidden licence."""

from __future__ import annotations

import argparse
import sys

from cddw.governance.inventory import load_installed
from cddw.governance.licences import Verdict, classify, normalise_package

_ORDER = {Verdict.FORBIDDEN: 0, Verdict.REVIEW: 1, Verdict.ALLOWED: 2}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--strict", action="store_true", help="treat UNKNOWN licences as failures")
    args = parser.parse_args(argv)

    rows = []
    for entry in load_installed():
        name = entry.get("Name", "")
        licence = entry.get("License", "")
        rows.append((classify(name, licence), name, entry.get("Version", ""), licence))

    rows.sort(key=lambda row: (_ORDER[row[0]], normalise_package(row[1])))

    forbidden = [row for row in rows if row[0] is Verdict.FORBIDDEN]
    review = [row for row in rows if row[0] is Verdict.REVIEW]

    for verdict, name, version, licence in rows:
        if verdict is Verdict.ALLOWED:
            continue
        print(f"{verdict.value.upper():9} {name} {version} — {licence or '(no licence metadata)'}")

    print(
        f"\n{len(rows)} packages: {len(rows) - len(forbidden) - len(review)} allowed, "
        f"{len(forbidden)} forbidden, {len(review)} review."
    )

    if forbidden:
        print("FAIL: forbidden licences or banned packages are installed.", file=sys.stderr)
        return 1
    if review and args.strict:
        print("FAIL: unclassified licences present under --strict.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
