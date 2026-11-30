from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from cddw.source_ledger import (
    SecFetchError,
    SecFormatError,
    company_facts,
    load_company_facts,
)
from cddw.source_ledger import sec as sec_module


def payload() -> dict[str, Any]:
    return {
        "cik": 320193,
        "entityName": "Example Holdings Inc.",
        "facts": {
            "us-gaap": {
                "Revenues": {
                    "label": "Revenues",
                    "units": {
                        "USD": [
                            {
                                "start": "2023-10-01",
                                "end": "2024-09-28",
                                "val": 391035000000,
                                "accn": "0000320193-24-000123",
                                "fy": 2024,
                                "fp": "FY",
                                "form": "10-K",
                                "filed": "2024-11-01",
                                "frame": "CY2024",
                            },
                            {
                                "start": "2024-06-30",
                                "end": "2024-09-28",
                                "val": 94930000000,
                                "accn": "0000320193-24-000123",
                                "fy": 2024,
                                "fp": "Q4",
                                "form": "10-K",
                                "filed": "2024-11-01",
                            },
                        ],
                        "EUR": [
                            {
                                "start": "2023-10-01",
                                "end": "2024-09-28",
                                "val": 362000000000,
                                "accn": "0000320193-24-000123",
                                "fy": 2024,
                                "fp": "FY",
                                "form": "10-K",
                                "filed": "2024-11-01",
                            }
                        ],
                    },
                },
                "EarningsPerShareDiluted": {
                    "label": "Earnings per share, diluted",
                    "units": {
                        "USD/shares": [
                            {
                                "start": "2023-10-01",
                                "end": "2024-09-28",
                                "val": 6.13,
                                "accn": "0000320193-24-000123",
                                "fy": 2024,
                                "fp": "FY",
                                "form": "10-K",
                                "filed": "2024-11-01",
                            }
                        ]
                    },
                },
                "CashAndCashEquivalentsAtCarryingValue": {
                    "label": "Cash and cash equivalents",
                    "units": {
                        "USD": [
                            {
                                "end": "2024-09-28",
                                "val": 29943000000,
                                "accn": "0000320193-24-000123",
                                "fy": 2024,
                                "fp": "FY",
                                "form": "10-K",
                                "filed": "2024-11-01",
                                "frame": "CY2024Q4I",
                            }
                        ]
                    },
                },
            },
            "dei": {
                "EntityCommonStockSharesOutstanding": {
                    "label": "Entity common stock, shares outstanding",
                    "units": {
                        "shares": [
                            {
                                "end": "2024-10-18",
                                "val": 15116786000,
                                "accn": "0000320193-24-000124",
                                "fy": 2024,
                                "fp": "FY",
                                "form": "10-K",
                                "filed": "2024-11-01",
                            }
                        ]
                    },
                }
            },
        },
    }


def test_duration_and_instant_shapes() -> None:
    facts = company_facts(payload())
    revenues = [f for f in facts if f.concept == "Revenues" and f.unit == "USD"]
    assert len(revenues) == 2
    full_year = next(f for f in revenues if f.period_start == date(2023, 10, 1))
    assert full_year.period_start == date(2023, 10, 1)
    assert full_year.period_end == date(2024, 9, 28)
    assert full_year.instant is None

    cash = next(f for f in facts if f.concept.startswith("CashAndCash"))
    assert cash.instant == date(2024, 9, 28)
    assert cash.period_start is None and cash.period_end is None


def test_values_are_exact_decimals() -> None:
    facts = company_facts(payload())
    revenue = next(f for f in facts if f.concept == "Revenues" and f.unit == "USD")
    assert revenue.value == Decimal("391035000000")
    assert isinstance(revenue.value, Decimal)
    eps = next(f for f in facts if f.concept == "EarningsPerShareDiluted")
    assert eps.value == Decimal("6.13")


def test_concept_context_unit_and_accession_are_preserved() -> None:
    facts = company_facts(payload())
    revenue = next(f for f in facts if f.concept == "Revenues" and f.unit == "USD")
    assert revenue.taxonomy == "us-gaap"
    assert revenue.accession == "0000320193-24-000123"
    assert revenue.form == "10-K"
    assert revenue.filed == date(2024, 11, 1)
    assert revenue.fy == 2024
    assert revenue.fp == "FY"
    assert revenue.frame == "CY2024"
    assert revenue.entity_name == "Example Holdings Inc."


