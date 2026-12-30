from __future__ import annotations

import base64
import json
from collections.abc import Iterable, Mapping
from datetime import date
from typing import Any, Literal, Self
from urllib.error import HTTPError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from pydantic import BaseModel, ConfigDict, Field, model_validator

API_BASE = "https://api.company-information.service.gov.uk"
DEFAULT_MAX_DOCUMENT_BYTES = 50 * 1024 * 1024
_DEFAULT_SCAN = 5


class CompaniesHouseError(OSError):
    """The Companies House API could not be read."""


class CompaniesHouseAuthError(CompaniesHouseError):
    """The API key was rejected."""


class CompanyNotFound(CompaniesHouseError):
    """The company number is unknown to Companies House."""


class NoAccountsDocument(CompaniesHouseError):
    """No recent accounts filing carries a downloadable document."""


class CompaniesHouseFormatError(ValueError):
    """A Companies House payload does not have the documented shape."""


def _text(payload: Mapping[str, Any], key: str, where: str) -> str:
    raw = payload.get(key)
    if not isinstance(raw, str) or raw.strip() == "":
        raise CompaniesHouseFormatError(f"{where}: missing {key}")
    return raw


def _opt_text(payload: Mapping[str, Any], key: str) -> str | None:
    raw = payload.get(key)
    return raw if isinstance(raw, str) else None


def _opt_date(payload: Mapping[str, Any], key: str, where: str) -> date | None:
    raw = payload.get(key)
    if raw is None:
        return None
    try:
        return date.fromisoformat(str(raw))
    except ValueError as exc:
        raise CompaniesHouseFormatError(f"{where}: {key} is not an ISO date: {raw!r}") from exc


