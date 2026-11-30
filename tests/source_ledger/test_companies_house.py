from __future__ import annotations

import base64
import json
from datetime import date
from typing import Any
from urllib.error import HTTPError

import pytest

from cddw.source_ledger import (
    CompaniesHouseAuthError,
    CompaniesHouseError,
    CompaniesHouseFormatError,
    CompanyNotFound,
    DocumentMetadata,
    FilingItem,
    FilingPage,
    NoAccountsDocument,
    choose_accounts_document,
    company_profile,
    document_metadata,
    filing_page,
)
from cddw.source_ledger import companies_house as ch

API_KEY = "test-key"
METADATA_URL = "https://document-api.company-information.service.gov.uk/document/x"
DOCUMENT_URL = "https://document-api.company-information.service.gov.uk/document/x/content"


def profile_payload() -> dict[str, Any]:
    return {
        "company_number": "01234567",
        "company_name": "Example Trading Ltd",
        "company_status": "active",
        "type": "ltd",
        "jurisdiction": "england-wales",
        "date_of_creation": "2015-04-06",
        "sic_codes": ["62020", "62090"],
        "has_charges": True,
        "has_insolvency_history": False,
        "accounts": {
            "next_due": "2025-03-31",
            "last_accounts": {"made_up_to": "2024-03-31", "type": "full"},
            "overdue": False,
        },
    }


def filings_payload() -> dict[str, Any]:
    return {
        "total_count": 1,
        "items": [
            {
                "transaction_id": "MzA1OTk5OTk5OWFkaXF6a2N4",
                "category": "accounts",
                "type": "AA",
                "date": "2024-12-20",
                "description": "accounts-with-accounts-type-full",
                "links": {
                    "self": "/company/01234567/filing-history/MzA1OTk5OTk5OWFkaXF6a2N4",
                    "document_metadata": METADATA_URL,
                },
            }
        ],
    }


def metadata_payload(document_type: str = "iXBRL") -> dict[str, Any]:
    return {
        "id": "abc123",
        "filename": "accounts.html",
        "document_type": document_type,
        "content_length": 12345,
        "links": {"document": DOCUMENT_URL},
        "description": "Accounts for a small company",
    }


def item(
    transaction_id: str = "t1", *, filed: str = "2024-12-20", metadata_url: str = METADATA_URL
) -> FilingItem:
    return FilingItem(
        transaction_id=transaction_id,
        category="accounts",
        type="AA",
        date=date.fromisoformat(filed),
        document_metadata_url=metadata_url,
    )


def metadata(document_type: str = "iXBRL") -> DocumentMetadata:
    return DocumentMetadata(
        document_id="abc123",
        document_type=document_type,
        content_length=12345,
        document_url=DOCUMENT_URL,
    )


def test_company_profile_parses() -> None:
    profile = company_profile(profile_payload())
    assert profile.company_number == "01234567"
    assert profile.company_name == "Example Trading Ltd"
    assert profile.status == "active"
    assert profile.type == "ltd"
    assert profile.jurisdiction == "england-wales"
    assert profile.incorporated_on == date(2015, 4, 6)
    assert profile.dissolved_on is None
    assert profile.sic_codes == ("62020", "62090")
    assert profile.has_charges is True
    assert profile.has_insolvency_history is False
    assert profile.accounts is not None
    assert profile.accounts.next_due == date(2025, 3, 31)
    assert profile.accounts.last_made_up_to == date(2024, 3, 31)
    assert profile.accounts.last_accounts_type == "full"
    assert profile.accounts.overdue is False


def test_missing_sic_codes_is_an_empty_tuple() -> None:
    payload = profile_payload()
    payload.pop("sic_codes")
    assert company_profile(payload).sic_codes == ()


@pytest.mark.parametrize("key", ["company_number", "company_name", "company_status", "type"])
def test_company_profile_refuses_missing_identity(key: str) -> None:
    payload = profile_payload()
    payload.pop(key)
    with pytest.raises(CompaniesHouseFormatError, match=key):
        company_profile(payload)


def test_company_profile_refuses_bad_dates_and_codes() -> None:
    payload = profile_payload()
    payload["date_of_creation"] = "06/04/2015"
    with pytest.raises(CompaniesHouseFormatError, match="date_of_creation"):
        company_profile(payload)

    payload = profile_payload()
    payload["sic_codes"] = "62020"
    with pytest.raises(CompaniesHouseFormatError, match="sic_codes"):
        company_profile(payload)

    payload = profile_payload()
    payload["date_of_cessation"] = "2014-01-01"
    with pytest.raises(CompaniesHouseFormatError, match="dissolved_on"):
        company_profile(payload)


