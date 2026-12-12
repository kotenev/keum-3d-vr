"""Generate an offline figure from the reported observations of the numerical runs."""

import csv
from math import ceil, floor

import numpy as np

from . import resolution, vertical, years
from .sun import ASSETS

SVG = ASSETS / "bench-results.svg"
TEAL = "#00766c"
GOLD = "#b44414"
GRAY = "#3a5261"
INK = "#142c42"


def render():
    svg = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="1000" height="740" viewBox="0 0 1000 740">',
        "<title>Пятый год и сходимость облачных полей</title>",
        '<rect width="100%" height="100%" fill="white"/><g font-family="Arial,sans-serif">',
    ]

    def text(x, y, value, size=17, fill=INK, bold=False, anchor="start"):
        svg.append(
            f'<text x="{x}" y="{y}" text-anchor="{anchor}" font-weight="{700 if bold else 400}" font-size="{size}" fill="{fill}">{value}</text>'
        )

    def line(x1, y1, x2, y2, c="#d5dfe6", width=1):
        svg.append(f'<path d="M{x1} {y1} L{x2} {y2}" stroke="{c}" stroke-width="{width}"/>')

    def axis(x, y, w, h, labels, series, low, high, ticks):
        for tick in ticks:
            yy = y + h * (high - tick) / (high - low)
            line(x, yy, x + w, yy, GRAY if tick == 0 else "#d5dfe6")
            text(x - 12, yy + 5, str(tick).replace(".", ","), 15, GRAY, anchor="end")
        for t, label in labels:
            text(x + t * w, y + h + 24, label, 15, GRAY, anchor="middle")
        for v, color in series:
            if min(v) < low or max(v) > high:
                raise ValueError((min(v), max(v)))
            coords = [
                (x + i * w / (len(v) - 1), y + h * (high - r) / (high - low)) for i, r in enumerate(v)
            ]
            points = " ".join(f"{a:.2f},{b:.2f}" for a, b in coords)
            svg.append(f'<polyline points="{points}" stroke="{color}" stroke-width="2.6" fill="none"/>')
            if len(v) < 10:
                for a, b in coords:
                    svg.append(f'<circle cx="{a}" cy="{b}" r="5" fill="{color}"/>')

    def legend(x, y, txt, color):
        line(x, y - 5, x + 24, y - 5, color, 3)
        text(x + 34, y, txt, 16, GRAY)

    def data(path):
        with path.open() as f:
            return list(csv.DictReader(f))

    years_data = data(years.DAILY)
    series = [
        np.array([float(r["mean_DU"]) for r in years_data if r["kind"] == k])
        for k in ("inverse", "outside")
    ]
    lo = 5 * floor(np.min(series) / 5)
    hi = 5 * ceil(np.max(series) / 5)
    text(32, 40, "Пятый год модели с осаждением озона", 26, INK, True)
    legend(607, 39, "Инверсия", TEAL)
    legend(795, 39, "Внешняя", GOLD)
    text(32, 77, "Суточный столб, DU", 18, INK, True)
    labels = [((v - 1) / 364, str(v)) for v in (1, 91, 182, 273, 365)]
    axis(85, 101, 863, 135, labels, list(zip(series, [TEAL, GOLD])), lo, hi, range(lo, hi + 1, 5))
    text(32, 301, "Разность столбов, инверсия минус внешняя, DU", 18, INK, True)
    text(944, 301, "Сутки от начала окна", 15, GRAY, anchor="end")
    gap = series[0] - series[1]
    d = ceil(abs(gap).max())
    axis(85, 326, 863, 88, labels, [(gap, INK)], -d, d, [-d, 0, d])
    text(32, 489, "Облачная вода и лёд за сутки при инверсии, кг/м²", 23, INK, True)
    text(32, 530, "По высоте до сетки в 240 слоёв", 18, INK, True)
    text(530, 530, "По горизонтали до сетки 24 × 48", 18, INK, True)
    for x, path, finest, fields, leg in [
        (85, vertical.CSV, 240, ("condensate_3d", "condensate_column"), ("3D", "По столбам")),
        (575, resolution.HORIZONTAL, 24, ("cloud_l1", "cloud_pooled"), ("Карты", "После усреднения")),
    ]:
        rows = sorted(
            (
                r
                for r in data(path)
                if r["kind"] == "inverse" and r["hours"] == "24" and int(r["end"]) == finest
            ),
            key=lambda r: int(r["start"]),
        )
        labels = [(i / (len(rows) - 1), r["start"]) for i, r in enumerate(rows)]
        curves = [
            ([float(r[key]) for r in rows], col) for key, col in zip(fields, [TEAL, GOLD], strict=True)
        ]
        ymax = ceil(max(max(v) for v, _ in curves) * 5) / 5
        axis(x, 554, 370, 104, labels, curves, 0, ymax, [0, ymax / 2, ymax])
        legend(x, 715, leg[0], TEAL)
        legend(x + 135, 715, leg[1], GOLD)
    return "\n".join([*svg, "</g></svg>", ""])


if __name__ == "__main__":
    with SVG.open("x") as f:
        f.write(render())
