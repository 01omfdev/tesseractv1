from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from pydantic import ValidationError
from reportlab.lib.pagesizes import LETTER
from reportlab.pdfgen import canvas

from cddw.source_ledger.cli import main
from cddw.source_ledger.documents import (
    DocumentManifest,
    LicenceClass,
    TextLayerStats,
    doc_id_for,
    ingest_document,
)
from cddw.source_ledger.index import (
    DocumentIndex,
    IndexIntegrityError,
    PageIndex,
    WordBox,
    build_index,
    load_index,
    save_index,
)
from cddw.source_ledger.models import BBox

NOW = datetime(2026, 11, 21, 9, 0, tzinfo=UTC)
PAGE_ONE = "Revenue 1,234 million for the year ended 31 December 2024."
PAGE_TWO = "Gross margin was 42 per cent."
BOX = BBox(x0=1.0, y0=1.0, x1=2.0, y1=2.0)


def make_pdf(path: Path, pages: list[str | None]) -> Path:
    pdf = canvas.Canvas(str(path), pagesize=LETTER)
    for body in pages:
        if body is not None:
            pdf.drawString(72, 720, body)
        pdf.showPage()
    pdf.save()
    return path


def manifest_for(path: Path) -> DocumentManifest:
    return ingest_document(
        path,
        licence_class=LicenceClass.PUBLIC,
        retrieved_at=NOW,
        created_by="test",
    )


@pytest.fixture
def pdf(tmp_path: Path) -> Path:
    return make_pdf(tmp_path / "report.pdf", [PAGE_ONE, PAGE_TWO])


@pytest.fixture
def index(pdf: Path) -> DocumentIndex:
    return build_index(pdf, manifest_for(pdf), created_at=NOW)


def test_index_shape(index: DocumentIndex) -> None:
    assert index.page_count == 2
    assert index.unlocated_word_count == 0
    assert index.word_count > 10
    assert [page.page_number for page in index.pages] == [1, 2]
    assert index.page(1).text == PAGE_ONE
    assert index.page(2).text == PAGE_TWO


def test_word_spans_slice_back_to_the_word(index: DocumentIndex) -> None:
    for page in index.pages:
        spans = []
        for word in page.words:
            assert word.located
            assert word.char_start is not None and word.char_end is not None
            slice_ = page.text[word.char_start : word.char_end]
            assert "".join(slice_.split()) == "".join(word.text.split())
            spans.append(word.char_start)
        assert spans == sorted(spans)


def test_bboxes_are_rounded_and_ordered(index: DocumentIndex) -> None:
    for page in index.pages:
        for word in page.words:
            assert word.bbox.x0 == round(word.bbox.x0, 2)
            assert word.bbox.y0 == round(word.bbox.y0, 2)
            assert word.bbox.x1 == round(word.bbox.x1, 2)
            assert word.bbox.y1 == round(word.bbox.y1, 2)
            assert 0 < word.bbox.x0 < word.bbox.x1


def test_words_covering_a_quote(index: DocumentIndex) -> None:
    page = index.page(1)
    start = page.text.index("1,234")
    covered = page.words_covering(start, start + len("1,234"))
    assert covered
    assert covered[0].text == "1,234"
    assert covered[0].char_start == start
    assert covered[0].bbox.x0 < covered[0].bbox.x1


def test_words_covering_rejects_bad_spans(index: DocumentIndex) -> None:
    page = index.page(1)
    with pytest.raises(ValueError):
        page.words_covering(0, 0)
    with pytest.raises(ValueError):
        page.words_covering(0, len(page.text) + 1)
    with pytest.raises(ValueError):
        page.words_covering(-1, 2)


def test_index_survives_json_roundtrip(index: DocumentIndex, tmp_path: Path) -> None:
    path = tmp_path / "index.json"
    save_index(index, path)
    assert load_index(path) == index


