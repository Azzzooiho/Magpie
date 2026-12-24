"""The price history chart, drawn on the server as plain SVG."""
from __future__ import annotations

import json
from html import escape

from markupsafe import Markup

from magpie.core.money import DECIMALS, Money
from magpie.web import text


def _ticks(top: int, unit: int) -> list[int]:
    """Three to five round amounts from zero to just above the highest price."""
    step = next(s * unit for s in (1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 5000, 100000)
                if s * unit * 4 >= top)
    return list(range(0, step * (-(-top // step)) + 1, step))


def draw(points: list[tuple[int, int | None]], low: Money | None, low_label: str, currency: str,
         now: int, width: int) -> Markup:
    """A step line: a price holds until it changes. Holes stay holes."""
    height, left, right, top, bottom = 250, 48, 14, 24, 30
    start, end = points[0][0], max(now, points[0][0] + 1)
    known = [p for _, p in points if p is not None]
    unit = 10 ** DECIMALS.get(currency, 2)
    ticks = _ticks(max([*known, low.minor if low else 0, unit]), unit)
    x = lambda at: left + (at - start) * (width - left - right) / (end - start)  # noqa: E731
    y = lambda minor: height - bottom - minor * (height - top - bottom) / ticks[-1]  # noqa: E731
    out = [f'<svg class="chart" viewBox="0 0 {width} {height}" role="img" '
           f'aria-label="{escape(text.t("chart.label"))}">']
    for tick in ticks:
        out.append(f'<path class="grid" d="M{left} {y(tick):.1f}H{width - right}"/>'
                   f'<text x="{left - 8}" y="{y(tick) + 4:.1f}" text-anchor="end">'
                   f'{escape(str(Money(tick, currency)).removesuffix(".00"))}</text>')
    line, area, pen = "", "", False
    spans = [(at, points[i + 1][0] if i + 1 < len(points) else end, p) for i, (at, p) in enumerate(points)]
    for at, until, price in spans:
        if price is None:
            pen = False
            continue
        line += f"{'V' if pen else f'M{x(at):.1f} '}{y(price):.1f}H{x(until):.1f}"
        area += f"M{x(at):.1f} {y(0):.1f}V{y(price):.1f}H{x(until):.1f}V{y(0):.1f}Z"
        pen = True
    out.append(f'<path class="wash" d="{area}"/>')
    if low:
        height_low = y(low.minor)
        # Under the line normally; above it when there is no room below.
        label_y = height_low + 16 if height_low + 18 < height - bottom else height_low - 7
        out.append(f'<path class="low" d="M{left} {height_low:.1f}H{width - right}"/>'
                   f'<text class="low-text" x="{left + 6}" y="{label_y:.1f}">{escape(low_label)}</text>')
    out.append(f'<path class="line" d="{line}"/>')
    if points[-1][1] is not None:
        out.append(f'<circle class="dot" cx="{x(end):.1f}" cy="{y(points[-1][1]):.1f}" r="5"/>')
    out.append(f'<text x="{left}" y="{height - 8}">{escape(text.day(start))}</text>'
               f'<text x="{width - right}" y="{height - 8}" text-anchor="end">{escape(text.t("chart.today"))}</text>'
               f'<path class="cross" d="M0 {top}V{height - bottom}"/></svg>')
    readout = [[round(x(a), 1), round(x(b), 1),
                text.t("chart.unknown") if p is None else str(Money(p, currency)),
                text.t("chart.span", start=text.day(a), end=text.day(b))] for a, b, p in spans]
    return Markup('<div class="plot" data-width="{}" data-spans="{}">{}</div>').format(
        width, json.dumps(readout), Markup("".join(out)))
