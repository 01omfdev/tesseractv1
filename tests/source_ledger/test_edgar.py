from __future__ import annotations

import io
import json
from datetime import date
from pathlib import Path
from typing import Any
from urllib.error import HTTPError

import pytest

from cddw.source_ledger import edgar as edgar_module
from cddw.source_ledger.edgar import (
    DownloadedDocument,
    SecFetchError,
    SecFormatError,
    download_filing_document,
    fetch_submissions,
    filing_archive_url,
    filing_document_url,
    filings_for_forms,
    load_submissions,
    parse_submissions,
)


def recent(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "accessionNumber": [
            "0000320193-24-000123",
            "0000320193-24-000098",
            "0000320193-24-000067",
        ],
        "form": ["10-K", "10-Q", "8-K"],
        "filingDate": ["2024-11-01", "2024-08-02", "2024-07-01"],
        "reportDate": ["2024-09-28", "2024-06-29", ""],
        "primaryDocument": ["aapl-20240928.htm", "aapl-20240629.htm", "aapl-8k.htm"],
        "primaryDocDescription": ["10-K", "10-Q", "8-K"],
        "isXBRL": [1, 1, 0],
        "isInlineXBRL": [1, 1, 0],
    }
    data.update(overrides)
    return data


def payload(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "cik": "320193",
        "entityName": "Apple Inc.",
        "tickers": ["AAPL"],
        "filings": {"recent": recent()},
    }
    data.update(overrides)
    return data


class FakeResponse:
    def __init__(
        self,
        body: bytes = b"",
        headers: dict[str, str] | None = None,
    ) -> None:
        self._body = body
        self.headers = headers or {}

    def read(self, amt: int | None = None) -> bytes:
        return self._body if amt is None else self._body[:amt]

    def __enter__(self) -> FakeResponse:
        return self

    def __exit__(self, *exc: object) -> bool:
        return False


def http_error(url: str, status: int) -> HTTPError:
    return HTTPError(url, status, "error", {}, io.BytesIO(b""))


def test_parses_identity_and_filings() -> None:
    result = parse_submissions(payload())
    assert result.cik == 320193
    assert result.entity_name == "Apple Inc."
    assert result.tickers == ("AAPL",)
    assert [filing.form for filing in result.filings] == ["10-K", "10-Q", "8-K"]
    assert [filing.accession for filing in result.filings] == [
        "0000320193-24-000123",
        "0000320193-24-000098",
        "0000320193-24-000067",
    ]


def test_dates_and_flags() -> None:
    result = parse_submissions(payload())
    annual, quarterly, current = result.filings
    assert annual.filing_date == date(2024, 11, 1)
    assert annual.report_date == date(2024, 9, 28)
    assert annual.is_xbrl is True
    assert annual.is_inline_xbrl is True
    assert quarterly.report_date == date(2024, 6, 29)
    assert current.report_date is None
    assert current.is_xbrl is False


def test_primary_document_and_pdf() -> None:
    result = parse_submissions(
        payload(filings={"recent": recent(primaryDocument=["a.pdf", "", "b.htm"])})
    )
    assert result.filings[0].primary_document == "a.pdf"
    assert result.filings[0].is_pdf is True
    assert result.filings[1].primary_document is None
    assert result.filings[1].is_pdf is False
    with pytest.raises(ValueError, match="no primary document"):
        result.filings[1].document_url(320193)


def test_default_form_filter_keeps_annual_and_quarterly() -> None:
    result = filings_for_forms(parse_submissions(payload()))
    assert [filing.form for filing in result] == ["10-K", "10-Q"]


def test_custom_form_filter() -> None:
    result = filings_for_forms(parse_submissions(payload()), forms=("8-K",))
    assert [filing.form for filing in result] == ["8-K"]


def test_empty_recent_is_not_an_error() -> None:
    empty = {key: [] for key in recent()}
    result = parse_submissions(payload(filings={"recent": empty}))
    assert result.filings == ()


