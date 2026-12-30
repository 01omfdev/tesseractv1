from __future__ import annotations

import json
import re
from collections.abc import Mapping
from datetime import date
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen

from pydantic import BaseModel, ConfigDict, Field

from .sec import SecFetchError, SecFormatError

SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik}.json"
ARCHIVE_BASE = "https://www.sec.gov/Archives/edgar/data/{cik}/{folder}"
DEFAULT_MAX_DOCUMENT_BYTES = 50 * 1024 * 1024
_ACCESSION = re.compile(r"^\d{10}-\d{2}-\d{6}$")
_PRIMARY_FORMS = ("10-K", "10-Q")


class FilingRef(BaseModel):
    """One entry of a filer's recent submissions, as SEC reports it."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    accession: str = Field(pattern=r"^\d{10}-\d{2}-\d{6}$")
    form: str = Field(min_length=1)
    filing_date: date
    report_date: date | None = None
    primary_document: str | None = None
    primary_doc_description: str | None = None
    is_xbrl: bool | None = None
    is_inline_xbrl: bool | None = None

    @property
    def is_pdf(self) -> bool:
        return (self.primary_document or "").casefold().endswith(".pdf")

    def document_url(self, cik: int) -> str:
        if self.primary_document is None:
            raise ValueError(f"{self.accession}: no primary document")
        return filing_document_url(cik, self.accession, self.primary_document)


class Submissions(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    cik: int = Field(ge=1)
    entity_name: str = Field(min_length=1)
    tickers: tuple[str, ...] = ()
    filings: tuple[FilingRef, ...]


class DownloadedDocument(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    url: str = Field(min_length=1)
    media_type: str = Field(min_length=1)
    content: bytes


def _text(payload: Mapping[str, Any], key: str, where: str) -> str:
    raw = payload.get(key)
    if not isinstance(raw, str) or raw.strip() == "":
        raise SecFormatError(f"{where}: missing {key}")
    return raw


def _int(raw: Any, key: str, where: str) -> int:
    if isinstance(raw, bool):
        raise SecFormatError(f"{where}: {key} is not an integer")
    try:
        return int(raw)
    except (TypeError, ValueError) as exc:
        raise SecFormatError(f"{where}: {key} is not an integer") from exc


def _flag(raw: Any, key: str, where: str) -> bool | None:
    if raw is None or raw == "":
        return None
    if isinstance(raw, bool):
        return raw
    if raw in (0, 1):
        return bool(raw)
    raise SecFormatError(f"{where}: {key} is not a boolean: {raw!r}")


def _column(
    recent: Mapping[str, Any], key: str, count: int, where: str, *, required: bool
) -> list[Any]:
    raw = recent.get(key)
    if raw is None:
        if required:
            raise SecFormatError(f"{where}: missing {key}")
        return [None] * count
    if not isinstance(raw, list):
        raise SecFormatError(f"{where}: {key} is not a list")
    if len(raw) != count:
        raise SecFormatError(f"{where}: {key} has {len(raw)} entries, expected {count}")
    return raw


def _filing(index: int, columns: Mapping[str, list[Any]], *, entity_name: str) -> FilingRef:
    where = f"{entity_name} filings[{index}]"
    raw_accession = columns["accessionNumber"][index]
    if not isinstance(raw_accession, str) or not _ACCESSION.fullmatch(raw_accession):
        raise SecFormatError(f"{where}: bad accession {raw_accession!r}")
    raw_date = columns["filingDate"][index]
    try:
        filed = date.fromisoformat(str(raw_date))
    except ValueError as exc:
        raise SecFormatError(f"{where}: filingDate is not an ISO date: {raw_date!r}") from exc
    raw_report = columns["reportDate"][index]
    reported = None
    if raw_report not in (None, ""):
        try:
            reported = date.fromisoformat(str(raw_report))
        except ValueError as exc:
            raise SecFormatError(f"{where}: reportDate is not an ISO date: {raw_report!r}") from exc
    document = columns["primaryDocument"][index]
    data: dict[str, Any] = {
        "accession": raw_accession,
        "form": columns["form"][index],
        "filing_date": filed,
        "report_date": reported,
        "primary_document": document if isinstance(document, str) and document else None,
        "primary_doc_description": columns["primaryDocDescription"][index],
        "is_xbrl": _flag(columns["isXBRL"][index], "isXBRL", where),
        "is_inline_xbrl": _flag(columns["isInlineXBRL"][index], "isInlineXBRL", where),
    }
    try:
        return FilingRef.model_validate(data)
    except ValueError as exc:
        raise SecFormatError(f"{where}: {exc}") from exc


def parse_submissions(payload: Mapping[str, Any]) -> Submissions:
    """Read a submissions payload (the most recent filings; older pages are not fetched)."""
    where = "submissions"
    cik = _int(payload.get("cik"), "cik", where)
    name = payload.get("entityName") or payload.get("name")
    if not isinstance(name, str) or name.strip() == "":
        raise SecFormatError(f"{where}: missing entityName")
    tickers = payload.get("tickers") or []
    if not isinstance(tickers, list) or any(not isinstance(item, str) for item in tickers):
        raise SecFormatError(f"{where}: tickers is not a list of strings")
    filings = payload.get("filings")
    if not isinstance(filings, Mapping) or not isinstance(filings.get("recent"), Mapping):
        raise SecFormatError(f"{where}: missing filings.recent")
    recent = filings["recent"]
    raw_accessions = recent.get("accessionNumber")
    if not isinstance(raw_accessions, list):
        raise SecFormatError(f"{where}: missing accessionNumber")
    count = len(raw_accessions)
    required = ("accessionNumber", "form", "filingDate")
    columns = {
        key: _column(recent, key, count, where, required=key in required)
        for key in (
            "accessionNumber",
            "form",
            "filingDate",
            "reportDate",
            "primaryDocument",
            "primaryDocDescription",
            "isXBRL",
            "isInlineXBRL",
        )
    }
    parsed = tuple(_filing(index, columns, entity_name=name) for index in range(count))
    return Submissions(cik=cik, entity_name=name, tickers=tuple(tickers), filings=parsed)


def load_submissions(path: Path) -> Submissions:
    try:
        raw: Any = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise SecFormatError(f"{path.name}: not JSON ({exc})") from exc
    if not isinstance(raw, Mapping):
        raise SecFormatError(f"{path.name}: expected a JSON object")
    return parse_submissions(raw)


def filings_for_forms(
    submissions: Submissions, forms: tuple[str, ...] = _PRIMARY_FORMS
) -> tuple[FilingRef, ...]:
    wanted = frozenset(forms)
    return tuple(filing for filing in submissions.filings if filing.form in wanted)


def _check_cik(cik: int) -> int:
    if isinstance(cik, bool) or cik < 1:
        raise ValueError("cik must be positive")
    return cik


def filing_archive_url(cik: int, accession: str) -> str:
    _check_cik(cik)
    if not _ACCESSION.fullmatch(accession):
        raise ValueError(f"bad accession {accession!r}")
    return ARCHIVE_BASE.format(cik=cik, folder=accession.replace("-", ""))


def _document_path(document: str) -> str:
    if document.strip() == "":
        raise ValueError("a document name is required")
    if "\\" in document:
        raise ValueError("document names use forward slashes")
    parts = document.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise ValueError(f"unsafe document name {document!r}")
    return "/".join(quote(part, safe="") for part in parts)


def filing_document_url(cik: int, accession: str, document: str) -> str:
    return f"{filing_archive_url(cik, accession)}/{_document_path(document)}"


def _headers(user_agent: str, accept: str) -> dict[str, str]:
    if user_agent.strip() == "":
        raise ValueError("SEC requires a User-Agent naming the caller and a contact address")
    return {"User-Agent": user_agent, "Accept": accept}


def _open(url: str, *, user_agent: str, accept: str, timeout: float, what: str) -> Any:
    request = Request(url, headers=_headers(user_agent, accept))
    try:
        return urlopen(request, timeout=timeout)
    except HTTPError as exc:
        raise SecFetchError(f"{what}: HTTP {exc.code}") from exc
    except OSError as exc:
        raise SecFetchError(f"{what}: {exc}") from exc


def fetch_submissions(cik: int, *, user_agent: str, timeout: float = 30.0) -> Submissions:
    url = SUBMISSIONS_URL.format(cik=f"{_check_cik(cik):010d}")
    with _open(
        url, user_agent=user_agent, accept="application/json", timeout=timeout, what=f"CIK {cik}"
    ) as response:
        body = response.read()
    try:
        payload: Any = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SecFetchError(f"submissions for CIK {cik} is not JSON") from exc
    if not isinstance(payload, Mapping):
        raise SecFormatError(f"submissions for CIK {cik} is not an object")
    return parse_submissions(payload)


def _header(headers: Any, name: str) -> str | None:
    for key, value in headers.items():
        if str(key).lower() == name.lower():
            return str(value)
    return None


def download_filing_document(
    cik: int,
    accession: str,
    document: str,
    *,
    user_agent: str,
    timeout: float = 30.0,
    max_bytes: int = DEFAULT_MAX_DOCUMENT_BYTES,
) -> DownloadedDocument:
    if max_bytes < 1:
        raise ValueError("max_bytes must be positive")
    url = filing_document_url(cik, accession, document)
    with _open(url, user_agent=user_agent, accept="*/*", timeout=timeout, what=url) as response:
        declared = _header(response.headers, "Content-Length")
        if declared is not None:
            try:
                size = int(declared)
            except ValueError:
                size = None
            if size is not None and size > max_bytes:
                raise SecFetchError(f"{url}: {size} bytes exceeds the {max_bytes}-byte limit")
        body: bytes = response.read(max_bytes + 1)
        media_type = _header(response.headers, "Content-Type") or "application/octet-stream"
    if len(body) > max_bytes:
        raise SecFetchError(f"{url}: exceeds the {max_bytes}-byte limit")
    return DownloadedDocument(url=url, media_type=media_type, content=body)

# EDGAR CIK number format validation
CIK_FORMAT_PATTERN = re.compile(r"^CIK\d{10}$")
