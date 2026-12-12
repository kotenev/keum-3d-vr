"""One reproducible SVG comparing spatial scales, perturbations and budgets."""

import csv

from . import ASSETS, spatial, stability

SVG = ASSETS / "returnmap-results.svg"


def render():
    svg = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="1024" height="738" viewBox="0 0 1024 738">',
        "<title>Облачные поля, тепловой отклик и баланс</title>",
        '<rect width="100%" height="100%" fill="#f3f6f7"/><g font-family="Arial,sans-serif" fill="#192e44">',
    ]

    def label(x, y, s, size=15, bold=False, anchor="start"):
        svg.append(
            f'<text x="{x}" y="{y}" text-anchor="{anchor}" font-weight="{700 if bold else 400}" font-size="{size}">{s}</text>'
        )

    def line(x, y, x1, y1, color, width=1):
        svg.append(f'<path d="M{x},{y} L{x1},{y1}" stroke="{color}" stroke-width="{width}"/>')

    colors = {"inverse": "#00766c", "outside": "#bd4a13"}
    label(30, 40, "Проверка атмосферы", 27, True)
    for (key, col), x, name in zip(
        colors.items(), (600, 776), ("Инверсия", "Внешняя геометрия"), strict=True
    ):
        line(x, 34, x + 28, 34, col, 4)
        label(x + 38, 39, name, 16)

    def panel(x, y, title, desc, ticks, labels, values, base):
        svg.append(f'<rect x="{x}" y="{y}" width="478" height="295" rx="8" fill="white"/>')
        label(x + 20, y + 32, title, 19, True)
        label(x + 20, y + 56, desc, 14)

        def py(v):
            if not ticks[0] <= v <= ticks[-1]:
                raise ValueError(v)
            return round(y + 244 - 161 * (v - ticks[0]) / (ticks[-1] - ticks[0]), 2)

        for t in ticks:
            line(x + 70, py(t), x + 450, py(t), "#718695" if t == base else "#d7e1e6")
            label(x + 60, py(t) + 5, str(t).replace(".", ","), 14, anchor="end")
        for i, k in enumerate(labels):
            label(x + 70 + 380 * i / (len(labels) - 1), y + 270, k, 14, anchor="middle")
        for kind, c in colors.items():
            a = values[kind]
            points = [(round(x + 70 + 380 * i / (len(a) - 1), 2), py(v)) for i, v in enumerate(a)]
            coords = " ".join(f"{u},{v}" for u, v in points)
            svg.append(f'<polyline points="{coords}" fill="none" stroke="{c}" stroke-width="3"/>')
            if len(a) < 10:
                for u, v in points:
                    svg.append(f'<circle cx="{u}" cy="{v}" r="4" fill="{c}"/>')

    def data(source, field, accept=lambda r: True):
        with source.open() as f:
            rows = list(csv.DictReader(f))
        return {k: [float(r[field]) for r in rows if r["kind"] == k and accept(r)] for k in colors}

    selected = [(4, 8), (8, 12), (12, 16), (16, 24)]
    panel(
        24,
        70,
        "Облака после пяти лет",
        "Разность соседних сеток за 3 ч, кг/м²   ·   широты",
        [0, 0.025, 0.05, 0.075, 0.1],
        [f"{a}–{b}" for a, b in selected],
        data(
            spatial.CSV,
            "condensate",
            lambda r: (
                r["initial"] == "mature"
                and r["hours"] == "3"
                and (int(r["n"]), int(r["fine_n"])) in selected
            ),
        ),
        0,
    )
    panel(
        522,
        70,
        "Возмущение поверхности",
        "Коэффициент усиления при ±0,01 К   ·   сутки",
        [0.8, 0.9, 1, 1.1],
        range(0, 41, 10),
        data(stability.PULSES, "ground", lambda r: r["amp_K"] == "0.01"),
        1,
    )
    panel(
        24,
        383,
        "Баланс исходного расчёта",
        "Средний поток с учётом верхнего стока, Вт/м²   ·   год",
        [-6, -3, 0, 3, 6],
        range(1, 10),
        data(stability.YEARLY, "net"),
        0,
    )
    panel(
        522,
        383,
        "Озон исходного расчёта",
        "Средний столб, DU   ·   год",
        [270, 320, 370, 420, 470],
        range(1, 10),
        data(stability.YEARLY, "ozone_DU"),
        0,
    )
    label(
        30,
        714,
        "Верхний ряд использует схему с осаждением озона. В нижнем ряду каждый год содержит 365 суток.",
        16,
    )
    return "\n".join([*svg, "</g></svg>", ""])


if __name__ == "__main__":
    SVG.write_text(render())
