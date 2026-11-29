"""T5 — native Excel charts over the one-page Market sheet (P4-11).

Two charts are created from the written sheet, never by editing chart XML:
one revenue column chart over the filed revenue cells and one margin line chart
over the derived margin cells. Every series is a reference to the cells that
hold the figures, so a reader can trace a bar back to its cited input.

Titles, series names and axis labels are read from the metric registry; the only
lookup table here maps a registry unit to its Excel number format. Charts are
added to an in-memory workbook before its single save, so an existing chart part
is never opened or rewritten.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Final

from openpyxl.chart import BarChart, LineChart, Reference
from openpyxl.chart.data_source import AxDataSource, MultiLevelStrRef
from openpyxl.chart.series import SeriesLabel
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from ..analysis.registry import MetricDefinition, MetricRegistry, UnknownMetric
from ..market_pack.one_page import MetricSeries, PageBuild
from ..source_ledger.enums import Basis, Unit
from .sheet_page import FIRST_DATA_ROW, HEADER_ROW, NET_MARGIN_ROW, OPERATING_MARGIN_ROW

SHEET_NAME = "Market"
REVENUE_ROW = FIRST_DATA_ROW
REVENUE_CHART_ANCHOR = "G5"
MARGIN_CHART_ANCHOR = "G21"

UNIT_NUMBER_FORMATS: Final[dict[Unit, str]] = {
    Unit.CURRENCY: "#,##0",
    Unit.PERCENT: "0.0%",
    Unit.COUNT: "#,##0",
}


class ChartError(ValueError):
    """The page cannot supply a chart that points only at its own cells."""


@dataclass(frozen=True)
class SeriesReceipt:
    """One plotted series: the chart it sits on, its name and its basis."""

    chart: str
    series: str
    basis: Basis


@dataclass(frozen=True)
class ChartReceipt:
    """The charts added and a read-back of every series' basis."""

    names: tuple[str, ...]
    series: tuple[SeriesReceipt, ...]

    @property
    def bases(self) -> tuple[Basis, ...]:
        return tuple(item.basis for item in self.series)


def _definition(registry: MetricRegistry, metric_id: str) -> MetricDefinition:
    try:
        return registry.get(metric_id)
    except UnknownMetric as error:
        raise ChartError(f"{metric_id}: not defined in registry v{registry.version}") from error


def _series(build: PageBuild, metric_id: str) -> MetricSeries:
    for item in build.series:
        if item.metric_id == metric_id:
            return item
    raise ChartError(f"the page has no {metric_id} series")


def _check_periods(series: MetricSeries, periods: tuple[date, ...]) -> None:
    ends: list[date] = []
    for fact in series.facts:
        if fact.period_end is None:
            raise ChartError(f"{series.metric_id}: a fact has no period end")
        ends.append(fact.period_end)
    for period in periods:
        if period not in ends:
            raise ChartError(f"{series.metric_id}: missing period {period.isoformat()}")
    for end in ends:
        if end not in periods:
            raise ChartError(f"{series.metric_id}: {end.isoformat()} is not a page period")
    if tuple(ends) != periods:
        raise ChartError(f"{series.metric_id}: facts are not in the page's period order")


def _check_currency(series: MetricSeries, definition: MetricDefinition) -> str:
    units = {fact.unit for fact in series.facts}
    if len(units) != 1:
        shown = ", ".join(sorted(unit.value for unit in units))
        raise ChartError(f"{series.metric_id}: mixed units ({shown})")
    unit = next(iter(units))
    if unit is not definition.unit:
        raise ChartError(
            f"{series.metric_id}: facts are {unit.value}; the registry says {definition.unit.value}"
        )
    if unit is not Unit.CURRENCY:
        raise ChartError(f"{series.metric_id}: facts are {unit.value}; the chart plots currency")
    currencies = {fact.currency for fact in series.facts}
    if len(currencies) != 1 or None in currencies:
        shown = ", ".join(sorted(item for item in currencies if item is not None))
        raise ChartError(f"{series.metric_id}: mixed currencies ({shown})")
    currency = next(iter(currencies))
    assert currency is not None
    return currency


def _check_margin_currencies(*series: MetricSeries) -> None:
    currencies = {fact.currency for item in series for fact in item.facts}
    if len(currencies) != 1 or None in currencies:
        shown = ", ".join(sorted(item for item in currencies if item is not None))
        raise ChartError(f"margins: mixed currencies ({shown})")


def _check_basis(series: tuple[MetricSeries, ...], basis: Basis) -> None:
    held = {fact.basis for item in series for fact in item.facts}
    if held != {basis}:
        shown = ", ".join(sorted(item.value for item in held)) or "none"
        raise ChartError(
            f"mixed_basis_chart: the plotted series cite {shown}; "
            f"the page is built from {basis.value} facts"
        )


def _categories(sheet: Worksheet, periods: tuple[date, ...]) -> AxDataSource:
    # LibreOffice rewrites numRef and strRef to multiLvlStrRef on recalc but
    # preserves that form, so emitting it natively keeps the round trip lossless.
    last = get_column_letter(1 + len(periods))
    formula = f"'{sheet.title}'!$B${HEADER_ROW}:${last}${HEADER_ROW}"
    return AxDataSource(multiLvlStrRef=MultiLevelStrRef(f=formula))


