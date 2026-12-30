"""PostgreSQL-backed fact store for the source ledger.

The connection URL is read from ``%USERPROFILE%\\.cddw\\pg.url`` and is never
printed. Every statement is parameterised; the row shape mirrors
``migrations/source_ledger/0001_fact_contract.sql``. A row is validated as a
``Fact`` on the way out, so a row edited behind the store's back refuses to load.

The store opens one short-lived connection per operation. A refused trigger or
constraint therefore aborts only its own statement and surfaces as
``PgStoreError`` with the database's message, not a driver traceback.
"""

from __future__ import annotations

import math
import os
from collections.abc import Iterator, Mapping
from contextlib import contextmanager, suppress
from decimal import Decimal
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit
from uuid import UUID

import pg8000.native  # type: ignore[import-untyped]
from pg8000.exceptions import Error as PgError  # type: ignore[import-untyped]
from pydantic import ValidationError

from .contract import PUBLISHED_STATUSES, FactContractError, approve
from .enums import FactStatus
from .models import Fact
from .writer import ImmutableFactError

URL_PATH = Path(os.environ.get("USERPROFILE", str(Path.home()))) / ".cddw" / "pg.url"

_COLUMNS = (
    "fact_id",
    "client_id",
    "engagement_id",
    "entity_id",
    "metric_id",
    "registry_version",
    "period_start",
    "period_end",
    "instant",
    "value",
    "unit",
    "scale",
    "currency",
    "basis",
    "source_doc_id",
    "source_page",
    "source_locator",
    "quote",
    "quote_char_start",
    "quote_char_end",
    "bbox",
    "extraction_method",
    "extractor_version",
    "verified_quote_on_page",
    "verified_bbox_contains",
    "verified_table_reconciles",
    "verified_locator_resolves",
    "confidence",
    "status",
    "supersedes_fact_id",
    "created_at",
    "created_by",
)

_SELECT = f"SELECT {', '.join(_COLUMNS)} FROM fact"
_INSERT = (
    f"INSERT INTO fact ({', '.join(_COLUMNS)}) VALUES "
    f"({', '.join(f':{name}' for name in _COLUMNS)})"
)
_UPDATE_STATUS = "UPDATE fact SET status = :status WHERE fact_id = :fact_id"


class PgStoreError(FactContractError):
    """The store refused or could not read a fact."""

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


def _clean(exc: BaseException) -> str:
    text = " ".join(str(exc).split())
    return text or exc.__class__.__name__


def _read_url() -> str:
    try:
        text = URL_PATH.read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise PgStoreError(f"no readable connection file at {URL_PATH}") from exc
    if not text:
        raise PgStoreError(f"{URL_PATH} is empty")
    return text


def _connection_parameters(url: str) -> dict[str, object]:
    try:
        parsed = urlsplit(url)
        port = parsed.port or 5432
    except ValueError as exc:
        raise PgStoreError("the connection URL is not parseable") from exc
    if parsed.scheme not in {"postgresql", "postgres"}:
        raise PgStoreError("the connection URL must use postgresql://")
    if parsed.query or parsed.fragment:
        raise PgStoreError("the connection URL must not carry query parameters or a fragment")
    user = unquote(parsed.username) if parsed.username else None
    password = unquote(parsed.password) if parsed.password else None
    host = parsed.hostname
    database = unquote(parsed.path.lstrip("/")) if parsed.path else None
    if not user or not host or not database:
        raise PgStoreError("the connection URL needs a user, host and database")
    if not 1 <= port <= 65535:
        raise PgStoreError("the connection URL has an invalid port")
    return {
        "user": user,
        "host": host,
        "port": port,
        "database": database,
        "password": password,
        "timeout": 30,
        "application_name": "cddw-source-ledger",
    }


def _check_serialisable(fact: Fact) -> None:
    if fact.bbox is not None:
        coordinates = (fact.bbox.x0, fact.bbox.y0, fact.bbox.x1, fact.bbox.y1)
        if not all(math.isfinite(value) for value in coordinates):
            raise PgStoreError(f"{fact.fact_id}: bbox coordinates must be finite")
    if fact.confidence is not None:
        quantized = fact.confidence.quantize(Decimal("0.001"))
        if fact.confidence != quantized:
            raise PgStoreError(
                f"{fact.fact_id}: confidence has more than three decimal places; "
                "the fact schema would round it"
            )


