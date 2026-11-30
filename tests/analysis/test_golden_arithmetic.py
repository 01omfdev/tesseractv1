from __future__ import annotations

import copy
import json
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from cddw.analysis.calc import (
    Quantity,
    cagr,
    difference,
    percent_change,
    proportion,
    share,
    sum_quantities,
)
from cddw.analysis.tolerance import within_tolerance
from cddw.source_ledger import Unit

SUITE_PATH = Path(__file__).resolve().parents[2] / "eval" / "analysis" / "arithmetic.json"
SUITE: dict[str, Any] = json.loads(SUITE_PATH.read_text(encoding="utf-8"))
CASES: list[dict[str, Any]] = SUITE["cases"]


def _decimal(payload: object) -> Decimal:
    if not isinstance(payload, str):
        raise TypeError("golden values must be decimal strings, never JSON numbers")
    return Decimal(payload)


def _quantity(payload: dict[str, Any]) -> Quantity:
    currency = payload.get("currency")
    return Quantity(
        value=_decimal(payload["value"]),
        unit=Unit(payload["unit"]),
        currency=currency if isinstance(currency, str) else None,
    )


def _run(case: dict[str, Any]) -> Quantity | bool:
    operation = case["operation"]
    inputs = case["inputs"]
    if operation == "sum":
        return sum_quantities([_quantity(item) for item in inputs["values"]])
    if operation == "difference":
        return difference(_quantity(inputs["minuend"]), _quantity(inputs["subtrahend"]))
    if operation == "proportion":
        return proportion(_quantity(inputs["base"]), _decimal(inputs["ratio"]))
    if operation == "share":
        return share(_quantity(inputs["numerator"]), _quantity(inputs["denominator"]))
    if operation == "percent_change":
        return percent_change(_quantity(inputs["start"]), _quantity(inputs["end"]))
    if operation == "cagr":
        return cagr(
            _quantity(inputs["start"]),
            _quantity(inputs["end"]),
            _decimal(inputs["periods"]),
        )
    if operation == "within_tolerance":
        return within_tolerance(
            _decimal(inputs["left"]),
            _decimal(inputs["right"]),
            _decimal(inputs["tolerance_pct"]),
        )
    raise ValueError(f"unknown operation {operation!r}")


def _check(case: dict[str, Any]) -> None:
    actual = _run(case)
    expected = case["expected"]
    if "passed" in expected:
        assert isinstance(actual, bool)
        assert actual is expected["passed"]
        return
    assert isinstance(actual, Quantity)
    assert actual.unit.value == expected["unit"]
    assert actual.currency == expected.get("currency")
    tolerance = _decimal(case.get("tolerance", "0"))
    assert abs(actual.value - Decimal(expected["value"])) <= tolerance, (
        f"{case['case_id']}: {actual.value} != {expected['value']}"
    )


def _numbers(payload: object) -> list[float]:
    if isinstance(payload, float):
        return [payload]
    if isinstance(payload, dict):
        return [number for value in payload.values() for number in _numbers(value)]
    if isinstance(payload, list):
        return [number for value in payload for number in _numbers(value)]
    return []


def test_suite_holds_thirty_unique_cases() -> None:
    assert SUITE["suite"] == "p2-golden-arithmetic"
    assert len(CASES) == 30
    ids = [case["case_id"] for case in CASES]
    assert len(set(ids)) == 30


def test_no_value_is_a_binary_float() -> None:
    assert _numbers(SUITE) == []


def test_every_case_names_a_requirement() -> None:
    for case in CASES:
        assert isinstance(case["requirement"], str)
        assert case["requirement"].strip() != ""


@pytest.mark.parametrize("case", CASES, ids=[case["case_id"] for case in CASES])
def test_golden_case(case: dict[str, Any]) -> None:
    _check(case)


def test_runner_catches_a_wrong_expected_value() -> None:
    case = copy.deepcopy(CASES[0])
    case["expected"]["value"] = "999"
    with pytest.raises(AssertionError):
        _check(case)


def test_runner_refuses_an_unknown_operation() -> None:
    case = copy.deepcopy(CASES[0])
    case["operation"] = "multiply"
    with pytest.raises(ValueError, match="unknown operation"):
        _check(case)


def test_runner_refuses_a_json_number_as_a_value() -> None:
    case = copy.deepcopy(CASES[0])
    case["inputs"]["values"][0]["value"] = 1.0
    with pytest.raises(TypeError, match="decimal strings"):
        _check(case)


def test_tolerance_cases_return_a_boolean() -> None:
    checks = [case for case in CASES if case["operation"] == "within_tolerance"]
    assert len(checks) == 5
    for case in checks:
        assert isinstance(_run(case), bool)
