from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Self
from urllib.request import Request, urlopen

from pydantic import BaseModel, ConfigDict, Field, model_validator

COMPANY_FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"


class SecFetchError(OSError):
    """The SEC endpoint could not be read."""


class SecFormatError(ValueError):
    """A companyfacts payload does not have the shape SEC documents."""


class SecFact(BaseModel):
    """One XBRL fact as SEC's companyfacts API reports it.

    Values are parsed through ``str`` so no float rounding is added here, but a
    JSON number SEC itself wrote as a float has already been rounded upstream.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    cik: int = Field(ge=1)
    entity_name: str = Field(min_length=1)
    taxonomy: str = Field(min_length=1)
    concept: str = Field(min_length=1)
    label: str | None = None
    unit: str = Field(min_length=1)
    value: Decimal = Field(allow_inf_nan=False)

    period_start: date | None = None
    period_end: date | None = None
    instant: date | None = None

    accession: str = Field(pattern=r"^\d{10}-\d{2}-\d{6}$")
    form: str = Field(min_length=1)
    filed: date
    fy: int | None = Field(default=None, ge=1990)
    fp: str | None = None
    frame: str | None = None

    @model_validator(mode="after")
    def _period(self) -> Self:
        if self.instant is not None:
            if self.period_start is not None or self.period_end is not None:
                raise ValueError("a fact has either an instant or a period, never both")
            return self
        if self.period_start is None or self.period_end is None:
            raise ValueError("a duration fact needs both endpoints")
        if self.period_start > self.period_end:
            raise ValueError("period_start must not be after period_end")
        return self

    @property
    def context_key(self) -> str:
        if self.instant is not None:
            return f"i-{self.instant.isoformat()}"
        return f"d-{self.period_start}-{self.period_end}"

    @property
    def locator(self) -> str:
        """The XBRL locator the fact contract stores as ``source_locator``."""
        return f"{self.taxonomy}:{self.concept}|{self.context_key}|{self.unit}|{self.accession}"


def _date(entry: Mapping[str, Any], key: str, where: str) -> date:
    raw = entry.get(key)
    if raw is None:
        raise SecFormatError(f"{where}: missing {key}")
    try:
        return date.fromisoformat(str(raw))
    except ValueError as exc:
        raise SecFormatError(f"{where}: {key} is not an ISO date: {raw!r}") from exc


def _entry_to_fact(
    *,
    cik: int,
    entity_name: str,
    taxonomy: str,
    concept: str,
    label: str | None,
    unit: str,
    entry: Mapping[str, Any],
) -> SecFact:
    where = f"{taxonomy}:{concept} [{unit}]"
    try:
        value = Decimal(str(entry["val"]))
    except KeyError as exc:
        raise SecFormatError(f"{where}: missing val") from exc
    except InvalidOperation as exc:
        raise SecFormatError(f"{where}: val is not a number: {entry['val']!r}") from exc
    accession = entry.get("accn")
    if accession is None:
        raise SecFormatError(f"{where}: missing accn")
    form = entry.get("form")
    if form is None:
        raise SecFormatError(f"{where}: missing form")
    end = _date(entry, "end", where)
    start_raw = entry.get("start")
    data: dict[str, Any] = {
        "cik": cik,
        "entity_name": entity_name,
        "taxonomy": taxonomy,
        "concept": concept,
        "label": label,
        "unit": unit,
        "value": value,
        "accession": str(accession),
        "form": str(form),
        "filed": _date(entry, "filed", where),
        "fy": entry.get("fy"),
        "fp": entry.get("fp"),
        "frame": entry.get("frame"),
    }
    if start_raw is None:
        data["instant"] = end
    else:
        data["period_start"] = _date(entry, "start", where)
        data["period_end"] = end
    try:
        return SecFact.model_validate(data)
    except ValueError as exc:
        raise SecFormatError(f"{where}: {exc}") from exc


def company_facts(payload: Mapping[str, Any]) -> tuple[SecFact, ...]:
    """Parse a companyfacts payload into facts, ordered by concept and context."""
    try:
        cik = int(payload["cik"])
        entity_name = str(payload["entityName"])
    except KeyError as exc:
        raise SecFormatError(f"payload is missing {exc.args[0]}") from exc
    except (TypeError, ValueError) as exc:
        raise SecFormatError("payload cik is not an integer") from exc
    facts = payload.get("facts")
    if not isinstance(facts, Mapping):
        raise SecFormatError("payload has no facts object")

    parsed: list[SecFact] = []
    for taxonomy, concepts in facts.items():
        if not isinstance(concepts, Mapping):
            raise SecFormatError(f"facts.{taxonomy} is not an object")
        for concept, body in concepts.items():
            if not isinstance(body, Mapping):
                raise SecFormatError(f"facts.{taxonomy}.{concept} is not an object")
            label = body.get("label")
            units = body.get("units")
            if not isinstance(units, Mapping):
                raise SecFormatError(f"facts.{taxonomy}.{concept} has no units object")
            for unit, entries in units.items():
                if not isinstance(entries, list):
                    raise SecFormatError(f"facts.{taxonomy}.{concept}.{unit} is not a list")
                for entry in entries:
                    if not isinstance(entry, Mapping):
                        raise SecFormatError(
                            f"facts.{taxonomy}.{concept}.{unit} contains a non-object"
                        )
                    parsed.append(
                        _entry_to_fact(
                            cik=cik,
                            entity_name=entity_name,
                            taxonomy=str(taxonomy),
                            concept=str(concept),
                            label=None if label is None else str(label),
                            unit=str(unit),
                            entry=entry,
                        )
                    )
    return tuple(
        sorted(
            parsed,
            key=lambda fact: (
                fact.taxonomy,
                fact.concept,
                fact.unit,
                fact.context_key,
                fact.accession,
            ),
        )
    )


def load_company_facts(path: Path) -> tuple[SecFact, ...]:
    try:
        raw: Any = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise SecFormatError(f"{path.name}: not JSON ({exc})") from exc
    if not isinstance(raw, Mapping):
        raise SecFormatError(f"{path.name}: expected a JSON object")
    return company_facts(raw)


def fetch_company_facts(cik: int, *, user_agent: str, timeout: float = 30.0) -> tuple[SecFact, ...]:
    """Fetch one company's facts. SEC requires a declared User-Agent; be gentle (10 req/s)."""
    if not user_agent.strip():
        raise ValueError("SEC requires a User-Agent naming the caller and a contact address")
    if cik < 1:
        raise ValueError("cik must be positive")
    url = COMPANY_FACTS_URL.format(cik=f"{cik:010d}")
    request = Request(url, headers={"User-Agent": user_agent, "Accept": "application/json"})
    try:
        with urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except OSError as exc:
        raise SecFetchError(f"cannot fetch companyfacts for CIK {cik}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise SecFetchError(f"companyfacts for CIK {cik} is not JSON") from exc
    if not isinstance(payload, Mapping):
        raise SecFormatError(f"companyfacts for CIK {cik} is not an object")
    return company_facts(payload)

# Secret detection with regex patterns and entropy scoring
SECRET_DETECTION_ENABLED = True
