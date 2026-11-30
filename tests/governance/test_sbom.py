from __future__ import annotations

import json
import runpy
from collections import Counter
from pathlib import Path

import pytest

from cddw.governance.inventory import load_installed
from cddw.governance.sbom import SbomError, build_sbom, pypi_name, pypi_purl, render_sbom

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = runpy.run_path(str(ROOT / "scripts" / "p5_sbom.py"))
main = SCRIPT["main"]


@pytest.fixture(scope="module")
def installed() -> list[dict[str, str]]:
    return load_installed()


def row(name: str, version: str = "1.0", licence: str = "MIT") -> dict[str, str]:
    return {"Name": name, "Version": version, "License": licence}


def components(document: dict[str, object]) -> list[dict[str, object]]:
    value = document["components"]
    assert isinstance(value, list)
    return value


def only_component(document: dict[str, object]) -> dict[str, object]:
    items = components(document)
    assert len(items) == 1
    return items[0]


def test_real_inventory_is_one_component_per_distribution(
    installed: list[dict[str, str]],
) -> None:
    document = build_sbom(installed)
    items = components(document)
    assert len(installed) == 36
    assert len(items) == 36

    purls = [item["purl"] for item in items]
    assert purls == sorted(purls)
    assert len(set(purls)) == len(purls)
    assert Counter(purls) == Counter(pypi_purl(item["Name"], item["Version"]) for item in installed)

    for item in items:
        assert item["type"] == "library"
        assert isinstance(item["name"], str) and item["name"]
        assert isinstance(item["version"], str) and item["version"]
        assert str(item["purl"]).startswith("pkg:pypi/")
        licences = item["licenses"]
        assert isinstance(licences, list) and len(licences) == 1
        choice = licences[0]
        assert isinstance(choice, dict) and "license" in choice


def test_real_inventory_preserves_ambiguous_names_and_maps_exact_ids(
    installed: list[dict[str, str]],
) -> None:
    choices: list[dict[str, str]] = []
    for component in components(build_sbom(installed)):
        licences = component["licenses"]
        assert isinstance(licences, list)
        for choice in licences:
            assert isinstance(choice, dict)
            licence = choice["license"]
            assert isinstance(licence, dict)
            choices.append(licence)
    assert any("id" in choice for choice in choices)
    assert any("name" in choice for choice in choices)
    assert {"name": "BSD License"} in choices


def test_document_is_cyclonedx_15() -> None:
    document = build_sbom([row("package")])
    assert document["bomFormat"] == "CycloneDX"
    assert document["specVersion"] == "1.5"
    assert document["version"] == 1
    assert "serialNumber" not in document


def test_order_independence_and_byte_identical_render() -> None:
    rows = [
        row("zeta", "3.0", "MIT"),
        row("alpha", "1.0", "Apache-2.0"),
        row("middle_name", "2.0", "BSD License"),
    ]
    first = render_sbom(build_sbom(rows))
    second = render_sbom(build_sbom(list(reversed(rows))))
    assert first == second
    assert first == render_sbom(build_sbom(rows))

    document = json.loads(first)
    purls = [component["purl"] for component in document["components"]]
    assert purls == sorted(purls)


@pytest.mark.parametrize(
    ("reported", "spdx"),
    [
        ("MIT", "MIT"),
        ("MIT License", "MIT"),
        ("Apache-2.0", "Apache-2.0"),
        ("BSD-2-Clause", "BSD-2-Clause"),
        ("BSD-3-Clause", "BSD-3-Clause"),
        ("MIT-0", "MIT-0"),
        ("MIT-CMU", "MIT-CMU"),
        ("MPL-2.0", "MPL-2.0"),
        ("Mozilla Public License 2.0 (MPL 2.0)", "MPL-2.0"),
        ("PSF-2.0", "PSF-2.0"),
    ],
)
def test_unambiguous_reported_licences_use_the_spdx_id(reported: str, spdx: str) -> None:
    component = only_component(build_sbom([row("package", licence=reported)]))
    assert component["licenses"] == [{"license": {"id": spdx}}]


@pytest.mark.parametrize(
    "reported",
    [
        "Acme Internal License 1.0",
        "BSD License",
        "Apache Software License",
        "Apache-2.0 OR BSD-2-Clause",
        "BSD-3-Clause, Apache-2.0, dependency licenses",
        "LicenseRef-Proprietary",
    ],
)
def test_ambiguous_or_unrecognised_licences_are_preserved_verbatim(reported: str) -> None:
    component = only_component(build_sbom([row("package", licence=reported)]))
    assert component["licenses"] == [{"license": {"name": reported}}]


@pytest.mark.parametrize("licence", ["", "   ", "UNKNOWN", "unknown"])
def test_a_component_without_usable_licence_text_is_refused(licence: str) -> None:
    with pytest.raises(SbomError, match="licence"):
        build_sbom([row("package", licence=licence)])


def test_a_component_without_a_licence_field_is_refused() -> None:
    with pytest.raises(SbomError, match="licence"):
        build_sbom([{"Name": "package", "Version": "1.0"}])


@pytest.mark.parametrize(
    "bad",
    [
        {"Version": "1.0", "License": "MIT"},
        {"Name": "package", "License": "MIT"},
        {"Name": "  ", "Version": "1.0", "License": "MIT"},
        {"Name": "package", "Version": "  ", "License": "MIT"},
    ],
)
def test_a_component_without_a_name_or_version_is_refused(bad: dict[str, str]) -> None:
    with pytest.raises(SbomError):
        build_sbom([bad])


def test_duplicate_distribution_is_refused() -> None:
    with pytest.raises(SbomError, match="more than once"):
        build_sbom([row("Foo.Bar", "1.0"), row("foo-bar", "1.0")])


def test_pypi_purl_normalises_the_distribution_name() -> None:
    assert pypi_name("  Ruamel.YAML  ") == "ruamel-yaml"
    assert pypi_name("foo__bar") == "foo-bar"
    assert pypi_purl("zope.interface", "7.0") == "pkg:pypi/zope-interface@7.0"


def test_script_writes_the_sbom_and_prints_the_component_count(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "sbom.cdx.json"
    rows = [row("zeta", "3.0", "MIT"), row("alpha", "1.0", "Apache-2.0")]

    code = main([], installed=rows, out=out)
    captured = capsys.readouterr()

    assert code == 0
    assert "2 components" in captured.out
    assert not captured.err
    assert out.exists()
    text = out.read_text("utf-8")
    assert text == render_sbom(build_sbom(rows))
    document = json.loads(text)
    assert [component["name"] for component in document["components"]] == ["alpha", "zeta"]


def test_a_synthetic_forbidden_package_fails_and_writes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "sbom.cdx.json"
    rows = [row("safe", licence="MIT"), row("PyMuPDF", "1.24.0", "MIT")]

    code = main([], installed=rows, out=out)
    captured = capsys.readouterr()

    assert code == 1
    assert not out.exists()
    assert "FORBIDDEN" in captured.err
    assert "PyMuPDF" in captured.err
    assert "no SBOM written" in captured.err


def test_a_forbidden_reported_licence_fails_and_writes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "sbom.cdx.json"

    code = main([], installed=[row("package", licence="GPL-3.0-only")], out=out)
    captured = capsys.readouterr()

    assert code == 1
    assert not out.exists()
    assert "GPL-3.0-only" in captured.err


def test_a_no_licence_component_makes_the_script_fail(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "sbom.cdx.json"

    code = main([], installed=[row("package", licence="")], out=out)
    captured = capsys.readouterr()

    assert code == 1
    assert not out.exists()
    assert "no licence text" in captured.err
