"""Generate a dependency-free comparison of the archived grids and time series."""
import csv
from pathlib import Path
import numpy as np
from experiments.persistent import read
from . import ROOT, audit

OUTPUT = Path("mkdocs/assets/seasonal-2026-12-12.svg")
BLUE, RED, TEAL = "#006990", "#b54726", "#107366"


def render():
    summary = read("summary.json", ROOT)
    rows = {}
    with audit.CSV.open() as stream:
        for r in csv.DictReader(stream):
            rows[r["model"], r["kind"], r["day"], r["stat"]] = r
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 960 1165" role="img">',
           '<title>Сравнение геометрий и сеток. Долгие серии имеют разную продолжительность.</title>',
           '<rect width="960" height="1165" fill="#f3f6f7"/>',
           '<g font-family="system-ui,sans-serif" fill="#163249" font-size="16">']
    def label(x, y, text, size=16, color="#163249", anchor="start"):
        svg.append(f'<text x="{x}" y="{y}" text-anchor="{anchor}" font-size="{size}" fill="{color}">{text}</text>')
    def line(x1, y1, x2, y2, color="#cedae0", size=1):
        svg.append(f'<path d="M{x1} {y1} L{x2} {y2}" stroke="{color}" stroke-width="{size}"/>')
    def panel(top, title, low, high, ticks, series, decimals):
        label(34, top, title, 20)
        left, right = 108, 914
        def x(i):
            return left+(right-left)*(i-ticks[0])/(ticks[-1]-ticks[0])
        def y(v):
            return top+192-152*(v-low)/(high-low)
        for t in ticks:
            label(x(t), top+216, str(t), anchor="middle")
        for t in np.linspace(low, high, 5):
            line(left, y(t), right, y(t))
            label(96, y(t)+5, f"{t:.{decimals}f}".replace(".", ","), anchor="end")
        for j, (name, color, points) in enumerate(series):
            label(left+j*275, top+245, name, 16, color)
            paths = " ".join(f"{x(i):.2f},{y(v):.2f}" for i, v in points)
            svg.append(f'<polyline points="{paths}" fill="none" stroke="{color}" stroke-width="3"/>')
            for i, v in (points if len(points)<10 else points[-1:]):
                svg.append(f'<circle cx="{x(i):.2f}" cy="{y(v):.2f}" r="4" fill="{color}"/>')
    label(32, 36, "Атмосфера  /  расчётные поля", 24)
    label(924, 35, "KEUM   ·   12.12.2026", 15, anchor="end")
    series = []
    for m, title, color in (("legacy", "Исходная схема", RED), ("staggered", "Вращение на гранях", BLUE),
                             ("cloud", "Обновлённые облака", TEAL)):
        vals = [float(rows[m, "inverse", str(i), "min"]["low_K"])
                for i in range(1, summary["direct"][m]["available"][0]+1)]
        series.append((title, color, list(enumerate(vals, 1))))
    end = max(125, int(np.ceil(max(len(s[2]) for s in series)/25))*25)
    panel(78, "Минимум температуры за сутки в инверсии, K  /  сутки", 160, 200,
          list(range(0, end+1, 25)), series, 0)
    delta = [(i, float(rows["cloud", "inverse", str(i), "last"]["O3_DU"])-
                 float(rows["cloud", "outside", str(i), "last"]["O3_DU"]))
             for i in range(1, summary["direct"]["cloud"]["days"]+1)]
    panel(348, "Δ озона в конце дня, DU  /  сутки", -.5, .5, list(range(0, end+1, 25)),
          [("Обновлённые облака, инверсия минус внешняя геометрия", TEAL, delta)], 2)
    face = {int(k): v for k, v in summary["faces"].items() if "delta_DU" in v}
    ticks = sorted(set([4,8,12,16]+list(face)))
    for top, key, key2, title, bounds, precision in [
        (348, "delta_DU", "delta_DU", "Δ озона за сутки, DU  /  число широт", (-.1, 0), 3),
        (618, "inverse_precip", "precip", "Осадки в инверсии за сутки, кг/м²  /  число широт", (0, 3), 2)]:
        curves = [(title, color, [(n, summary["grid"][case+str(n)][key]) for n in (4,8,12,16)])
                  for case, title, color in (("full", "Базовая влажность", BLUE), ("humid", "Влажный импульс", RED))]
        if face:
            curves.append(("Импульс, высота грани", TEAL, [(i, s[key2]) for i, s in sorted(face.items())]))
        limits = [v for _, _, pts in curves for _, v in pts]
        panel(top+270, title, min(*limits, bounds[0]), max(*limits, bounds[1]), ticks, curves, precision)
    return "\n".join(svg+["</g></svg>", ""])


if __name__ == "__main__":
    OUTPUT.write_text(render())
