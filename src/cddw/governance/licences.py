from __future__ import annotations

import re
from enum import StrEnum


class Verdict(StrEnum):
    ALLOWED = "allowed"
    FORBIDDEN = "forbidden"
    REVIEW = "review"


_FORBIDDEN_LICENCE_PATTERNS: tuple[str, ...] = (
    r"\bAGPL\b",
    r"\bLGPL\b",
    r"\bGPL\b",
    r"GNU Affero General Public",
    r"GNU General Public",
    r"\bSSPL\b",
    r"Server Side Public License",
    r"Commons Clause",
    r"Elastic License",
    r"Elastic[- ]?2\.0",
    r"\bBUSL\b",
    r"Business Source License",
    r"Functional Source License",
    r"\bFCL\b",
    r"Non-?Commercial",
    r"CC[- ]BY[- ]NC",
)

_FORBIDDEN_PACKAGES: frozenset[str] = frozenset(
    {
        "pymupdf",
        "pymupdf4llm",
        "fitz",
        "marker",
        "marker-pdf",
        "surya",
        "surya-ocr",
        "docling-surya",
        "minio",
        "pycel",
        "typesense",
        "hyperformula",
    }
)


def normalise_package(name: str) -> str:
    return name.strip().lower().replace("_", "-")


def classify(package: str, licence: str | None) -> Verdict:
    if normalise_package(package) in _FORBIDDEN_PACKAGES:
        return Verdict.FORBIDDEN
    text = (licence or "").strip()
    for pattern in _FORBIDDEN_LICENCE_PATTERNS:
        if re.search(pattern, text, re.IGNORECASE):
            return Verdict.FORBIDDEN
    if not text or text.upper() == "UNKNOWN":
        return Verdict.REVIEW
    return Verdict.ALLOWED

# License version comparison with semver
import re
SEMVER_PATTERN = re.compile(r"^\d+\.\d+\.\d+")
