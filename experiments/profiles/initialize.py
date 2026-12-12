"""Generate a complete fixed-grid O3 prior for each flight from meteorology only."""
from types import SimpleNamespace
import json
import zipfile
import numpy as np
from threadpoolctl import threadpool_limits

from .collect import ROOT, SOURCE, PLAN, save
from .features import holdout, predictors, read_years
from .fit import predict, blend


def grid(raw):
    # Fixed independent grid, including levels without an ozone reading.
    lines = raw.decode("utf-8-sig").splitlines()
    index = next(i for i, line in enumerate(lines) if line.split()[:3] == ["Level", "Press", "Alt"])
    met = np.array([[float(line.split()[i]) for i in [2, 1, 4, 6]]
                    for line in lines[index+2:] if line.strip()])
    h, p, t, rh = met.T
    mapping = holdout.coords.HeightMapping(h[0]*1000)
    edges = np.array([mapping.geometric(v) for v in range(1750, 38100, 100)])
    centers = np.array([mapping.geometric(v) for v in range(1800, 38100, 100)])
    return edges, centers, h, p*100, t+273.15, rh


def initialize():
    design = json.loads((ROOT/"models/design.json").read_bytes())["models"]["weather"]["best"]
    train = read_years(range(2016, 2025))
    registered = json.loads(PLAN.read_bytes())
    # Replicate earlier dates and choose the first eligible 2026 launch in each month.
    names = registered["previous_2025"]+[next(n for n in registered["files"]
            if f"_2026_{m:02}_" in n and not n.startswith("bu1227_")) for m in range(1, 13)]
    target = []
    with zipfile.ZipFile(SOURCE) as archive:
        for name in names:
            edges, centers, h, p, t, rh = grid(archive.read(name))
            day = name.split("_", 1)[1][:10].replace("_", "-")
            x = predictors(centers/1000, day, h, p, t, rh)
            target.append(SimpleNamespace(x=x, edges=edges))
    with threadpool_limits(limits=1):
        a, b = [predict(train, target, "weather", design[k]) for k in ("left", "right")]
    columns = blend(a, b, design["weight"]).reshape(len(names), -1)
    return {name: dict(edges=r.edges.tolist(), columns_m2=(c*1e20).tolist())
            for name, r, c in zip(names, target, columns)}


if __name__ == "__main__":
    save(ROOT/"models/initial.json", initialize())
