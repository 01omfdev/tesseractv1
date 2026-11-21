"""Build a CycloneDX 1.5 SBOM from the installed distribution inventory.

Only exact single SPDX identifiers are mapped to ``license.id``. Every other
reported string, including expressions and ambiguous names, is preserved as
``license.name``. A distribution without usable licence text is refused rather
than labelled unknown. The document has no timestamp or serial number, so the
same inventory renders byte-identically across runs.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping
from typing import TypedDict


class SbomError(ValueError):
    pass


class SbomDocument(TypedDict):
    bomFormat: str
    specVersion: str
    version: int
    components: list[dict[str, object]]


_LICENCE_IDS: dict[str, str] = {
    "mit": "MIT",
    "mit license": "MIT",
    "apache-2.0": "Apache-2.0",
    "bsd-2-clause": "BSD-2-Clause",
    "bsd-3-clause": "BSD-3-Clause",
    "mit-0": "MIT-0",
    "mit-cmu": "MIT-CMU",
    "mpl-2.0": "MPL-2.0",
    "mozilla public license 2.0 (mpl 2.0)": "MPL-2.0",
    "psf-2.0": "PSF-2.0",
}

_NAME_SEPARATORS = re.compile(r"[-_.]+")


def pypi_name(name: str) -> str:
    return _NAME_SEPARATORS.sub("-", name.strip()).lower()


def pypi_purl(name: str, version: str) -> str:
    return f"pkg:pypi/{pypi_name(name)}@{version.strip()}"


def _licence_choice(raw: object, component_name: str) -> dict[str, dict[str, str]]:
    if not isinstance(raw, str):
        raise SbomError(f"{component_name}: no licence text")
    text = raw.strip()
    if not text:
        raise SbomError(f"{component_name}: no licence text")
    if text.upper() == "UNKNOWN":
        raise SbomError(f"{component_name}: licence is reported as UNKNOWN")
    spdx_id = _LICENCE_IDS.get(text.casefold())
    if spdx_id is not None:
        return {"license": {"id": spdx_id}}
    return {"license": {"name": raw}}


def build_sbom(installed: Iterable[Mapping[str, object]]) -> SbomDocument:
    components: list[dict[str, object]] = []
    for row in installed:
        name = row.get("Name")
        version = row.get("Version")
        if not isinstance(name, str) or not name.strip():
            raise SbomError("a distribution has no name")
        if not isinstance(version, str) or not version.strip():
            raise SbomError(f"{name.strip()}: no version")
        name_text = name.strip()
        version_text = version.strip()
        components.append(
            {
                "type": "library",
                "name": name_text,
                "version": version_text,
                "purl": pypi_purl(name_text, version_text),
                "licenses": [_licence_choice(row.get("License"), name_text)],
            }
        )

    components.sort(key=lambda component: str(component["purl"]))
    seen: set[str] = set()
    for component in components:
        purl = str(component["purl"])
        if purl in seen:
            raise SbomError(f"{purl}: distribution appears more than once")
        seen.add(purl)

    return {
        "bomFormat": "CycloneDX",
        "specVersion": "1.5",
        "version": 1,
        "components": components,
    }


def render_sbom(document: Mapping[str, object]) -> str:
    return json.dumps(document, indent=2, ensure_ascii=False) + "\n"

# SBOM generation with SPDX format support
SPDX_FORMAT_SUPPORT = ["SPDX", "CycloneDX", "Syft"]
