# P5-11 dependency SBOM (partial)

Generated with `uv run python scripts/p5_sbom.py`, which reads the same
`piplicenses --format=json` inventory as `scripts/licence_gate.py`. The run in
this workspace produced `eval/reports/sbom.cdx.json`: CycloneDX 1.5, 36
components, one per installed distribution, sorted by purl (sha256
`8e8da62d5c24bc3ca4593caa15be230ebc4af7dbe4754c930f9ff0438606e2ab`). The
licence gate reported 36 packages: 36 allowed, 0 forbidden, 0 review.

## Licence handling

A component receives `license.id` only when the reported string is an exact,
unambiguous single SPDX identifier. The mapping used today is MIT, Apache-2.0,
BSD-2-Clause, BSD-3-Clause, MIT-0, MIT-CMU, MPL-2.0 and PSF-2.0, including the
unambiguous reported forms `MIT License` and
`Mozilla Public License 2.0 (MPL 2.0)`.

Every other reported string is preserved verbatim as `license.name`; nothing is
guessed. The artefact therefore keeps, for example, `BSD License` (ambiguous
between two BSD variants), `Apache-2.0 OR BSD-3-Clause` and
`Apache-2.0 OR BSD-2-Clause` (expressions), the compound
`BSD-3-Clause, Apache-2.0, dependency licenses` string, and
`LicenseRef-Proprietary`. A distribution with no licence text, or a licence
reported as `UNKNOWN`, is a refusal: the build fails and no SBOM is written. If
the licence gate's forbidden set is non-empty, the script exits non-zero before
writing anything.

The document has no timestamp or serial number and its components are sorted by
purl, so the same inventory renders byte-identically across runs.

## Not covered

- **No container image scan.** There is no image to scan: Docker is unavailable
  on this machine and P5-01 (the Docker Compose bundle) is unbuilt. This SBOM
  describes the Python environment, not an image's OS packages or layers.
- **No CI job.** There is no CI runner in this workspace, so generation is a
  local command, not a required pipeline check.
- **No hash verification of wheels.** `piplicenses` reports name, version and
  licence text; it does not report wheel files or hashes. Nothing here proves
  that the installed bytes match a recorded hash.
- **No transitive metadata beyond what piplicenses reports.** The document has
  no dependency graph, resolved edges or transitive component list; it contains
  only the installed distributions piplicenses enumerates.