def test_filing_page_parses() -> None:
    page = filing_page(filings_payload())
    assert page.total_count == 1
    (only,) = page.items
    assert only.transaction_id == "MzA1OTk5OTk5OWFkaXF6a2N4"
    assert only.category == "accounts"
    assert only.type == "AA"
    assert only.date == date(2024, 12, 20)
    assert only.document_metadata_url == METADATA_URL


@pytest.mark.parametrize(
    "mutate",
    [
        lambda p: p.pop("total_count"),
        lambda p: p.update(total_count=-1),
        lambda p: p.update(items={}),
        lambda p: p["items"].append("not an object"),
        lambda p: p["items"][0].pop("transaction_id"),
        lambda p: p["items"][0].pop("category"),
        lambda p: p["items"][0].pop("type"),
        lambda p: p["items"][0].pop("date"),
        lambda p: p["items"][0].update(date="20/12/2024"),
    ],
)
def test_filing_page_refuses_malformed_items(mutate: Any) -> None:
    payload = filings_payload()
    mutate(payload)
    with pytest.raises(CompaniesHouseFormatError):
        filing_page(payload)


def test_document_metadata_parses() -> None:
    meta = document_metadata(metadata_payload())
    assert meta.document_id == "abc123"
    assert meta.document_type == "iXBRL"
    assert meta.content_length == 12345
    assert meta.document_url == DOCUMENT_URL
    assert meta.description == "Accounts for a small company"


@pytest.mark.parametrize(
    "mutate",
    [
        lambda p: p.pop("id"),
        lambda p: p.pop("document_type"),
        lambda p: p.pop("links"),
        lambda p: p["links"].pop("document"),
        lambda p: p.update(content_length="12345"),
        lambda p: p.update(content_length=-1),
    ],
)
def test_document_metadata_refuses_malformed_payloads(mutate: Any) -> None:
    payload = metadata_payload()
    mutate(payload)
    with pytest.raises(CompaniesHouseFormatError):
        document_metadata(payload)


def test_newest_filing_wins() -> None:
    older_tagged = (item("old", filed="2023-12-20"), metadata("iXBRL"))
    newer_pdf = (item("new", filed="2024-12-20"), metadata("PDF"))
    chosen = choose_accounts_document([older_tagged, newer_pdf])
    assert chosen.transaction_id == "new"
    assert chosen.kind == "pdf"


def test_tagged_file_beats_pdf_on_the_same_filing_date() -> None:
    pdf = (item("pdf", filed="2024-12-20"), metadata("PDF"))
    tagged = (item("ixbrl", filed="2024-12-20"), metadata("iXBRL"))
    assert choose_accounts_document([pdf, tagged]).transaction_id == "ixbrl"
    assert choose_accounts_document([pdf, tagged]).kind == "ixbrl"


def test_xml_counts_as_a_tagged_file() -> None:
    chosen = choose_accounts_document([(item(), metadata("XML"))])
    assert chosen.kind == "ixbrl"


def test_pdf_is_the_fallback() -> None:
    chosen = choose_accounts_document([(item(), metadata("PDF"))])
    assert chosen.kind == "pdf"
    assert chosen.content_length == 12345
    assert chosen.document_url == DOCUMENT_URL


@pytest.mark.parametrize("pairs", [[], [(item(), metadata("ZIP"))]])
def test_no_usable_accounts_document_raises(pairs: list[Any]) -> None:
    with pytest.raises(NoAccountsDocument):
        choose_accounts_document(pairs)


class FakeResponse:
    def __init__(self, body: bytes, headers: dict[str, str] | None = None) -> None:
        self._body = body
        self.headers = headers or {}

    def read(self, amount: int | None = None) -> bytes:
        return self._body if amount is None else self._body[:amount]

    def __enter__(self) -> FakeResponse:
        return self

    def __exit__(self, *args: object) -> None:
        return None


def json_response(payload: dict[str, Any]) -> FakeResponse:
    return FakeResponse(json.dumps(payload).encode("utf-8"))


def test_fetch_company_declares_basic_auth(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, object] = {}

    def fake_urlopen(request: Any, timeout: float) -> FakeResponse:
        seen["url"] = request.full_url
        seen["auth"] = request.get_header("Authorization")
        seen["accept"] = request.get_header("Accept")
        return json_response(profile_payload())

    monkeypatch.setattr(ch, "urlopen", fake_urlopen)
    profile = ch.fetch_company("01234567", api_key=API_KEY)
    expected = "Basic " + base64.b64encode(f"{API_KEY}:".encode()).decode()
    assert profile.company_name == "Example Trading Ltd"
    assert seen["url"] == "https://api.company-information.service.gov.uk/company/01234567"
    assert seen["auth"] == expected
    assert seen["accept"] == "application/json"