def test_locator_is_stable_for_durations_and_instants() -> None:
    facts = company_facts(payload())
    revenue = next(f for f in facts if f.concept == "Revenues" and f.unit == "USD")
    assert revenue.locator == ("us-gaap:Revenues|d-2023-10-01-2024-09-28|USD|0000320193-24-000123")
    cash = next(f for f in facts if f.concept.startswith("CashAndCash"))
    assert cash.locator == (
        "us-gaap:CashAndCashEquivalentsAtCarryingValue|i-2024-09-28|USD|0000320193-24-000123"
    )


def test_every_unit_is_kept_separate() -> None:
    facts = company_facts(payload())
    revenue_units = {f.unit for f in facts if f.concept == "Revenues"}
    assert revenue_units == {"USD", "EUR"}


def test_output_order_is_deterministic() -> None:
    first = company_facts(payload())
    second = company_facts(payload())
    assert first == second
    keys = [(f.taxonomy, f.concept, f.unit, f.context_key, f.accession) for f in first]
    assert keys == sorted(keys)


@pytest.mark.parametrize(
    "mutate",
    [
        lambda p: p["facts"]["us-gaap"]["Revenues"]["units"]["USD"][0].pop("accn"),
        lambda p: p["facts"]["us-gaap"]["Revenues"]["units"]["USD"][0].pop("form"),
        lambda p: p["facts"]["us-gaap"]["Revenues"]["units"]["USD"][0].pop("filed"),
        lambda p: p["facts"]["us-gaap"]["Revenues"]["units"]["USD"][0].pop("val"),
    ],
)
def test_missing_required_entry_fields_are_refused(mutate: Any) -> None:
    broken = payload()
    mutate(broken)
    with pytest.raises(SecFormatError):
        company_facts(broken)


def test_bad_dates_and_values_are_refused() -> None:
    broken = payload()
    broken["facts"]["us-gaap"]["Revenues"]["units"]["USD"][0]["end"] = "28-09-2024"
    with pytest.raises(SecFormatError, match="end is not an ISO date"):
        company_facts(broken)

    broken = payload()
    broken["facts"]["us-gaap"]["Revenues"]["units"]["USD"][0]["val"] = "n/a"
    with pytest.raises(SecFormatError, match="val is not a number"):
        company_facts(broken)

    broken = payload()
    entry = broken["facts"]["us-gaap"]["Revenues"]["units"]["USD"][0]
    entry["start"], entry["end"] = "2024-09-28", "2023-10-01"
    with pytest.raises(SecFormatError, match="after period_end"):
        company_facts(broken)


def test_payload_without_facts_is_refused() -> None:
    with pytest.raises(SecFormatError, match="no facts object"):
        company_facts({"cik": 1, "entityName": "X"})


def test_load_company_facts_from_a_file(tmp_path: Path) -> None:
    path = tmp_path / "companyfacts.json"
    path.write_text(json.dumps(payload()), encoding="utf-8")
    assert load_company_facts(path) == company_facts(payload())

    bad = tmp_path / "bad.json"
    bad.write_text("[1, 2]", encoding="utf-8")
    with pytest.raises(SecFormatError, match="expected a JSON object"):
        load_company_facts(bad)


class FakeResponse:
    def __init__(self, body: bytes) -> None:
        self._body = body

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> FakeResponse:
        return self

    def __exit__(self, *args: object) -> None:
        return None


def test_fetch_pads_the_cik_and_declares_the_user_agent(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, object] = {}

    def fake_urlopen(request: Any, timeout: float) -> FakeResponse:
        seen["url"] = request.full_url
        seen["user_agent"] = request.get_header("User-agent")
        seen["timeout"] = timeout
        return FakeResponse(json.dumps(payload()).encode("utf-8"))

    monkeypatch.setattr(sec_module, "urlopen", fake_urlopen)
    facts = sec_module.fetch_company_facts(320193, user_agent="Diligence demo ops@example.com")
    assert len(facts) == 6
    assert seen["url"] == "https://data.sec.gov/api/xbrl/companyfacts/CIK0000320193.json"
    assert seen["user_agent"] == "Diligence demo ops@example.com"
    assert seen["timeout"] == 30.0


def test_fetch_refuses_an_empty_user_agent() -> None:
    with pytest.raises(ValueError, match="User-Agent"):
        sec_module.fetch_company_facts(1, user_agent="   ")


def test_fetch_wraps_network_failures(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(request: Any, timeout: float) -> FakeResponse:
        raise OSError("connection refused")

    monkeypatch.setattr(sec_module, "urlopen", fail)
    with pytest.raises(SecFetchError, match="connection refused"):
        sec_module.fetch_company_facts(1, user_agent="Diligence demo ops@example.com")
