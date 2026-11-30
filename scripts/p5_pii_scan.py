"""P5-12 — scan ``eval/reports`` and write ``p5-pii-scan.md``.

Every file under the directory is listed. Supported artefacts are scanned with
no allowlist, so every finding is unallowed. A format the scanner cannot read is
refused by name in the report. The command exits non-zero if any finding is
unallowed or any artefact was refused: an unscanned outbound file is not a pass.
The report never prints excerpts, only kinds and locations.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

from cddw.governance.pii import PiiFinding, PiiFormatError, scan_artefact

ROOT = Path(__file__).resolve().parents[1]
REPORTS = ROOT / "eval" / "reports"
OUTPUT = REPORTS / "p5-pii-scan.md"

DETECTORS = (
    ("email", "`local@domain.tld`", "final label of two or more letters"),
    (
        "phone",
        "`+?digits` with spaces, hyphens, dots or parentheses",
        "10-15 digits and a separator; ISO period spans refused",
    ),
    ("ssn", "`DDD-DD-DDDD`", "area not 000, 666 or 9xx"),
    (
        "national_insurance",
        "`AA DD DD DD D`",
        "prefix and suffix letter classes; BG/GB/NK/KN/TN/NT/ZZ refused",
    ),
    ("card", "13-19 digits, optional spaces or hyphens", "Luhn checksum"),
    ("iban", "two letters, two digits, 11-30 alphanumerics", "mod-97 equals 1"),
)


def _relative(path: Path) -> str:
    try:
        return path.relative_to(ROOT).as_posix()
    except ValueError:
        return path.as_posix()


def _summary(files: int, scanned: int, refused: int, findings: int) -> list[str]:
    result = "failed" if findings or refused else "passed"
    return [
        f"files={files}",
        f"scanned={scanned}",
        f"refused={refused}",
        f"findings={findings}",
        f"unallowed={findings}",
        f"result={result}",
    ]


def _render(
    scanned: list[tuple[Path, tuple[PiiFinding, ...]]],
    refused: list[tuple[Path, str]],
) -> str:
    findings = [(path, finding) for path, items in scanned for finding in items]
    lines = [
        "# P5-12 PII scan — deterministic pattern classes",
        "",
        f"Run {date.today().isoformat()} over `eval/reports/` recursively. No allowlist is",
        "supplied, so every finding is unallowed and fails the command; a refused format",
        "fails it too, because an unscanned artefact is not a pass. A clean file is",
        "not evidence that it holds no names: name detection is deferred (see Limits).",
        "",
        "## Summary",
        "",
        "```",
        *_summary(len(scanned) + len(refused), len(scanned), len(refused), len(findings)),
        "```",
        "",
        "## Detectors",
        "",
        "| Kind | Pattern | Validation |",
        "|---|---|---|",
    ]
    lines.extend(f"| {kind} | {pattern} | {rule} |" for kind, pattern, rule in DETECTORS)
    lines.extend(
        [
            "",
            "## Files",
            "",
            "| File | Findings | Kind | Location |",
            "|---|---:|---|---|",
        ]
    )
    for path, items in scanned:
        if not items:
            lines.append(f"| `{_relative(path)}` | 0 | | |")
        for finding in items:
            lines.append(
                f"| `{_relative(path)}` | {len(items)} | {finding.kind.value} "
                f"| `{finding.location}` |"
            )
    lines.extend(["", "## Refused formats", ""])
    if refused:
        lines.extend(["| File | Reason |", "|---|---|"])
        lines.extend(f"| `{_relative(path)}` | {reason} |" for path, reason in refused)
    else:
        lines.append("None.")
    lines.extend(
        [
            "",
            "## Limits",
            "",
            "- **No name detection.** A person's name is not a pattern; no names model,",
            "  gazetteer or heuristic is applied.",
            "- **No free-text semantic pass.** There is no NLP and no model; only the six",
            "  pattern classes above are detected.",
            "- **Allowlist is exact-match only.** The caller supplies whole strings; there",
            "  is no default allowlist and no fuzzy or case-insensitive matching.",
            "- **Wired into the composer, not the ledger.** `render_page` and",
            "  `render_annex` stage each artefact beside its target, scan it with an",
            "  empty allowlist and only then `os.replace` it into place; a finding",
            "  removes the temporary file and raises `PiiBlocked`. The source-ledger",
            "  fact export is not covered by this gate.",
            "- **Values split across lines or XML runs are missed.** Text files are scanned",
            "  line by line; OOXML is scanned text node by text node.",
            "- **XLSX cells only.** Comments, headers, footers, drawings, charts and images",
            "  are not scanned; hidden sheets are.",
            "- **No OCR.** Image-only documents cannot be read and are refused unless their",
            "  extension is one the scanner reads.",
            "- **The report does not scan itself.** `eval/reports/p5-pii-scan.md` is excluded",
            "  so the artefact does not contaminate the next run.",
            "- **Unsupported formats are refused by name and fail the run.** `scan_artefact`",
            "  raises for any extension outside `.xlsx`, `.docx`, `.pptx`, `.csv`, `.json`,",
            "  `.jsonl`, `.md` and `.txt`.",
            "",
        ]
    )
    return "\n".join(lines)


def main() -> int:
    paths = sorted(
        path for path in REPORTS.rglob("*") if path.is_file() and path.resolve() != OUTPUT.resolve()
    )
    scanned: list[tuple[Path, tuple[PiiFinding, ...]]] = []
    refused: list[tuple[Path, str]] = []
    for path in paths:
        try:
            findings = scan_artefact(path)
        except PiiFormatError as exc:
            refused.append((path, str(exc)))
            continue
        scanned.append((path, findings))

    total = sum(len(items) for _, items in scanned)
    OUTPUT.write_text(_render(scanned, refused), encoding="utf-8")
    for line in _summary(len(paths), len(scanned), len(refused), total):
        print(line)
    return 1 if total or refused else 0


if __name__ == "__main__":
    raise SystemExit(main())
