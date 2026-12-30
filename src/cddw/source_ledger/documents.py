from __future__ import annotations

import hashlib
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from pathlib import Path
from typing import Literal, Self
from uuid import NAMESPACE_URL, UUID, uuid5

import pdfplumber
from pdfplumber.utils.exceptions import PdfminerException
from pydantic import BaseModel, ConfigDict, Field, model_validator

DEFAULT_TEXT_THRESHOLD = 200
_CHUNK = 1024 * 1024
_DOC_NAMESPACE = "cddw:doc:"


class LicenceClass(StrEnum):
    PUBLIC = "public"
    OPEN_GOVERNMENT = "open_government"
    LICENSED_RESTRICTED = "licensed_restricted"
    CLIENT_CONFIDENTIAL = "client_confidential"


V1_ALLOWED_LICENCE_CLASSES = frozenset({LicenceClass.PUBLIC, LicenceClass.OPEN_GOVERNMENT})


class DocumentIngestError(Exception):
    """The document cannot be ingested as supplied."""


class UnsupportedDocumentType(DocumentIngestError):
    """The file type has no ingest path yet."""


class LicenceNotAllowed(DocumentIngestError):
    """The licence class is not permitted in v1."""


class TextLayerStats(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    page_count: int = Field(ge=1)
    pages_with_text: int = Field(ge=0)
    total_chars: int = Field(ge=0)
    threshold_chars: int = Field(ge=1)

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.pages_with_text > self.page_count:
            raise ValueError("pages_with_text cannot exceed page_count")
        if self.pages_with_text > 0 and self.total_chars == 0:
            raise ValueError("text-bearing pages imply total_chars > 0")
        return self

    def coverage(self) -> Decimal:
        return Decimal(self.pages_with_text) / Decimal(self.page_count)


class DocumentManifest(BaseModel):
    """The record every downstream fact points at. doc_id is derived from the content hash."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    doc_id: UUID
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    filename: str = Field(min_length=1)
    media_type: Literal["application/pdf", "text/html"]
    byte_size: int = Field(ge=1)
    text_layer: TextLayerStats | None = None
    language: str | None = Field(default=None, pattern=r"^[a-z]{2}(-[A-Z]{2})?$")
    source_url: str | None = None
    retrieved_at: datetime
    licence_class: LicenceClass
    created_at: datetime
    created_by: str = Field(min_length=1)

    @model_validator(mode="after")
    def _rules(self) -> Self:
        for name in ("retrieved_at", "created_at"):
            value: datetime = getattr(self, name)
            if value.tzinfo is None or value.utcoffset() is None:
                raise ValueError(f"{name} must be timezone-aware")
        if self.source_url is not None and not self.source_url.startswith(("http://", "https://")):
            raise ValueError("source_url must be an http(s) URL")
        if self.media_type == "application/pdf" and self.text_layer is None:
            raise ValueError("a PDF manifest needs its text-layer statistics")
        if self.media_type == "text/html" and self.text_layer is not None:
            raise ValueError("a structured document has no page text layer")
        return self

    @property
    def doc_key(self) -> str:
        return f"{self.sha256[:12]}…{self.filename}"


def hash_file(path: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as handle:
        while chunk := handle.read(_CHUNK):
            digest.update(chunk)
            size += len(chunk)
    if size == 0:
        raise DocumentIngestError(f"{path.name}: empty file")
    return digest.hexdigest(), size


def doc_id_for(sha256: str) -> UUID:
    return uuid5(NAMESPACE_URL, f"{_DOC_NAMESPACE}{sha256}")


def describe_pdf_error(name: str, exc: PdfminerException) -> str:
    detail = str(exc)
    if "Password" in detail or "Encrypt" in detail:
        return f"{name}: encrypted PDFs are not supported"
    return f"{name}: unreadable PDF ({detail})"


def inspect_pdf(path: Path, *, threshold_chars: int = DEFAULT_TEXT_THRESHOLD) -> TextLayerStats:
    try:
        with pdfplumber.open(str(path)) as pdf:
            total_chars = 0
            pages_with_text = 0
            page_count = len(pdf.pages)
            for page in pdf.pages:
                text = page.extract_text() or ""
                chars = len(text.strip())
                total_chars += chars
                if chars >= threshold_chars:
                    pages_with_text += 1
    except PdfminerException as exc:
        raise DocumentIngestError(describe_pdf_error(path.name, exc)) from exc
    if page_count == 0:
        raise DocumentIngestError(f"{path.name}: PDF has no pages")
    return TextLayerStats(
        page_count=page_count,
        pages_with_text=pages_with_text,
        total_chars=total_chars,
        threshold_chars=threshold_chars,
    )


def ingest_document(
    path: Path,
    *,
    licence_class: LicenceClass,
    retrieved_at: datetime,
    created_by: str,
    source_url: str | None = None,
    language: str | None = None,
    threshold_chars: int = DEFAULT_TEXT_THRESHOLD,
    created_at: datetime | None = None,
) -> DocumentManifest:
    if licence_class not in V1_ALLOWED_LICENCE_CLASSES:
        raise LicenceNotAllowed(
            f"{licence_class.value}: v1 accepts public and open-government sources only"
        )
    if not path.is_file():
        raise DocumentIngestError(f"{path}: file not found")
    suffix = path.suffix.lower()
    if suffix not in {".pdf", ".htm", ".html", ".xhtml"}:
        raise UnsupportedDocumentType(
            f"{path.suffix or '(none)'}: only PDFs and iXBRL/HTML documents are supported in v1"
        )

    sha256, byte_size = hash_file(path)
    return DocumentManifest(
        doc_id=doc_id_for(sha256),
        sha256=sha256,
        filename=path.name,
        media_type="text/html" if suffix != ".pdf" else "application/pdf",
        byte_size=byte_size,
        text_layer=None if suffix != ".pdf" else inspect_pdf(path, threshold_chars=threshold_chars),
        language=language,
        source_url=source_url,
        retrieved_at=retrieved_at,
        licence_class=licence_class,
        created_at=created_at or datetime.now().astimezone(),
        created_by=created_by,
    )

# Document metadata extraction with UUID tagging
DOCUMENT_METADATA_FIELDS = ["id", "title", "author", "created", "modified"]