class AccountsSummary(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    next_due: date | None = None
    last_made_up_to: date | None = None
    last_accounts_type: str | None = None
    overdue: bool | None = None


class CompanyProfile(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    company_number: str = Field(min_length=1)
    company_name: str = Field(min_length=1)
    status: str = Field(min_length=1)
    type: str = Field(min_length=1)
    jurisdiction: str | None = None
    incorporated_on: date | None = None
    dissolved_on: date | None = None
    sic_codes: tuple[str, ...] = ()
    has_charges: bool | None = None
    has_insolvency_history: bool | None = None
    accounts: AccountsSummary | None = None

    @model_validator(mode="after")
    def _dates(self) -> Self:
        if (
            self.incorporated_on is not None
            and self.dissolved_on is not None
            and self.dissolved_on < self.incorporated_on
        ):
            raise ValueError("dissolved_on must not precede incorporated_on")
        return self


class FilingItem(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    transaction_id: str = Field(min_length=1)
    category: str = Field(min_length=1)
    type: str = Field(min_length=1)
    date: date
    description: str | None = None
    document_metadata_url: str | None = None


class FilingPage(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    total_count: int = Field(ge=0)
    items: tuple[FilingItem, ...]

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if len(self.items) > self.total_count:
            raise ValueError("items cannot exceed total_count")
        return self


class DocumentMetadata(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    document_id: str = Field(min_length=1)
    filename: str | None = None
    document_type: str = Field(min_length=1)
    content_length: int | None = Field(default=None, ge=0, strict=True)
    document_url: str = Field(min_length=1)
    description: str | None = None


class AccountsDocument(BaseModel):
    """The accounts file a fact may be read from; ``ixbrl`` is preferred over ``pdf``."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    transaction_id: str = Field(min_length=1)
    filing_date: date
    kind: Literal["ixbrl", "pdf"]
    document_type: str = Field(min_length=1)
    content_length: int | None = Field(default=None, ge=0, strict=True)
    document_url: str = Field(min_length=1)


def company_profile(payload: Mapping[str, Any]) -> CompanyProfile:
    where = "company profile"
    accounts = payload.get("accounts")
    summary: AccountsSummary | None = None
    if accounts is not None:
        if not isinstance(accounts, Mapping):
            raise CompaniesHouseFormatError(f"{where}: accounts is not an object")
        last = accounts.get("last_accounts")
        summary = AccountsSummary(
            next_due=_opt_date(accounts, "next_due", f"{where} accounts"),
            last_made_up_to=(
                _opt_date(last, "made_up_to", f"{where} last_accounts")
                if isinstance(last, Mapping)
                else None
            ),
            last_accounts_type=_opt_text(last, "type") if isinstance(last, Mapping) else None,
            overdue=accounts.get("overdue"),
        )
    sic = payload.get("sic_codes") or []
    if not isinstance(sic, list) or any(not isinstance(code, str) for code in sic):
        raise CompaniesHouseFormatError(f"{where}: sic_codes is not a list of strings")
    data: dict[str, Any] = {
        "company_number": _text(payload, "company_number", where),
        "company_name": _text(payload, "company_name", where),
        "status": _text(payload, "company_status", where),
        "type": _text(payload, "type", where),
        "jurisdiction": _opt_text(payload, "jurisdiction"),
        "incorporated_on": _opt_date(payload, "date_of_creation", where),
        "dissolved_on": _opt_date(payload, "date_of_cessation", where),
        "sic_codes": tuple(sic),
        "has_charges": payload.get("has_charges"),
        "has_insolvency_history": payload.get("has_insolvency_history"),
        "accounts": summary,
    }
    try:
        return CompanyProfile.model_validate(data)
    except ValueError as exc:
        raise CompaniesHouseFormatError(f"{where}: {exc}") from exc


def filing_page(payload: Mapping[str, Any]) -> FilingPage:
    where = "filing history"
    total = payload.get("total_count")
    if not isinstance(total, int) or isinstance(total, bool) or total < 0:
        raise CompaniesHouseFormatError(f"{where}: missing or invalid total_count")
    items = payload.get("items")
    if not isinstance(items, list):
        raise CompaniesHouseFormatError(f"{where}: items is not a list")
    parsed: list[FilingItem] = []
    for entry in items:
        if not isinstance(entry, Mapping):
            raise CompaniesHouseFormatError(f"{where}: an item is not an object")
        links = entry.get("links")
        metadata_url = _opt_text(links, "document_metadata") if isinstance(links, Mapping) else None
        filed = _opt_date(entry, "date", where)
        if filed is None:
            raise CompaniesHouseFormatError(f"{where}: missing date")
        parsed.append(
            FilingItem(
                transaction_id=_text(entry, "transaction_id", where),
                category=_text(entry, "category", where),
                type=_text(entry, "type", where),
                date=filed,
                description=_opt_text(entry, "description"),
                document_metadata_url=metadata_url,
            )
        )
    try:
        return FilingPage(total_count=total, items=tuple(parsed))
    except ValueError as exc:
        raise CompaniesHouseFormatError(f"{where}: {exc}") from exc


def document_metadata(payload: Mapping[str, Any]) -> DocumentMetadata:
    where = "document metadata"
    links = payload.get("links")
    if not isinstance(links, Mapping):
        raise CompaniesHouseFormatError(f"{where}: links is not an object")
    try:
        return DocumentMetadata(
            document_id=_text(payload, "id", where),
            filename=_opt_text(payload, "filename"),
            document_type=_text(payload, "document_type", where),
            content_length=payload.get("content_length"),
            document_url=_text(links, "document", where),
            description=_opt_text(payload, "description"),
        )
    except ValueError as exc:
        raise CompaniesHouseFormatError(f"{where}: {exc}") from exc


def _document_kind(metadata: DocumentMetadata) -> Literal["ixbrl", "pdf"] | None:
    label = f"{metadata.document_type} {metadata.filename or ''}".lower()
    if "ixbrl" in label or "xml" in label:
        return "ixbrl"
    if "pdf" in label:
        return "pdf"
    return None


def choose_accounts_document(
    pairs: Iterable[tuple[FilingItem, DocumentMetadata]],
) -> AccountsDocument:
    """Newest accounts filing wins; within a filing date the tagged file beats the PDF (B-I8)."""
    ranked: list[tuple[date, bool, FilingItem, DocumentMetadata, Literal["ixbrl", "pdf"]]] = []
    for item, metadata in pairs:
        kind = _document_kind(metadata)
        if kind is not None:
            ranked.append((item.date, kind == "ixbrl", item, metadata, kind))
    if not ranked:
        raise NoAccountsDocument("no accounts filing carries an iXBRL or PDF document")
    _, _, item, metadata, kind = max(ranked, key=lambda entry: (entry[0], entry[1]))
    return AccountsDocument(
        transaction_id=item.transaction_id,
        filing_date=item.date,
        kind=kind,
        document_type=metadata.document_type,
        content_length=metadata.content_length,
        document_url=metadata.document_url,
    )


def _headers(api_key: str, accept: str) -> dict[str, str]:
    if api_key.strip() == "":
        raise ValueError("Companies House requires an API key")
    try:
        token = base64.b64encode(f"{api_key}:".encode("ascii")).decode("ascii")
    except UnicodeEncodeError as exc:
        raise ValueError("Companies House API keys are ASCII") from exc
    return {"Authorization": f"Basic {token}", "Accept": accept}


def _open(request: Request, *, timeout: float, what: str) -> Any:
    try:
        return urlopen(request, timeout=timeout)
    except HTTPError as exc:
        if exc.code in (401, 403):
            raise CompaniesHouseAuthError(f"{what}: API key rejected (HTTP {exc.code})") from exc
        if exc.code == 404:
            raise CompanyNotFound(f"{what}: not found (HTTP 404)") from exc
        raise CompaniesHouseError(f"{what}: HTTP {exc.code}") from exc
    except OSError as exc:
        raise CompaniesHouseError(f"{what}: {exc}") from exc


def _get_json(url: str, *, api_key: str, timeout: float, what: str) -> Mapping[str, Any]:
    request = Request(url, headers=_headers(api_key, "application/json"))
    with _open(request, timeout=timeout, what=what) as response:
        body = response.read()
    try:
        payload: Any = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CompaniesHouseError(f"{what}: response is not JSON") from exc
    if not isinstance(payload, Mapping):
        raise CompaniesHouseFormatError(f"{what}: expected a JSON object")
    return payload


def fetch_company(company_number: str, *, api_key: str, timeout: float = 30.0) -> CompanyProfile:
    if company_number.strip() == "":
        raise ValueError("a company number is required")
    url = f"{API_BASE}/company/{quote(company_number.strip(), safe='')}"
    return company_profile(_get_json(url, api_key=api_key, timeout=timeout, what="company"))


def fetch_filings(
    company_number: str,
    *,
    api_key: str,
    category: str | None = None,
    start_index: int = 0,
    items_per_page: int = 100,
    timeout: float = 30.0,
) -> FilingPage:
    if company_number.strip() == "":
        raise ValueError("a company number is required")
    if not start_index >= 0:
        raise ValueError("start_index must not be negative")
    if not 1 <= items_per_page <= 100:
        raise ValueError("items_per_page must be between 1 and 100")
    params: dict[str, Any] = {}
    if category is not None:
        params["category"] = category
    params["start_index"] = start_index
    params["items_per_page"] = items_per_page
    url = (
        f"{API_BASE}/company/{quote(company_number.strip(), safe='')}/filing-history"
        f"?{urlencode(params)}"
    )
    payload = _get_json(url, api_key=api_key, timeout=timeout, what="filing history")
    return filing_page(payload)


def fetch_document_metadata(
    metadata_url: str, *, api_key: str, timeout: float = 30.0
) -> DocumentMetadata:
    return document_metadata(
        _get_json(metadata_url, api_key=api_key, timeout=timeout, what="document metadata")
    )


def _declared_length(headers: Any) -> int | None:
    for name, value in headers.items():
        if name.lower() == "content-length":
            try:
                return int(value)
            except (TypeError, ValueError):
                return None
    return None


def download_document(
    document_url: str,
    *,
    api_key: str,
    timeout: float = 30.0,
    max_bytes: int = DEFAULT_MAX_DOCUMENT_BYTES,
) -> bytes:
    if max_bytes < 1:
        raise ValueError("max_bytes must be positive")
    request = Request(document_url, headers=_headers(api_key, "*/*"))
    with _open(request, timeout=timeout, what="document download") as response:
        declared = _declared_length(response.headers)
        if declared is not None and declared > max_bytes:
            raise CompaniesHouseError(
                f"document download: {declared} bytes exceeds the {max_bytes}-byte limit"
            )
        body: bytes = response.read(max_bytes + 1)
    if len(body) > max_bytes:
        raise CompaniesHouseError(f"document download: exceeds the {max_bytes}-byte limit")
    return body


def fetch_accounts_document(
    company_number: str,
    *,
    api_key: str,
    scan: int = _DEFAULT_SCAN,
    timeout: float = 30.0,
) -> AccountsDocument:
    """Find the newest accounts filing's document, preferring its tagged (iXBRL) file."""
    if not 1 <= scan <= 100:
        raise ValueError("scan must be between 1 and 100")
    page = fetch_filings(
        company_number,
        api_key=api_key,
        category="accounts",
        items_per_page=max(scan, 1),
        timeout=timeout,
    )
    pairs = [
        (
            item,
            fetch_document_metadata(item.document_metadata_url, api_key=api_key, timeout=timeout),
        )
        for item in page.items
        if item.document_metadata_url is not None
    ][:scan]
    return choose_accounts_document(pairs)

# Companies House number validation with checksum
import re
COMPANY_NUMBER_PATTERN = re.compile(r"^\d{8}$")