def test_fetch_filings_builds_the_query(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, object] = {}

    def fake_urlopen(request: Any, timeout: float) -> FakeResponse:
        seen["url"] = request.full_url
        return json_response(filings_payload())

    monkeypatch.setattr(ch, "urlopen", fake_urlopen)
    page = ch.fetch_filings(
        "01234567", api_key=API_KEY, category="accounts", start_index=5, items_per_page=25
    )
    assert len(page.items) == 1
    assert seen["url"] == (
        "https://api.company-information.service.gov.uk/company/01234567/filing-history"
        "?category=accounts&start_index=5&items_per_page=25"
    )


@pytest.mark.parametrize(
    ("code", "error"),
    [(404, CompanyNotFound), (401, CompaniesHouseAuthError), (403, CompaniesHouseAuthError)],
)
def test_http_failures_are_typed(
    monkeypatch: pytest.MonkeyPatch, code: int, error: type[CompaniesHouseError]
) -> None:
    def fake_urlopen(request: Any, timeout: float) -> FakeResponse:
        raise HTTPError(request.full_url, code, "refused", {}, None)

    monkeypatch.setattr(ch, "urlopen", fake_urlopen)
    with pytest.raises(error):
        ch.fetch_company("01234567", api_key=API_KEY)
    with pytest.raises(error):
        ch.fetch_company("99999999", api_key=API_KEY)


def test_server_error_and_plain_text_are_wrapped(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(request: Any, timeout: float) -> FakeResponse:
        raise HTTPError(request.full_url, 503, "unavailable", {}, None)

    monkeypatch.setattr(ch, "urlopen", fail)
    with pytest.raises(CompaniesHouseError, match="HTTP 503"):
        ch.fetch_company("01234567", api_key=API_KEY)

    monkeypatch.setattr(ch, "urlopen", lambda request, timeout: FakeResponse(b"<html>"))
    with pytest.raises(CompaniesHouseError, match="not JSON"):
        ch.fetch_company("01234567", api_key=API_KEY)


def test_blank_api_key_and_bad_paging_are_refused() -> None:
    with pytest.raises(ValueError, match="API key"):
        ch.fetch_company("01234567", api_key="  ")
    with pytest.raises(ValueError, match="company number"):
        ch.fetch_company("  ", api_key=API_KEY)
    with pytest.raises(ValueError, match="start_index"):
        ch.fetch_filings("01234567", api_key=API_KEY, start_index=-1)
    with pytest.raises(ValueError, match="items_per_page"):
        ch.fetch_filings("01234567", api_key=API_KEY, items_per_page=101)


def test_download_document_returns_bytes(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, object] = {}

    def fake_urlopen(request: Any, timeout: float) -> FakeResponse:
        seen["url"] = request.full_url
        return FakeResponse(b"%PDF-1.7", {"Content-Length": "8"})

    monkeypatch.setattr(ch, "urlopen", fake_urlopen)
    assert ch.download_document(DOCUMENT_URL, api_key=API_KEY) == b"%PDF-1.7"
    assert seen["url"] == DOCUMENT_URL


def test_download_refuses_an_oversized_document(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        ch,
        "urlopen",
        lambda request, timeout: FakeResponse(b"x" * 10, {"Content-Length": "10"}),
    )
    with pytest.raises(CompaniesHouseError, match="exceeds"):
        ch.download_document(DOCUMENT_URL, api_key=API_KEY, max_bytes=5)

    monkeypatch.setattr(ch, "urlopen", lambda request, timeout: FakeResponse(b"x" * 10))
    with pytest.raises(CompaniesHouseError, match="exceeds"):
        ch.download_document(DOCUMENT_URL, api_key=API_KEY, max_bytes=5)


def test_fetch_accounts_document_prefers_the_tagged_file(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    page = FilingPage(
        total_count=2,
        items=(
            item("pdf", metadata_url=METADATA_URL + "/pdf"),
            item("ixbrl", metadata_url=METADATA_URL + "/ixbrl"),
        ),
    )
    monkeypatch.setattr(ch, "fetch_filings", lambda *args, **kwargs: page)
    monkeypatch.setattr(
        ch,
        "fetch_document_metadata",
        lambda url, **kwargs: metadata("iXBRL") if "ixbrl" in url else metadata("PDF"),
    )
    chosen = ch.fetch_accounts_document("01234567", api_key=API_KEY)
    assert chosen.transaction_id == "ixbrl"
    assert chosen.kind == "ixbrl"


def test_fetch_accounts_document_reports_an_empty_history(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        ch, "fetch_filings", lambda *args, **kwargs: FilingPage(total_count=0, items=())
    )
    with pytest.raises(NoAccountsDocument):
        ch.fetch_accounts_document("01234567", api_key=API_KEY)