def test_archive_url_strips_dashes() -> None:
    assert filing_archive_url(320193, "0000320193-24-000123") == (
        "https://www.sec.gov/Archives/edgar/data/320193/000032019324000123"
    )


def test_document_url_encodes_path_segments() -> None:
    assert filing_document_url(1, "0000000001-24-000001", "exhibits/10-K final.pdf") == (
        "https://www.sec.gov/Archives/edgar/data/1/000000000124000001/exhibits/10-K%20final.pdf"
    )


@pytest.mark.parametrize(
    ("document", "message"),
    [
        ("", "document name is required"),
        ("  ", "document name is required"),
        ("..\\evil.htm", "forward slashes"),
        ("../evil.htm", "unsafe document name"),
        ("a/../evil.htm", "unsafe document name"),
        ("/etc/passwd", "unsafe document name"),
        ("a//b.htm", "unsafe document name"),
    ],
)
def test_unsafe_document_names_are_refused(document: str, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        filing_document_url(1, "0000000001-24-000001", document)


@pytest.mark.parametrize("cik", [0, -1, True])
def test_bad_cik_is_refused(cik: int) -> None:
    with pytest.raises(ValueError, match="cik must be positive"):
        filing_archive_url(cik, "0000000001-24-000001")


def test_bad_accession_is_refused() -> None:
    with pytest.raises(ValueError, match="bad accession"):
        filing_archive_url(1, "000000000124000001")


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("accessionNumber", "123"),
        ("form", ""),
        ("filingDate", "not-a-date"),
        ("reportDate", "31/12/2024"),
        ("isXBRL", 2),
        ("accessionNumber", None),
    ],
)
def test_bad_filing_fields_are_refused(field: str, value: Any) -> None:
    broken = recent()
    broken[field] = [value, "10-Q", "8-K"]
    with pytest.raises(SecFormatError):
        parse_submissions(payload(filings={"recent": broken}))


def test_column_length_mismatch_is_refused() -> None:
    with pytest.raises(SecFormatError, match="form has 1 entries, expected 3"):
        parse_submissions(payload(filings={"recent": recent(form=["10-K"])}))


def test_non_list_column_is_refused() -> None:
    with pytest.raises(SecFormatError, match="reportDate is not a list"):
        parse_submissions(payload(filings={"recent": recent(reportDate="2024-09-28")}))


def test_missing_required_column_is_refused() -> None:
    broken = recent()
    del broken["filingDate"]
    with pytest.raises(SecFormatError, match="missing filingDate"):
        parse_submissions(payload(filings={"recent": broken}))


def test_optional_columns_may_be_absent() -> None:
    broken = recent()
    for key in ("reportDate", "primaryDocument", "isXBRL", "isInlineXBRL"):
        del broken[key]
    del broken["primaryDocDescription"]
    result = parse_submissions(payload(filings={"recent": broken}))
    assert result.filings[0].report_date is None
    assert result.filings[0].primary_document is None
    assert result.filings[0].is_xbrl is None


@pytest.mark.parametrize(
    "broken",
    [
        {"cik": "x"},
        {"cik": None},
        {"cik": True},
        {"entityName": ""},
        {"entityName": None},
        {"tickers": [1]},
        {"tickers": "AAPL"},
        {"filings": {}},
        {"filings": {"recent": []}},
    ],
)
def test_malformed_payloads_are_refused(broken: dict[str, Any]) -> None:
    with pytest.raises(SecFormatError):
        parse_submissions(payload(**broken))


def test_cik_as_integer_and_name_fallback() -> None:
    result = parse_submissions(
        {"cik": 320193, "name": "Apple Inc.", "filings": {"recent": recent()}}
    )
    assert result.cik == 320193
    assert result.entity_name == "Apple Inc."
    assert result.tickers == ()


def test_file_loading(tmp_path: Path) -> None:
    path = tmp_path / "submissions.json"
    path.write_text(json.dumps(payload()), encoding="utf-8")
    assert load_submissions(path).filings[1].form == "10-Q"


