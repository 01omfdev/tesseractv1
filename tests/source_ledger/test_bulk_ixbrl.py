from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from cddw.source_ledger import (
    IxbrlBatch,
    IxbrlFormatError,
    parse_ixbrl_archive,
    parse_ixbrl_directory,
    parse_ixbrl_files,
)

GOOD = b"""<?xml version="1.0" encoding="UTF-8"?>
<html xmlns="http://www.w3.org/1999/xhtml"
      xmlns:ix="http://www.xbrl.org/2013/inlineXBRL"
      xmlns:xbrli="http://www.xbrl.org/2003/instance"
      xmlns:iso4217="http://www.xbrl.org/2003/iso4217"
      xmlns:uk-core="http://xbrl.frc.org.uk/cd/2021-01-01/core">
<body>
<ix:header><ix:resources>
<xbrli:context id="c1">
  <xbrli:entity>
    <xbrli:identifier scheme="http://www.companieshouse.gov.uk/">01234567</xbrli:identifier>
  </xbrli:entity>
  <xbrli:period><xbrli:instant>2024-12-31</xbrli:instant></xbrli:period>
</xbrli:context>
<xbrli:unit id="GBP"><xbrli:measure>iso4217:GBP</xbrli:measure></xbrli:unit>
</ix:resources></ix:header>
<p><ix:nonFraction name="uk-core:CashBankOnHand" contextRef="c1" unitRef="GBP">1,000
</ix:nonFraction></p>
</body>
</html>
"""

BROKEN = b"<html>&undefined;</html>"


def write(path: Path, data: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def test_directory_parses_good_files_and_queues_failures(tmp_path: Path) -> None:
    write(tmp_path / "a.xhtml", GOOD)
    write(tmp_path / "b.xhtml", GOOD)
    write(tmp_path / "broken.xhtml", BROKEN)
    write(tmp_path / "notes.txt", BROKEN)

    batch = parse_ixbrl_directory(tmp_path)
    assert [Path(entry.source).name for entry in batch.files] == ["a.xhtml", "b.xhtml"]
    assert [Path(entry.source).name for entry in batch.unparsed] == ["broken.xhtml"]
    assert "well-formed" in batch.unparsed[0].reason
    assert batch.fact_count == 2
    assert all(entry.document.facts[0].value == 1000 for entry in batch.files)


def test_directory_scan_can_recurse(tmp_path: Path) -> None:
    write(tmp_path / "top.xhtml", GOOD)
    write(tmp_path / "nested" / "deep.xhtml", GOOD)
    assert len(parse_ixbrl_directory(tmp_path).files) == 1
    assert len(parse_ixbrl_directory(tmp_path, recursive=True).files) == 2


def test_directory_suffix_filter_is_case_insensitive(tmp_path: Path) -> None:
    write(tmp_path / "one.XHTML", GOOD)
    write(tmp_path / "two.xbrl", GOOD)
    batch = parse_ixbrl_directory(tmp_path, suffixes=(".xhtml",))
    assert [Path(entry.source).name for entry in batch.files] == ["one.XHTML"]
    assert batch.unparsed == ()


def test_directory_refusals(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="not a directory"):
        parse_ixbrl_directory(tmp_path / "missing")
    with pytest.raises(ValueError, match="suffixes"):
        parse_ixbrl_directory(tmp_path, suffixes=())


def test_empty_directory_is_an_empty_batch(tmp_path: Path) -> None:
    assert parse_ixbrl_directory(tmp_path) == IxbrlBatch(files=(), unparsed=())


def test_explicit_files_are_sorted_deduplicated_and_queued(tmp_path: Path) -> None:
    second = write(tmp_path / "b.xhtml", GOOD)
    first = write(tmp_path / "a.xhtml", GOOD)
    batch = parse_ixbrl_files([second, first, second, tmp_path / "absent.xhtml"])
    assert [Path(entry.source).name for entry in batch.files] == ["a.xhtml", "b.xhtml"]
    assert len(batch.unparsed) == 1
    assert batch.unparsed[0].reason == "not a regular file"


def make_archive(path: Path, members: dict[str, bytes]) -> Path:
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in members.items():
            archive.writestr(name, data)
    return path


def test_archive_parses_members_in_order_and_queues_failures(tmp_path: Path) -> None:
    path = make_archive(
        tmp_path / "bulk.zip",
        {
            "z.xhtml": GOOD,
            "a.xhtml": GOOD,
            "broken.xhtml": BROKEN,
            "notes.txt": BROKEN,
        },
    )
    batch = parse_ixbrl_archive(path)
    assert [entry.source for entry in batch.files] == ["bulk.zip!a.xhtml", "bulk.zip!z.xhtml"]
    assert [entry.source for entry in batch.unparsed] == ["bulk.zip!broken.xhtml"]
    assert "well-formed" in batch.unparsed[0].reason


def test_archive_refuses_an_oversized_member(tmp_path: Path) -> None:
    path = make_archive(tmp_path / "bulk.zip", {"big.xhtml": GOOD})
    batch = parse_ixbrl_archive(path, max_member_bytes=100)
    assert batch.files == ()
    assert "over the 100-byte limit" in batch.unparsed[0].reason


def test_empty_archive_is_an_empty_batch(tmp_path: Path) -> None:
    path = make_archive(tmp_path / "empty.zip", {})
    assert parse_ixbrl_archive(path) == IxbrlBatch(files=(), unparsed=())


def test_bad_archives_are_refused(tmp_path: Path) -> None:
    not_a_zip = write(tmp_path / "fake.zip", b"not a zip")
    with pytest.raises(IxbrlFormatError, match="zip archive"):
        parse_ixbrl_archive(not_a_zip)
    with pytest.raises(IxbrlFormatError, match="zip archive"):
        parse_ixbrl_archive(tmp_path / "missing.zip")
    with pytest.raises(ValueError, match="max_member_bytes"):
        parse_ixbrl_archive(not_a_zip, max_member_bytes=0)
    with pytest.raises(ValueError, match="suffixes"):
        parse_ixbrl_archive(not_a_zip, suffixes=())