def _parameters(fact: Fact) -> dict[str, object]:
    return {
        "fact_id": fact.fact_id,
        "client_id": fact.client_id,
        "engagement_id": fact.engagement_id,
        "entity_id": fact.entity_id,
        "metric_id": fact.metric_id,
        "registry_version": fact.registry_version,
        "period_start": fact.period_start,
        "period_end": fact.period_end,
        "instant": fact.instant,
        "value": fact.value,
        "unit": fact.unit.value,
        "scale": fact.scale,
        "currency": fact.currency,
        "basis": fact.basis.value,
        "source_doc_id": fact.source_doc_id,
        "source_page": fact.source_page,
        "source_locator": fact.source_locator,
        "quote": fact.quote,
        "quote_char_start": fact.quote_char_start,
        "quote_char_end": fact.quote_char_end,
        "bbox": None if fact.bbox is None else fact.bbox.model_dump(),
        "extraction_method": fact.extraction_method.value,
        "extractor_version": fact.extractor_version,
        "verified_quote_on_page": fact.verified_quote_on_page,
        "verified_bbox_contains": fact.verified_bbox_contains,
        "verified_table_reconciles": fact.verified_table_reconciles,
        "verified_locator_resolves": fact.verified_locator_resolves,
        "confidence": fact.confidence,
        "status": fact.status.value,
        "supersedes_fact_id": fact.supersedes_fact_id,
        "created_at": fact.created_at,
        "created_by": fact.created_by,
    }


class PgFactStore:
    """The fact store on the live ``fact`` table; one connection per operation."""

    def __init__(self, url: str | None = None) -> None:
        self._parameters = _connection_parameters(url if url is not None else _read_url())

    @contextmanager
    def _connection(self) -> Iterator[Any]:
        try:
            connection = pg8000.native.Connection(**self._parameters)
        except (PgError, OSError) as exc:
            raise PgStoreError(f"cannot connect to the fact database: {_clean(exc)}") from exc
        try:
            yield connection
        finally:
            with suppress(PgError):
                connection.close()

    def _execute(self, sql: str, **params: object) -> list[dict[str, Any]]:
        with self._connection() as connection:
            try:
                rows = connection.run(sql, **params)
                columns = connection.columns
            except (PgError, OSError) as exc:
                raise PgStoreError(_clean(exc)) from exc
        if not rows:
            return []
        names = [str(column["name"]) for column in columns or ()]
        return [dict(zip(names, row, strict=True)) for row in rows]

    def _fact(self, row: Mapping[str, Any]) -> Fact:
        try:
            return Fact.model_validate(row)
        except ValidationError as exc:
            first = exc.errors()[0]
            location = ".".join(str(part) for part in first["loc"]) or "row"
            raise PgStoreError(
                f"{row.get('fact_id')}: stored row violates the fact contract at "
                f"{location}: {first['msg']}"
            ) from exc

    def get(self, fact_id: UUID) -> Fact | None:
        rows = self._execute(f"{_SELECT} WHERE fact_id = :fact_id", fact_id=fact_id)
        return None if not rows else self._fact(rows[0])

    def all(self) -> tuple[Fact, ...]:
        return tuple(self._fact(row) for row in self._execute(f"{_SELECT} ORDER BY fact_id"))

    def for_engagement(self, engagement_id: UUID) -> tuple[Fact, ...]:
        rows = self._execute(
            f"{_SELECT} WHERE engagement_id = :engagement_id ORDER BY fact_id",
            engagement_id=engagement_id,
        )
        return tuple(self._fact(row) for row in rows)

    def append(self, fact: Fact) -> None:
        _check_serialisable(fact)
        try:
            self._execute(_INSERT, **_parameters(fact))
        except PgStoreError as exc:
            if "duplicate key value violates unique constraint" in exc.detail and (
                "fact_pkey" in exc.detail
            ):
                raise ImmutableFactError(
                    f"{fact.fact_id}: fact already stored; a stored fact is never edited, "
                    "supersede it instead"
                ) from exc
            raise

    def _require(self, fact_id: UUID) -> Fact:
        fact = self.get(fact_id)
        if fact is None:
            raise ImmutableFactError(f"{fact_id}: no such fact")
        return fact

    def _set_status(self, fact_id: UUID, status: FactStatus) -> None:
        self._execute(_UPDATE_STATUS, status=status.value, fact_id=fact_id)

    def mark_approved(self, fact_id: UUID) -> None:
        fact = self._require(fact_id)
        if fact.status is not FactStatus.VERIFIED:
            raise ImmutableFactError(
                f"{fact_id}: cannot approve a {fact.status.value} fact; only verified facts"
            )
        self._set_status(fact_id, approve(fact).status)

    def mark_rejected(self, fact_id: UUID) -> None:
        fact = self._require(fact_id)
        if fact.status is not FactStatus.VERIFIED:
            raise ImmutableFactError(
                f"{fact_id}: cannot reject a {fact.status.value} fact; only verified facts"
            )
        self._set_status(fact_id, FactStatus.REJECTED)

    def supersede(self, prior_id: UUID, successor_id: UUID) -> None:
        prior = self._require(prior_id)
        successor = self._require(successor_id)
        if prior.status not in PUBLISHED_STATUSES:
            raise ImmutableFactError(
                f"{prior_id}: only approved facts can be superseded, not {prior.status.value}"
            )
        if successor.supersedes_fact_id != prior_id:
            raise ImmutableFactError(f"{successor_id} does not supersede {prior_id}")
        self._set_status(prior_id, FactStatus.SUPERSEDED)

# Postgres store with connection pooling
PG_CONNECTION_POOL_SIZE = 5