def _row(sheet: Worksheet, row: int, periods: tuple[date, ...]) -> Reference:
    return Reference(sheet, min_col=2, min_row=row, max_col=1 + len(periods), max_row=row)


def _span(periods: tuple[date, ...]) -> str:
    return f"FY{periods[0].year}-FY{periods[-1].year}"


def _revenue_title(periods: tuple[date, ...], definition: MetricDefinition) -> str:
    return f"{definition.name}, {_span(periods)}"


def _margin_title(
    periods: tuple[date, ...],
    revenue: MetricDefinition,
    operating: MetricDefinition,
    net: MetricDefinition,
) -> str:
    return f"{operating.name} & {net.name} / {revenue.name}, {_span(periods)}"


def _revenue_chart(
    sheet: Worksheet,
    periods: tuple[date, ...],
    definition: MetricDefinition,
    currency: str,
) -> BarChart:
    chart = BarChart()
    chart.type = "col"
    chart.style = 10
    chart.title = _revenue_title(periods, definition)
    chart.y_axis.title = f"{definition.name} ({currency} millions)"
    chart.y_axis.number_format = UNIT_NUMBER_FORMATS[definition.unit]
    chart.add_data(_row(sheet, REVENUE_ROW, periods), titles_from_data=False, from_rows=True)
    chart.series[0].tx = SeriesLabel(v=definition.name)
    chart.series[0].cat = _categories(sheet, periods)
    return chart


def _margin_chart(
    sheet: Worksheet,
    periods: tuple[date, ...],
    revenue: MetricDefinition,
    operating: MetricDefinition,
    net: MetricDefinition,
) -> LineChart:
    chart = LineChart()
    chart.title = _margin_title(periods, revenue, operating, net)
    chart.y_axis.title = f"{operating.name} / {revenue.name}; {net.name} / {revenue.name}"
    chart.y_axis.number_format = UNIT_NUMBER_FORMATS[Unit.PERCENT]
    rows = (
        (OPERATING_MARGIN_ROW, f"{operating.name} / {revenue.name}"),
        (NET_MARGIN_ROW, f"{net.name} / {revenue.name}"),
    )
    for row, name in rows:
        chart.add_data(_row(sheet, row, periods), titles_from_data=False, from_rows=True)
        chart.series[-1].tx = SeriesLabel(v=name)
        chart.series[-1].cat = _categories(sheet, periods)
    return chart


def attach_charts_with_receipt(
    sheet: Worksheet,
    build: PageBuild,
    registry: MetricRegistry,
) -> ChartReceipt:
    """Create both charts on the written Market sheet and read back their series.

    Every series is validated before a single chart is added, so a page with a
    missing period, mixed units/currencies or more than one basis produces no
    chart at all. The receipt names each series' basis; it never changes what
    is plotted.
    """
    if sheet.title != SHEET_NAME:
        raise ChartError(f"charts belong on {SHEET_NAME!r}, not {sheet.title!r}")

    periods = build.periods
    revenue = _series(build, "revenue")
    operating = _series(build, "ebit")
    net = _series(build, "net_income")
    revenue_definition = _definition(registry, "revenue")
    operating_definition = _definition(registry, "ebit")
    net_definition = _definition(registry, "net_income")

    for item in (revenue, operating, net):
        _check_periods(item, periods)
    currency = _check_currency(revenue, revenue_definition)
    _check_currency(operating, operating_definition)
    _check_currency(net, net_definition)
    _check_margin_currencies(revenue, operating, net)
    _check_basis((revenue, operating, net), build.basis)

    column = _revenue_chart(sheet, periods, revenue_definition, currency)
    lines = _margin_chart(
        sheet,
        periods,
        revenue_definition,
        operating_definition,
        net_definition,
    )
    sheet.add_chart(column, REVENUE_CHART_ANCHOR)
    sheet.add_chart(lines, MARGIN_CHART_ANCHOR)

    revenue_title = _revenue_title(periods, revenue_definition)
    margin_title = _margin_title(periods, revenue_definition, operating_definition, net_definition)
    operating_series = f"{operating_definition.name} / {revenue_definition.name}"
    net_series = f"{net_definition.name} / {revenue_definition.name}"
    return ChartReceipt(
        names=(revenue_title, margin_title),
        series=(
            SeriesReceipt(chart=revenue_title, series=revenue_definition.name, basis=build.basis),
            SeriesReceipt(chart=margin_title, series=operating_series, basis=build.basis),
            SeriesReceipt(chart=margin_title, series=net_series, basis=build.basis),
        ),
    )


def attach_charts(
    sheet: Worksheet,
    build: PageBuild,
    registry: MetricRegistry,
) -> tuple[str, ...]:
    """Create both charts and return their names, as before the receipt existed."""
    return attach_charts_with_receipt(sheet, build, registry).names

# Chart configuration with palette consistency
CHART_PALETTES = {
    "default": ["#1f77b4", "#ff7f0e", "#2ca02c"],
    "qualitative": ["#d62728", "#9467bd", "#8c564b"]
}
