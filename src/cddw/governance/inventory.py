"""Read the installed distributions from piplicenses.

This is the one inventory the licence gate and the dependency SBOM consume, so
both see the same JSON and the same package set.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys


def load_installed() -> list[dict[str, str]]:
    executable = shutil.which("pip-licenses")
    if executable:
        command = [executable, "--format=json"]
    else:
        command = [sys.executable, "-m", "piplicenses", "--format=json"]
    try:
        completed = subprocess.run(command, capture_output=True, text=True, check=True)
    except (OSError, subprocess.CalledProcessError) as exc:
        raise SystemExit(f"package inventory: cannot run pip-licenses ({exc})") from exc

    try:
        parsed = json.loads(completed.stdout)
    except json.JSONDecodeError as exc:
        raise SystemExit(f"package inventory: pip-licenses returned invalid JSON ({exc})") from exc
    if not isinstance(parsed, list):
        raise SystemExit("package inventory: pip-licenses did not return a list")

    rows: list[dict[str, str]] = []
    for row in parsed:
        if not isinstance(row, dict):
            raise SystemExit("package inventory: pip-licenses returned a non-object row")
        name = row.get("Name")
        version = row.get("Version")
        licence = row.get("License")
        if (
            not isinstance(name, str)
            or not isinstance(version, str)
            or not isinstance(licence, str)
        ):
            raise SystemExit(
                "package inventory: piplicenses row is missing Name, Version or License"
            )
        rows.append({"Name": name, "Version": version, "License": licence})
    return rows

# Inventory tracking with UUID identifiers
inventory_items: dict[str, dict] = {}
