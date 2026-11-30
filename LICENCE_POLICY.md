# Dependency licence policy

The product is sold into firms whose security review will read this. One copyleft package in the runtime is a failed deal, so the rule is mechanical, not judgemental.

## Runtime (shipped to a buyer)

| Licence | Verdict | Notes |
|---|---|---|
| MIT, BSD-2-Clause, BSD-3-Clause, ISC, Apache-2.0, PSF-2.0, 0BSD | Allowed | Attribution kept in NOTICE |
| MPL-2.0 | Allowed with care | File-level copyleft; do not modify the library's files |
| LGPL-2.1 / LGPL-3.0 | **Forbidden** | Relinking obligations are a review finding we will not win |
| GPL-2.0 / GPL-3.0 / AGPL-3.0 | **Forbidden** | |
| SSPL, BUSL, Elastic-2.0, FCL, Commons Clause | **Forbidden** | Not open source in the sense the buyer means |
| CC BY-NC, "non-commercial", "research only" | **Forbidden** | Includes the OpenSanctions data set |
| UNKNOWN / no metadata | **Review required** | Not shipped until a human records the licence |

## Banned by name, regardless of metadata

`PyMuPDF`, `pymupdf4llm`, `fitz`, `marker-pdf`, `surya-ocr`, `docling-surya`, `minio`, `pycel`, `typesense`, `hyperformula`.

Some of these are AGPL; some are only dangerous through a plugin or a transitive dependency. The name list exists because metadata lies and because a coding agent will reach for the popular PDF library by default.

## Tooling (never shipped)

LibreOffice headless (MPL-2.0) and test-only packages may be copyleft only if they never enter the delivered image. The SBOM of the built image, not the dev environment, is the gate that matters at release.

## How the gate works

`scripts/licence_gate.py` reads the installed environment via `pip-licenses`, classifies every package, and exits non-zero on a forbidden licence or a banned name. It runs in CI on every push. `--strict` additionally fails on UNKNOWN.

## Exceptions

There are none at build time. A specific package can only be admitted by an entry in `docs/build/BENCHMARK.md` §17, a written legal note, and a change to the gate in the same commit. Weakening the gate to make a build pass is a defect, not a fix.
