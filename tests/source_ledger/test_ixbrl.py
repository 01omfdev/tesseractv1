from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from cddw.source_ledger import IxbrlFormatError, load_ixbrl, parse_ixbrl

SAMPLE = b"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.0 Transitional//EN"
  "http://www.w3.org/TR/xhtml1/DTD/xhtml1-transitional.dtd">
<html xmlns="http://www.w3.org/1999/xhtml"
      xmlns:ix="http://www.xbrl.org/2013/inlineXBRL"
      xmlns:xbrli="http://www.xbrl.org/2003/instance"
      xmlns:xbrldi="http://xbrl.org/2006/xbrldi"
      xmlns:iso4217="http://www.xbrl.org/2003/iso4217"
      xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
      xmlns:uk-core="http://xbrl.frc.org.uk/cd/2021-01-01/core">
<head><title>Accounts</title></head>
<body>
<ix:header>
<ix:resources>
<xbrli:context id="c-2024">
  <xbrli:entity>
    <xbrli:identifier scheme="http://www.companieshouse.gov.uk/">01234567</xbrli:identifier>
  </xbrli:entity>
  <xbrli:period>
    <xbrli:startDate>2024-01-01</xbrli:startDate>
    <xbrli:endDate>2024-12-31</xbrli:endDate>
  </xbrli:period>
</xbrli:context>
<xbrli:context id="c-instant">
  <xbrli:entity>
    <xbrli:identifier scheme="http://www.companieshouse.gov.uk/">01234567</xbrli:identifier>
  </xbrli:entity>
  <xbrli:period>
    <xbrli:instant>2024-12-31</xbrli:instant>
  </xbrli:period>
</xbrli:context>
<xbrli:context id="c-dim">
  <xbrli:entity>
    <xbrli:identifier scheme="http://www.companieshouse.gov.uk/">01234567</xbrli:identifier>
  </xbrli:entity>
  <xbrli:period>
    <xbrli:startDate>2024-01-01</xbrli:startDate>
    <xbrli:endDate>2024-12-31</xbrli:endDate>
  </xbrli:period>
  <xbrli:scenario>
    <xbrldi:explicitMember dimension="uk-core:Segment">uk-core:Retail</xbrldi:explicitMember>
  </xbrli:scenario>
</xbrli:context>
<xbrli:unit id="GBP"><xbrli:measure>iso4217:GBP</xbrli:measure></xbrli:unit>
<xbrli:unit id="pure"><xbrli:measure>xbrli:pure</xbrli:measure></xbrli:unit>
<xbrli:unit id="per-share">
  <xbrli:divide>
    <xbrli:unitNumerator><xbrli:measure>iso4217:GBP</xbrli:measure></xbrli:unitNumerator>
    <xbrli:unitDenominator><xbrli:measure>xbrli:shares</xbrli:measure></xbrli:unitDenominator>
  </xbrli:divide>
</xbrli:unit>
</ix:resources>
</ix:header>
<p>Turnover <ix:nonFraction name="uk-core:TurnoverRevenue" contextRef="c-2024" unitRef="GBP"
  decimals="-3" scale="6" format="ixt:numdotdecimal">1,234</ix:nonFraction></p>
<p>Cash <ix:nonFraction name="uk-core:CashBankOnHand" contextRef="c-instant"
  unitRef="GBP">&pound;2&nbsp;500</ix:nonFraction></p>
<p>Loss <ix:nonFraction name="uk-core:ProfitLoss" contextRef="c-2024" unitRef="GBP"
  sign="-">250</ix:nonFraction></p>
<p>EPS <ix:nonFraction name="uk-core:EarningsPerShare" contextRef="c-2024"
  unitRef="per-share">0.51</ix:nonFraction></p>
<p>Employees <ix:nonFraction name="uk-core:AverageNumberEmployees" contextRef="c-2024"
  unitRef="pure">12</ix:nonFraction></p>
<p>Retail <ix:nonFraction name="uk-core:TurnoverRevenue" contextRef="c-dim"
  unitRef="GBP">100</ix:nonFraction></p>
