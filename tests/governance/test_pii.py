"""P5-12 — synthetic-only checks for the deterministic scanner.

Every value here is fabricated. The one real artefact test reads the P4-19
one-page workbook and skips with a reason when it is absent.
"""

from __future__ import annotations

from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from openpyxl import Workbook

from cddw.governance.pii import (
    PiiBlocked,
    PiiFormatError,
    PiiKind,
    assert_clean,
    scan_artefact,
    scan_text,
)

ROOT = Path(__file__).resolve().parents[2]
ONE_PAGE = ROOT / "eval" / "reports" / "intuit-one-page.xlsx"


def _email_workbook(path: Path) -> Path:
    workbook = Workbook()
    visible = workbook.active
    visible.title = "Visible"
    visible["A1"] = "write to alice@example.com today"
    hidden = workbook.create_sheet("Hidden")
    hidden["B2"] = "owner bob@example.com"
    hidden.sheet_state = "hidden"
    workbook.save(path)
    workbook.close()
    return path


def _hidden_only_workbook(path: Path) -> Path:
    workbook = Workbook()
    visible = workbook.active
    visible.title = "Visible"
    visible["A1"] = "no contact here"
    hidden = workbook.create_sheet("Hidden")
    hidden["C3"] = "carol@example.com"
    hidden.sheet_state = "hidden"
    workbook.save(path)
    workbook.close()
    return path


