from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

from .api import load_facts, serve
from .documents import (
    DEFAULT_TEXT_THRESHOLD,
    V1_ALLOWED_LICENCE_CLASSES,
    DocumentIngestError,
    DocumentManifest,
    LicenceClass,
    doc_id_for,
    hash_file,
    ingest_document,
)
from .index import DocumentIndexError, build_index, save_index


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m cddw.source_ledger",
        description="T1 Source Ledger - ingest a document and index its words.",
    )
    commands = parser.add_subparsers(dest="command", required=True)

    ingest = commands.add_parser("ingest", help="hash a PDF and emit its manifest")
    ingest.add_argument("file", type=Path, help="path to the PDF")
    ingest.add_argument(
        "--licence",
        required=True,
        choices=sorted(cls.value for cls in V1_ALLOWED_LICENCE_CLASSES),
    )
    ingest.add_argument("--source-url")
    ingest.add_argument("--language", help="ISO 639-1, optionally with region (e.g. en-GB)")
    ingest.add_argument("--threshold", type=int, default=DEFAULT_TEXT_THRESHOLD)
    ingest.add_argument("--out", type=Path, help="write the manifest JSON here instead of stdout")
    ingest.add_argument("--created-by", default="cli")
    ingest.add_argument("--retrieved-at", help="ISO 8601; defaults to now (local timezone)")

    serve_parser = commands.add_parser("serve", help="serve the read API for a facts JSON file")
    serve_parser.add_argument("--facts", type=Path, required=True, help="JSON list of facts")
    serve_parser.add_argument("--host", default="127.0.0.1", help="bind address (loopback default)")
    serve_parser.add_argument("--port", type=int, default=8000)
    serve_parser.add_argument(
        "--document",
        action="append",
        default=[],
        type=Path,
        help="PDF to serve page images for (repeatable)",
    )

    index = commands.add_parser("index", help="build a word-box index for a manifested PDF")
    index.add_argument("file", type=Path, help="path to the PDF")
    index.add_argument("--manifest", type=Path, required=True, help="manifest JSON from ingest")
    index.add_argument("--out", type=Path, help="index JSON path (default: <file>.index.json)")
    return parser


def _parse_instant(raw: str) -> datetime:
    value = datetime.fromisoformat(raw)
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timestamp must include an offset")
    return value


def _emit(payload: dict[str, object], out: Path | None) -> None:
    rendered = json.dumps(payload, indent=2, ensure_ascii=False)
    if out is None:
        print(rendered)
    else:
        out.write_text(rendered + "\n", encoding="utf-8")
        print(f"wrote {out}")


def _run_ingest(args: argparse.Namespace) -> int:
    retrieved_at = (
        _parse_instant(args.retrieved_at) if args.retrieved_at else datetime.now().astimezone()
    )
    manifest = ingest_document(
        args.file,
        licence_class=LicenceClass(args.licence),
        retrieved_at=retrieved_at,
        created_by=args.created_by,
        source_url=args.source_url,
        language=args.language,
        threshold_chars=args.threshold,
    )
    _emit(manifest.model_dump(mode="json"), args.out)
    if manifest.text_layer is None:
        summary = "structured document, no page text layer"
    else:
        summary = (
            f"{manifest.text_layer.page_count} pages, "
            f"text layer {manifest.text_layer.coverage():.0%}"
        )
    print(
        f"ingested {manifest.filename}: {summary}, sha256 {manifest.sha256[:12]}...",
        file=sys.stderr,
    )
    return 0


def _run_index(args: argparse.Namespace) -> int:
    manifest = DocumentManifest.model_validate_json(args.manifest.read_text(encoding="utf-8"))
    index = build_index(args.file, manifest)
    out = args.out or args.file.with_suffix(".index.json")
    save_index(index, out)
    _emit(
        {
            "doc_id": str(index.doc_id),
            "sha256": index.sha256,
            "pages": index.page_count,
            "words": index.word_count,
            "unlocated_words": index.unlocated_word_count,
            "out": str(out),
        },
        out=None,
    )
    return 0


def _run_serve(args: argparse.Namespace) -> int:
    facts = load_facts(args.facts)
    documents = {doc_id_for(hash_file(path)[0]): path for path in args.document}
    print(
        f"serving {len(facts)} facts and {len(documents)} documents on "
        f"http://{args.host}:{args.port}/",
        file=sys.stderr,
    )
    serve(facts, documents, host=args.host, port=args.port)
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        if args.command == "ingest":
            return _run_ingest(args)
        if args.command == "serve":
            return _run_serve(args)
        return _run_index(args)
    except (DocumentIngestError, DocumentIndexError, ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

# CLI argument parsing with help documentation
import argparse
parser = argparse.ArgumentParser(description="Source Ledger CLI")