<p>Name <ix:nonNumeric name="uk-core:EntityName" contextRef="c-2024">Example Ltd</ix:nonNumeric></p>
<ix:hidden>
<ix:nonFraction name="uk-core:TurnoverRevenue" contextRef="c-2024" unitRef="GBP"
  decimals="-3" scale="6">1,234</ix:nonFraction>
<ix:nonFraction name="uk-core:CashBankOnHand" contextRef="c-instant" unitRef="GBP"
  xsi:nil="true"/>
</ix:hidden>
</body>
</html>
"""


def fact(concept: str):
    document = parse_ixbrl(SAMPLE)
    matches = [item for item in document.facts if item.concept == concept]
    assert matches, concept
    return matches[0]


def test_parses_numeric_facts_in_base_units() -> None:
    document = parse_ixbrl(SAMPLE)
    assert len(document.facts) == 6
    turnover = fact("uk-core:TurnoverRevenue")
    assert turnover.value == Decimal("1234000000")
    assert turnover.scale == 6
    assert turnover.decimals == "-3"
    assert turnover.unit == "GBP"
    assert turnover.period_start == date(2024, 1, 1)
    assert turnover.period_end == date(2024, 12, 31)
    assert turnover.instant is None
    assert turnover.entity_identifier == "01234567"
    assert document.entity_identifiers == ("01234567",)


def test_instant_fact_and_number_shapes() -> None:
    cash = fact("uk-core:CashBankOnHand")
    assert cash.value == Decimal("2500")
    assert cash.instant == date(2024, 12, 31)
    assert cash.period_start is None and cash.period_end is None
    assert fact("uk-core:ProfitLoss").value == Decimal("-250")
    assert fact("uk-core:EarningsPerShare").unit == "GBP/shares"
    assert fact("uk-core:EarningsPerShare").value == Decimal("0.51")
    assert fact("uk-core:AverageNumberEmployees").unit == "pure"


def test_dimensions_shape_the_context_and_locator() -> None:
    retail = next(item for item in parse_ixbrl(SAMPLE).facts if item.dimensions)
    assert retail.dimensions == (("uk-core:Segment", "uk-core:Retail"),)
    assert retail.context_key.endswith("|uk-core:Segment=uk-core:Retail")
    assert retail.locator.endswith("|uk-core:Segment=uk-core:Retail|GBP|1")


def test_skipped_fact_counts_are_reported() -> None:
    document = parse_ixbrl(SAMPLE)
    assert document.non_numeric_count == 1
    assert document.duplicate_count == 1
    assert document.nil_count == 1


def test_locator_is_deterministic_and_resolves() -> None:
    document = parse_ixbrl(SAMPLE)
    turnover = fact("uk-core:TurnoverRevenue")
    assert turnover.locator == ("ixbrl:uk-core:TurnoverRevenue|d-2024-01-01-2024-12-31|GBP|1")
    assert all(item.locator for item in document.facts)
    assert all(document.resolve(item.locator) for item in document.facts)
    assert not document.resolve("ixbrl:uk-core:TurnoverRevenue|d-1999-01-01-1999-12-31|GBP|1")
    assert len({item.locator for item in document.facts}) == len(document.facts)


def test_repeated_values_become_separate_occurrences() -> None:
    amended = SAMPLE.replace(
        b"</body>",
        b'<p><ix:nonFraction name="uk-core:TurnoverRevenue" contextRef="c-2024"'
        b' unitRef="GBP">1,235</ix:nonFraction></p>\n</body>',
    )
    turnover = [f for f in parse_ixbrl(amended).facts if f.concept == "uk-core:TurnoverRevenue"]
    assert [f.value for f in turnover] == [
        Decimal("1234000000"),
        Decimal("1235"),
        Decimal("100"),
    ]
    assert [f.occurrence for f in turnover] == [1, 2, 1]


def test_attribute_names_are_case_insensitive() -> None:
    amended = SAMPLE.replace(
        b'contextRef="c-dim"\n  unitRef="GBP"',
        b'contextref="c-dim"\n  unitref="GBP"',
    )
    assert any(
        f.concept == "uk-core:TurnoverRevenue" and f.value == Decimal("100")
        for f in parse_ixbrl(amended).facts
    )


def test_load_reads_the_file(tmp_path: Path) -> None:
    path = tmp_path / "accounts.xhtml"
    path.write_bytes(SAMPLE)
    assert load_ixbrl(path) == parse_ixbrl(SAMPLE)


@pytest.mark.parametrize(
    ("mutated", "message"),
    [
        (SAMPLE[:-40], "well-formed"),
        (SAMPLE.replace(b'name="uk-core:TurnoverRevenue" ', b"", 1), "no name"),
        (SAMPLE.replace(b'contextRef="c-dim"', b"", 1), "missing contextRef"),
        (SAMPLE.replace(b'contextRef="c-dim"', b'contextRef="c-missing"', 1), "unknown context"),
        (
            SAMPLE.replace(b'contextRef="c-dim"\n  unitRef="GBP"', b'contextRef="c-dim"', 1),
            "missing unitRef",
        ),
        (
            SAMPLE.replace(
                b'contextRef="c-dim"\n  unitRef="GBP"', b'contextRef="c-dim" unitRef="EUR"', 1
            ),
            "unknown unit",
        ),
        (SAMPLE.replace(b">100</ix:nonFraction>", b"></ix:nonFraction>", 1), "not a number"),
        (SAMPLE.replace(b">100</ix:nonFraction>", b">n/a</ix:nonFraction>", 1), "not a number"),
        (
            SAMPLE.replace(b">100</ix:nonFraction>", b">12,34</ix:nonFraction>", 1),
            "ambiguous comma",
        ),
        (SAMPLE.replace(b'unitRef="pure">12<', b'unitRef="pure" scale="x">12<', 1), "scale"),
        (SAMPLE.replace(b'unitRef="pure">12<', b'unitRef="pure" sign="~">12<', 1), "sign"),
        (SAMPLE.replace(b"<html ", b'<!DOCTYPE html [<!ENTITY x "y">]><html ', 1), "entity"),
        (
            SAMPLE.replace(b'<xbrli:context id="c-instant">', b'<xbrli:context id="c-2024">', 1),
            "duplicate context",
        ),
        (
            SAMPLE.replace(
                b"<xbrli:startDate>2024-01-01</xbrli:startDate>",
                b"<xbrli:startDate>2025-01-01</xbrli:startDate>",
                1,
            ),
            "after endDate",
        ),
        (
            SAMPLE.replace(
                b"<xbrli:endDate>2024-12-31</xbrli:endDate>",
                b"<xbrli:endDate>31/12/2024</xbrli:endDate>",
                1,
            ),
            "ISO date",
        ),
        (b"<not-xml", "well-formed"),
    ],
)
def test_malformed_documents_are_refused(mutated: bytes, message: str) -> None:
    with pytest.raises(IxbrlFormatError, match=message):
        parse_ixbrl(mutated)


def test_context_without_identifier_or_period_is_refused() -> None:
    identifier = (
        b'<xbrli:identifier scheme="http://www.companieshouse.gov.uk/">01234567</xbrli:identifier>'
    )
    without_identifier = SAMPLE.replace(identifier, b"", 1)
    with pytest.raises(IxbrlFormatError, match="no entity identifier"):
        parse_ixbrl(without_identifier)

    period = b"<xbrli:period>\n    <xbrli:instant>2024-12-31</xbrli:instant>\n  </xbrli:period>"
    without_period = SAMPLE.replace(period, b"", 1)
    with pytest.raises(IxbrlFormatError, match="has no period"):
        parse_ixbrl(without_period)


def test_duplicate_context_and_unit_ids_are_refused() -> None:
    with pytest.raises(IxbrlFormatError, match="duplicate context"):
        parse_ixbrl(SAMPLE.replace(b'id="c-dim"', b'id="c-2024"', 1))
    with pytest.raises(IxbrlFormatError, match="duplicate unit"):
        parse_ixbrl(SAMPLE.replace(b'id="pure"', b'id="GBP"', 1))


def with_facts(extra: bytes) -> bytes:
    return SAMPLE.replace(b"</body>", extra + b"</body>", 1)


def test_fixed_zero_turns_a_dash_or_a_word_into_zero() -> None:
    document = parse_ixbrl(
        with_facts(
            b'<p><ix:nonFraction name="t:Dash" contextRef="c-2024" unitRef="pure"'
            b' format="ixt:fixed-zero" scale="6">&#8212;</ix:nonFraction></p>'
            b'<p><ix:nonFraction name="t:Word" contextRef="c-2024" unitRef="pure"'
            b' format="ixt:fixed-zero">no</ix:nonFraction></p>'
        )
    )
    assert fact_in(document, "t:Dash").value == Decimal("0")
    assert fact_in(document, "t:Dash").scale == 6
    assert fact_in(document, "t:Word").value == Decimal("0")


def test_nested_fixed_zero_facts_each_keep_their_own_context() -> None:
    document = parse_ixbrl(
        with_facts(
            b'<p><ix:nonFraction name="t:Outer" contextRef="c-2024" unitRef="pure"'
            b' format="ixt:fixed-zero"><ix:nonFraction name="t:Inner" contextRef="c-instant"'
            b' unitRef="pure" format="ixt:fixed-zero">no</ix:nonFraction></ix:nonFraction></p>'
        )
    )
    outer = fact_in(document, "t:Outer")
    inner = fact_in(document, "t:Inner")
    assert outer.value == inner.value == Decimal("0")
    assert outer.period_start == date(2024, 1, 1)
    assert inner.instant == date(2024, 12, 31)


def test_numwordsen_reads_english_number_words() -> None:
    document = parse_ixbrl(
        with_facts(
            b'<p><ix:nonFraction name="t:One" contextRef="c-2024" unitRef="pure"'
            b' format="ixt-sec:numwordsen">one</ix:nonFraction>'
            b'<ix:nonFraction name="t:Compound" contextRef="c-2024" unitRef="pure"'
            b' format="ixt-sec:numwordsen">twenty-one</ix:nonFraction>'
            b'<ix:nonFraction name="t:Hundred" contextRef="c-2024" unitRef="pure"'
            b' format="ixt-sec:numwordsen">one hundred</ix:nonFraction></p>'
        )
    )
    assert fact_in(document, "t:One").value == Decimal("1")
    assert fact_in(document, "t:Compound").value == Decimal("21")
    assert fact_in(document, "t:Hundred").value == Decimal("100")


def test_num_comma_decimal_and_zerodash_are_read() -> None:
    document = parse_ixbrl(
        with_facts(
            b'<p><ix:nonFraction name="t:Comma" contextRef="c-2024" unitRef="pure"'
            b' format="ixt:num-comma-decimal">1.234,5</ix:nonFraction>'
            b'<ix:nonFraction name="t:Nil" contextRef="c-2024" unitRef="pure"'
            b' format="ixt:zerodash">&#8212;</ix:nonFraction></p>'
        )
    )
    assert fact_in(document, "t:Comma").value == Decimal("1234.5")
    assert fact_in(document, "t:Nil").value == Decimal("0")


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        (
            b'<ix:nonFraction name="t:Odd" contextRef="c-2024" unitRef="pure"'
            b' format="ixt:date-month-day-year">01</ix:nonFraction>',
            "unsupported format",
        ),
        (
            b'<ix:nonFraction name="t:Odd" contextRef="c-2024" unitRef="pure"'
            b' format="ixt-sec:numwordsen">several</ix:nonFraction>',
            "unknown number word",
        ),
        (
            b'<ix:nonFraction name="t:Odd" contextRef="c-2024" unitRef="pure"'
            b' format="ixt-sec:numwordsen"> </ix:nonFraction>',
            "empty number words",
        ),
    ],
)
def test_an_unknown_transform_or_word_is_refused(extra: bytes, message: str) -> None:
    with pytest.raises(IxbrlFormatError, match=message):
        parse_ixbrl(with_facts(extra))


def fact_in(document, concept: str):
    matches = [item for item in document.facts if item.concept == concept]
    assert matches, concept
    return matches[0]
