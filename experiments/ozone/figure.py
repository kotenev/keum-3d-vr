"""Generate a dependency-free comparison from the saved column differences."""
import argparse
from html import escape
import json
from math import log10
from pathlib import Path


def svg(report):
    rows = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 920 488" role="img">',
            '<title>Влияние шага связи на полный столб озона, 140 слоёв</title>',
            '<rect width="920" height="488" rx="14" fill="#102535"/>',
            '<g font-family="system-ui, sans-serif" fill="#edf6fa">']

    def label(x, y, value, size=15, color="#edf6fa", anchor="start"):
        rows.append(f'<text x="{x}" y="{y}" text-anchor="{anchor}" font-size="{size}" '
                    f'fill="{color}">{escape(value)}</text>')

    label(32, 41, "Озон через 20 с  ·  140 слоёв", 24)
    label(32, 70, "Модуль разности полных столбов при делении шага пополам, м⁻²", 17)
    cyan, amber = "#52e3ca", "#ffc470"
    label(35, 108, "●   Прогноз на полушаге", 16, cyan)
    label(320, 108, "■   Исходная схема", 16, amber)
    label(876, 108, "Логарифмическая шкала", 14, "#abc6d9", "end")

    def y(v):
        return 394-78*(log10(v)-15)

    for i, exponent in enumerate(("¹⁵", "¹⁶", "¹⁷", "¹⁸")):
        top = 394-78*i
        label(84, top+5, "10"+exponent, 15, anchor="end")
        rows.append(f'<path d="M98 {top}H868" stroke="#375569"/>')
    for key, color in (("z1_time", amber), ("mid_time", cyan)):
        sequence = report["series"][key]["column"]
        points = [(144+221*i, y(abs(float(d)))) for i, d in enumerate(sequence["differences_m2"])]
        line = " ".join(f"{x},{v:.2f}" for x, v in points)
        rows.append(f'<polyline points="{line}" fill="none" stroke="{color}" stroke-width="3"/>')
        for x, v in points:
            if key == "mid_time":
                rows.append(f'<circle cx="{x}" cy="{v:.2f}" r="6" fill="{color}"/>')
            else:
                rows.append(f'<rect x="{x-5}" y="{v-5:.2f}" width="10" height="10" fill="{color}"/>')
        last = abs(float(sequence["differences_m2"][-1]))
        label(821, y(last)+5, f"{last/1e15:.2f}".replace(".", ",")+"·10¹⁵", 14, color)
    for i, pair in enumerate(("20 → 10", "10 → 5", "5 → 2,5", "2,5 → 1,25")):
        label(144+i*221, 428, pair, 15, anchor="middle")
    label(460, 466, "Пары шагов связи, с", 16, anchor="middle")
    return "\n".join(rows+["</g></svg>", ""])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    print(svg(json.loads(parser.parse_args().report.read_bytes())), end="")