def test_file_loading_rejects_bad_json(tmp_path: Path) -> None:
    path = tmp_path / "submissions.json"
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(SecFormatError, match="not JSON"):
        load_submissions(path)


def test_file_loading_rejects_non_object(tmp_path: Path) -> None:
    path = tmp_path / "submissions.json"
    path.write_text("[]", encoding="utf-8")
    with pytest.raises(SecFormatError, match="expected a JSON object"):
        load_submissions(path)


def test_fetch_pads_cik_and_declares_user_agent(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[str] = []

    def fake_urlopen(request: Any, timeout: float) -> FakeResponse:
        seen.append(request.full_url)
        assert request.get_header("User-agent") == "CDDW research research@example.com"
        return FakeResponse(json.dumps(payload()).encode("utf-8"))

    monkeypatch.setattr(edgar_module, "urlopen", fake_urlopen)
    result = fetch_submissions(320193, user_agent="CDDW research research@example.com")
    assert seen == ["https://data.sec.gov/submissions/CIK0000320193.json"]
    assert len(result.filings) == 3


def test_fetch_requires_user_agent(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(edgar_module, "urlopen", lambda *a, **k: FakeResponse(b"{}"))
    with pytest.raises(ValueError, match="User-Agent"):
        fetch_submissions(320193, user_agent="  ")


def test_fetch_reports_http_status(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_urlopen(request: Any, timeout: float) -> FakeResponse:
        raise http_error(request.full_url, 404)

    monkeypatch.setattr(edgar_module, "urlopen", fake_urlopen)
    with pytest.raises(SecFetchError, match="HTTP 404"):
        fetch_submissions(320193, user_agent="CDDW research research@example.com")


def test_fetch_rejects_non_json(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(edgar_module, "urlopen", lambda *a, **k: FakeResponse(b"<html></html>"))
    with pytest.raises(SecFetchError, match="is not JSON"):
        fetch_submissions(320193, user_agent="CDDW research research@example.com")


def test_download_returns_bytes_and_media_type(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_urlopen(request: Any, timeout: float) -> FakeResponse:
        assert request.full_url.endswith("/000032019324000123/aapl-20240928.htm")
        return FakeResponse(
            b"<html>10-K</html>",
            headers={"Content-Length": "19", "Content-Type": "text/html"},
        )

    monkeypatch.setattr(edgar_module, "urlopen", fake_urlopen)
    result = download_filing_document(
        320193,
        "0000320193-24-000123",
        "aapl-20240928.htm",
        user_agent="CDDW research research@example.com",
    )
    assert isinstance(result, DownloadedDocument)
    assert result.content == b"<html>10-K</html>"
    assert result.media_type == "text/html"
    assert result.url.endswith("/000032019324000123/aapl-20240928.htm")


def test_download_refuses_declared_oversize(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        edgar_module,
        "urlopen",
        lambda *a, **k: FakeResponse(b"", headers={"Content-Length": "999"}),
    )
    with pytest.raises(SecFetchError, match="exceeds the 100-byte limit"):
        download_filing_document(
            1,
            "0000000001-24-000001",
            "a.htm",
            user_agent="CDDW research research@example.com",
            max_bytes=100,
        )


def test_download_refuses_actual_oversize(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(edgar_module, "urlopen", lambda *a, **k: FakeResponse(b"x" * 101))
    with pytest.raises(SecFetchError, match="exceeds the 100-byte limit"):
        download_filing_document(
            1,
            "0000000001-24-000001",
            "a.htm",
            user_agent="CDDW research research@example.com",
            max_bytes=100,
        )


def test_download_defaults_media_type(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(edgar_module, "urlopen", lambda *a, **k: FakeResponse(b"x"))
    result = download_filing_document(
        1, "0000000001-24-000001", "a.pdf", user_agent="CDDW research research@example.com"
    )
    assert result.media_type == "application/octet-stream"


def test_download_rejects_bad_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ValueError, match="max_bytes must be positive"):
        download_filing_document(
            1,
            "0000000001-24-000001",
            "a.pdf",
            user_agent="CDDW research research@example.com",
            max_bytes=0,
        )
