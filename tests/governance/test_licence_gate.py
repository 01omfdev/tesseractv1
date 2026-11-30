from __future__ import annotations

import pytest

from cddw.governance.licences import Verdict, classify, normalise_package


@pytest.mark.parametrize(
    ("licence", "expected"),
    [
        ("MIT", Verdict.ALLOWED),
        ("MIT License", Verdict.ALLOWED),
        ("BSD-3-Clause", Verdict.ALLOWED),
        ("Apache-2.0", Verdict.ALLOWED),
        ("Apache Software License", Verdict.ALLOWED),
        ("MPL-2.0", Verdict.ALLOWED),
        ("PSF-2.0", Verdict.ALLOWED),
        ("GPL-3.0-only", Verdict.FORBIDDEN),
        ("GNU General Public License v2 (GPLv2)", Verdict.FORBIDDEN),
        ("AGPL-3.0-or-later", Verdict.FORBIDDEN),
        ("LGPL-2.1-only", Verdict.FORBIDDEN),
        ("SSPL-1.0", Verdict.FORBIDDEN),
        ("Elastic-2.0", Verdict.FORBIDDEN),
        ("BUSL-1.1", Verdict.FORBIDDEN),
        ("Commons Clause", Verdict.FORBIDDEN),
        ("CC-BY-NC-4.0", Verdict.FORBIDDEN),
        ("UNKNOWN", Verdict.REVIEW),
        ("", Verdict.REVIEW),
        (None, Verdict.REVIEW),
    ],
)
def test_classify(licence: str | None, expected: Verdict) -> None:
    assert classify("some-package", licence) is expected


@pytest.mark.parametrize(
    "package",
    [
        "PyMuPDF",
        "pymupdf4llm",
        "fitz",
        "marker-pdf",
        "surya-ocr",
        "docling-surya",
        "minio",
        "pycel",
    ],
)
def test_banned_packages_are_forbidden_even_with_permissive_metadata(package: str) -> None:
    assert classify(package, "MIT") is Verdict.FORBIDDEN


def test_package_name_normalisation() -> None:
    assert normalise_package(" Ruamel_YAML ") == "ruamel-yaml"
