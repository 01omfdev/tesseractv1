"""P0-14 — the 200-page golden set, pinned by page-text hashes.

Each entry names one indexed page: the document filename, the 1-based page
number, the sha256 of that page's text and the sha256 of the whole document.
Verification resolves every entry against the saved index and refuses a page
that is not there or a hash that has changed, naming the document and page.
No ledger row and no journal row is involved.
"""

from __future__ import annotations

import hashlib
import json
import math
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from cddw.source_ledger import DocumentIndex, load_index

ROOT = Path(__file__).resolve().parents[1]
D2 = ROOT / "eval" / "source_ledger" / "d2"
INDICES = D2 / "indices"
GOLDEN = ROOT / "eval" / "golden" / "manifest.json"
TOTAL = 200

DOCUMENTS = (
    (
        "INTU-10K-FY2026-0000896878-26-000037.pdf",
        "4472967627eca8e461bfdf03a9fed66c394035af2361beb5d07ff4a6c0ef8160",
    ),
    (
        "WDAY-10K-FY2026.pdf",
        "457cb4e2ba5d010618a04a02e737adf3ca3c8054713d7238aa42b439e32d2dec",
    ),
    (
        "SAGE-AR-FY2025.pdf",
        "21ffd95fa8b4419df6be46eeb9454488f81a5493c972374529caa31a7b87621b",
    ),
)

RULE = (
    "Each page count is allocated in proportion to the document's indexed pages "
    "(largest remainder, document order on ties), then the allocated pages are "
    "spread evenly across 1..N."
)


class GoldenError(RuntimeError):
    """The golden manifest does not resolve against the indices."""


@dataclass(frozen=True)
class Entry:
    document: str
    page: int
    page_sha256: str
    document_sha256: str


def page_digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def load_indices() -> dict[str, DocumentIndex]:
    indices: dict[str, DocumentIndex] = {}
    for name, sha256 in DOCUMENTS:
        path = INDICES / f"{sha256}.json"
        if not path.is_file():
            raise GoldenError(f"{name}: the index {path.name} is missing")
        index = load_index(path)
        if index.sha256 != sha256:
            raise GoldenError(f"{name}: the index records sha256 {index.sha256}, not {sha256}")
        indices[name] = index
    return indices


def allocation(page_counts: list[int], total: int = TOTAL) -> list[int]:
    exact = [total * count / sum(page_counts) for count in page_counts]
    shares = [math.floor(value) for value in exact]
    short = total - sum(shares)
    ranked = sorted(
        range(len(page_counts)),
        key=lambda position: (-(exact[position] - shares[position]), position),
    )
    for position in ranked[:short]:
        shares[position] += 1
    return shares


def spread(page_count: int, count: int) -> list[int]:
    if count < 1 or count > page_count:
        raise GoldenError(f"cannot spread {count} pages over {page_count}")
    if count == 1:
        return [1]
    step = (page_count - 1) / (count - 1)
    pages = [round(1 + position * step) for position in range(count)]
    if len(set(pages)) != count:
        raise GoldenError(f"the spread of {count} pages over {page_count} repeats a page")
    return pages


def build_entries(indices: dict[str, DocumentIndex]) -> tuple[Entry, ...]:
    names = [name for name, _ in DOCUMENTS]
    counts = [len(indices[name].pages) for name in names]
    shares = allocation(counts)
    entries: list[Entry] = []
    for name, count, share in zip(names, counts, shares, strict=True):
        index = indices[name]
        for page in spread(count, share):
            entries.append(
                Entry(
                    document=name,
                    page=page,
                    page_sha256=page_digest(index.pages[page - 1].text),
                    document_sha256=index.sha256,
                )
            )
    if len(entries) != TOTAL:
        raise GoldenError(f"built {len(entries)} entries, expected {TOTAL}")
    return tuple(entries)


def check_entry(entry: Entry, indices: dict[str, DocumentIndex]) -> None:
    index = indices.get(entry.document)
    if index is None:
        raise GoldenError(f"{entry.document}: no index is loaded for that document")
    if entry.document_sha256 != index.sha256:
        raise GoldenError(f"{entry.document}: document sha256 does not match the manifest")
    if not 1 <= entry.page <= len(index.pages):
        raise GoldenError(
            f"{entry.document}: page {entry.page} is not in the index 1..{len(index.pages)}"
        )
    page = index.pages[entry.page - 1]
    if page_digest(page.text) != entry.page_sha256:
        raise GoldenError(f"{entry.document} page {entry.page}: page sha256 does not match")


def verify(entries: tuple[Entry, ...], indices: dict[str, DocumentIndex]) -> None:
    if len(entries) != TOTAL:
        raise GoldenError(f"the manifest has {len(entries)} entries, expected {TOTAL}")
    represented = {entry.document for entry in entries}
    absent = sorted(set(indices) - represented)
    if absent:
        raise GoldenError("no entry for: " + ", ".join(absent))
    for entry in entries:
        check_entry(entry, indices)


def _entry_from(row: Any) -> Entry:
    if not isinstance(row, dict):
        raise GoldenError("an entry is not a JSON object")
    try:
        return Entry(
            document=row["document"],
            page=row["page"],
            page_sha256=row["page_sha256"],
            document_sha256=row["document_sha256"],
        )
    except (KeyError, TypeError) as error:
        raise GoldenError(f"an entry is missing {error}") from error


def _manifest(entries: tuple[Entry, ...], indices: dict[str, DocumentIndex]) -> dict[str, Any]:
    names = [name for name, _ in DOCUMENTS]
    counts = [len(indices[name].pages) for name in names]
    shares = allocation(counts)
    documents = []
    for name, sha256 in DOCUMENTS:
        documents.append(
            {
                "document": name,
                "document_sha256": sha256,
                "rendition": (D2 / "renditions" / name).relative_to(ROOT).as_posix(),
                "index": (INDICES / f"{sha256}.json").relative_to(ROOT).as_posix(),
                "indexed_pages": len(indices[name].pages),
                "golden_pages": shares[names.index(name)],
            }
        )
    return {
        "note": (
            "P0-14 golden set: 200 indexed pages from the three D2 filings. "
            "Each page's text hash pins what the golden set covers; the document "
            "hash pins the file the index was built from."
        ),
        "generated_at": datetime.now(UTC).isoformat(),
        "total": len(entries),
        "rule": RULE,
        "documents": documents,
        "entries": [
            {
                "document": entry.document,
                "page": entry.page,
                "page_sha256": entry.page_sha256,
                "document_sha256": entry.document_sha256,
            }
            for entry in entries
        ],
    }


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    build = not args
    try:
        indices = load_indices()
        if args == ["--check"]:
            data = json.loads(GOLDEN.read_text(encoding="utf-8"))
            entries = tuple(_entry_from(row) for row in data["entries"])
        elif build:
            entries = build_entries(indices)
            GOLDEN.parent.mkdir(parents=True, exist_ok=True)
            GOLDEN.write_text(
                json.dumps(_manifest(entries, indices), indent=2) + "\n", encoding="utf-8"
            )
        else:
            print("usage: p0_golden_manifest.py [--check]")
            return 2
        verify(entries, indices)
    except (GoldenError, json.JSONDecodeError) as error:
        print(f"FAIL {error}")
        return 2

    counts: dict[str, int] = {}
    for entry in entries:
        counts[entry.document] = counts.get(entry.document, 0) + 1
    for name in (name for name, _ in DOCUMENTS):
        print(f"{name}: {counts[name]} pages")
    print(f"{len(entries)} entries verified")
    if build:
        print(f"wrote {GOLDEN.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