def _shared_string_workbook(path: Path) -> Path:
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" '
        'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        '<Override PartName="/xl/sharedStrings.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"'
        "/></Types>"
    )
    package_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="xl/workbook.xml"/></Relationships>'
    )
    workbook = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        '<sheets><sheet name="Visible" sheetId="1" r:id="rId1"/></sheets></workbook>'
    )
    workbook_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
        'Target="worksheets/sheet1.xml"/>'
        '<Relationship Id="rId2" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/sharedStrings" '
        'Target="sharedStrings.xml"/></Relationships>'
    )
    sheet = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<sheetData><row r="1">'
        '<c r="A1" t="inlineStr"><is><t>write to alice@example.com</t></is></c>'
        '<c r="B1" t="s"><v>0</v></c>'
        "</row></sheetData></worksheet>"
    )
    shared = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'count="1" uniqueCount="1"><si><t>owner bob@example.com</t></si></sst>'
    )
    with ZipFile(path, "w", ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", content_types)
        archive.writestr("_rels/.rels", package_rels)
        archive.writestr("xl/workbook.xml", workbook)
        archive.writestr("xl/_rels/workbook.xml.rels", workbook_rels)
        archive.writestr("xl/worksheets/sheet1.xml", sheet)
        archive.writestr("xl/sharedStrings.xml", shared)
    return path


def test_an_email_in_a_cell_is_found_through_the_shared_string_table(tmp_path: Path) -> None:
    path = _shared_string_workbook(tmp_path / "report.xlsx")

    with ZipFile(path) as archive:
        assert "xl/sharedStrings.xml" in archive.namelist()
        assert b"bob@example.com" in archive.read("xl/sharedStrings.xml")

    findings = scan_artefact(path)

    assert [(finding.kind, finding.location) for finding in findings] == [
        (PiiKind.EMAIL, "Visible!A1"),
        (PiiKind.EMAIL, "Visible!B1"),
    ]


def test_a_hidden_sheet_is_scanned(tmp_path: Path) -> None:
    path = _hidden_only_workbook(tmp_path / "hidden.xlsx")

    findings = scan_artefact(path)

    assert [(finding.kind, finding.location) for finding in findings] == [
        (PiiKind.EMAIL, "Hidden!C3")
    ]


def test_a_luhn_valid_card_is_found_and_one_changed_digit_is_not() -> None:
    found = scan_text("card 4111 1111 1111 1111", location="line 1")
    changed = scan_text("card 4111 1111 1111 1112", location="line 1")

    assert [(finding.kind, finding.excerpt) for finding in found] == [
        (PiiKind.CARD, "4111 1111 1111 1111")
    ]
    assert changed == ()


def test_a_valid_iban_is_found_and_a_bad_checksum_is_not() -> None:
    found = scan_text("pay GB82WEST12345698765432", location="line 1")
    changed = scan_text("pay GB83WEST12345698765432", location="line 1")

    assert [(finding.kind, finding.excerpt) for finding in found] == [
        (PiiKind.IBAN, "GB82WEST12345698765432")
    ]
    assert changed == ()


def test_ssn_and_national_insurance_are_found_and_amounts_and_dates_are_not() -> None:
    text = (
        "ssn 123-45-6789, 666-12-3456 and 900-12-3456; "
        "ni AB123456C and BG123456C; amount 1,234,567,890 on 2026-11-22"
    )

    findings = scan_text(text, location="line 4")

    assert [(finding.kind, finding.excerpt) for finding in findings] == [
        (PiiKind.SSN, "123-45-6789"),
        (PiiKind.NATIONAL_INSURANCE, "AB123456C"),
    ]


def test_a_phone_needs_ten_to_fifteen_digits_and_a_separator() -> None:
    found = scan_text("call +1 (415) 555-2671", location="line 1")
    bare = scan_text("call 1234567890", location="line 1")
    amount = scan_text("total 1,234,567,890", location="line 1")
    date = scan_text("retrieved 2026-11-22", location="line 1")

    assert [(finding.kind, finding.excerpt) for finding in found] == [
        (PiiKind.PHONE, "+1 (415) 555-2671")
    ]
    assert bare == ()
    assert amount == ()
    assert date == ()


def test_a_period_span_is_not_a_phone() -> None:
    assert scan_text("locator ixbrl:us-gaap:Revenue|d-2025-08-01-2026-07-31", location="s") == ()


def test_an_all_zero_uuid_is_not_a_phone() -> None:
    assert scan_text("00000000-0000-0000-0000-000000000000", location="line 1") == ()


def test_a_uuid_whose_prefix_passes_luhn_is_not_a_card() -> None:
    uuid = "41111111-1111-1111-1111-111111111111"

    assert scan_text(uuid, location="_Source_Ledger!A7") == ()


def test_a_luhn_valid_number_beside_a_uuid_is_still_a_card() -> None:
    found = scan_text(
        "fact 41111111-1111-1111-1111-111111111111, card 4111 1111 1111 1111",
        location="s",
    )

    assert [finding.kind for finding in found] == [PiiKind.CARD]


def test_a_cik_and_accession_prefix_is_not_a_card() -> None:
    line = (
        "gaap:OperatingIncomeLoss|ded445f0-3327-53d8-818e-7d012f454492][Source:CIK0000896878-0000"
    )

    assert scan_text(line, location="line 241") == ()


def test_a_jsonl_action_log_is_scanned_line_by_line(tmp_path: Path) -> None:
    path = tmp_path / "actions.jsonl"
    path.write_text(
        '{"action": "approve", "actor": "reviewer", "comment": null}\n'
        '{"action": "reject", "actor": "reviewer", "comment": "mail alice@example.com"}\n',
        encoding="utf-8",
    )

    findings = scan_artefact(path)

    assert [(finding.kind, finding.location) for finding in findings] == [(PiiKind.EMAIL, "line 2")]


def test_a_refused_artefact_fails_the_scan_summary() -> None:
    import importlib.util

    script = ROOT / "scripts" / "p5_pii_scan.py"
    spec = importlib.util.spec_from_file_location("p5_pii_scan_summary_for_tests", script)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    assert module._summary(2, 1, 1, 0)[-1] == "result=failed"
    assert module._summary(2, 2, 0, 0)[-1] == "result=passed"
    assert module._summary(2, 2, 0, 1)[-1] == "result=failed"


def test_an_unknown_extension_is_refused_by_name(tmp_path: Path) -> None:
    path = tmp_path / "report.pdf"
    path.write_bytes(b"%PDF-1.7\n")

    with pytest.raises(PiiFormatError, match=r"\.pdf"):
        scan_artefact(path)


def test_an_exact_allowlisted_string_is_suppressed_and_a_near_miss_is_not() -> None:
    text = "write to alice@example.com or alice@example.co.uk"

    findings = scan_text(text, location="line 1", allow=("alice@example.com",))

    assert [finding.excerpt for finding in findings] == ["alice@example.co.uk"]


def test_the_excerpt_is_truncated_to_forty_characters() -> None:
    address = "a" * 30 + "@example.com"

    findings = scan_text(address, location="line 1")

    assert len(findings) == 1
    assert findings[0].excerpt == address[:40]
    assert len(findings[0].excerpt) == 40


def test_a_text_file_is_scanned_line_by_line(tmp_path: Path) -> None:
    path = tmp_path / "notes.txt"
    path.write_text("clean line\nmail alice@example.com\n", encoding="utf-8")

    findings = scan_artefact(path)

    assert [(finding.kind, finding.location) for finding in findings] == [(PiiKind.EMAIL, "line 2")]


def test_ooxml_text_nodes_are_scanned(tmp_path: Path) -> None:
    path = tmp_path / "annex.docx"
    xml = (
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        "<w:body><w:p><w:r><w:t>contact carol@example.com</w:t></w:r></w:p></w:body>"
        "</w:document>"
    )
    with ZipFile(path, "w") as archive:
        archive.writestr("word/document.xml", xml)

    findings = scan_artefact(path)

    assert [(finding.kind, finding.location) for finding in findings] == [
        (PiiKind.EMAIL, "word/document.xml#t0")
    ]


def test_assert_clean_raises_with_the_findings_and_accepts_an_allowlist(tmp_path: Path) -> None:
    path = tmp_path / "contact.txt"
    path.write_text("mail alice@example.com\n", encoding="utf-8")

    with pytest.raises(PiiBlocked) as caught:
        assert_clean(path)

    assert [finding.kind for finding in caught.value.findings] == [PiiKind.EMAIL]
    assert caught.value.path == path
    assert_clean(path, allow=("alice@example.com",))


def test_the_one_page_workbook_scans_and_is_clean() -> None:
    if not ONE_PAGE.is_file():
        pytest.skip(f"{ONE_PAGE} is absent; the real-artefact check is not evidence today")

    findings = scan_artefact(ONE_PAGE)

    assert findings == ()