def test_tampered_file_is_refused(pdf: Path, tmp_path: Path) -> None:
    manifest = manifest_for(pdf)
    tampered = tmp_path / "tampered.pdf"
    tampered.write_bytes(pdf.read_bytes() + b"\n% altered\n")
    with pytest.raises(IndexIntegrityError, match="sha256"):
        build_index(tampered, manifest)


def test_page_count_mismatch_is_refused(pdf: Path) -> None:
    manifest = manifest_for(pdf)
    wrong = manifest.model_copy(
        update={
            "text_layer": TextLayerStats(
                page_count=3, pages_with_text=2, total_chars=100, threshold_chars=200
            )
        }
    )
    with pytest.raises(IndexIntegrityError, match="pages"):
        build_index(pdf, wrong)


def test_document_index_invariants() -> None:
    sha = hashlib.sha256(b"x").hexdigest()
    page = PageIndex(page_number=2, width=612, height=792, text="abc")
    with pytest.raises(ValidationError, match=r"1\.\.n"):
        DocumentIndex(doc_id=doc_id_for(sha), sha256=sha, pages=(page,), created_at=NOW)

    page_one = PageIndex(page_number=1, width=612, height=792, text="abc")
    with pytest.raises(ValidationError, match="doc_id"):
        DocumentIndex(doc_id=doc_id_for("0" * 64), sha256=sha, pages=(page_one,), created_at=NOW)
    with pytest.raises(ValidationError, match="timezone-aware"):
        DocumentIndex(
            doc_id=doc_id_for(sha), sha256=sha, pages=(page_one,), created_at=datetime(2026, 1, 1)
        )


def test_page_lookup_out_of_range(index: DocumentIndex) -> None:
    with pytest.raises(KeyError):
        index.page(3)


def test_unlocated_words_are_counted_but_not_covering() -> None:
    sha = hashlib.sha256(b"y").hexdigest()
    page = PageIndex(
        page_number=1,
        width=612,
        height=792,
        text="abc def",
        words=(
            WordBox(text="abc", bbox=BOX, char_start=0, char_end=3),
            WordBox(text="ghost", bbox=BOX),
        ),
    )
    index = DocumentIndex(doc_id=doc_id_for(sha), sha256=sha, pages=(page,), created_at=NOW)
    assert index.unlocated_word_count == 1
    assert [word.text for word in page.words_covering(0, 3)] == ["abc"]


def test_word_span_invariants() -> None:
    with pytest.raises(ValidationError, match="both set or both None"):
        WordBox(text="abc", bbox=BOX, char_start=0)
    with pytest.raises(ValidationError, match="char_end"):
        WordBox(text="abc", bbox=BOX, char_start=2, char_end=2)
    with pytest.raises(ValidationError, match="outside"):
        PageIndex(
            page_number=1,
            width=612,
            height=792,
            text="abc",
            words=(WordBox(text="abcd", bbox=BOX, char_start=0, char_end=4),),
        )


def test_cli_index_end_to_end(
    pdf: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(manifest_for(pdf).model_dump_json(), encoding="utf-8")
    out = tmp_path / "report.index.json"

    code = main(["index", str(pdf), "--manifest", str(manifest_path), "--out", str(out)])
    assert code == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["pages"] == 2
    assert summary["unlocated_words"] == 0
    assert summary["out"] == str(out)

    reloaded = load_index(out)
    assert reloaded.page_count == 2
    assert reloaded.sha256 == hashlib.sha256(pdf.read_bytes()).hexdigest()


def test_cli_index_refuses_mismatched_file(
    pdf: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(manifest_for(pdf).model_dump_json(), encoding="utf-8")
    other = make_pdf(tmp_path / "other.pdf", ["Something else entirely."])

    out = tmp_path / "i.json"
    code = main(["index", str(other), "--manifest", str(manifest_path), "--out", str(out)])
    assert code == 2
    assert "sha256" in capsys.readouterr().err
