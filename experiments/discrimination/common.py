"""One global parameter and calibration, estimated in 2024 and held across years."""
import csv
from math import degrees, asin
import numpy as np
from scipy.optimize import minimize_scalar
from experiments.persistent import save
from experiments.seasonal import geometry
from experiments.concavity.trajectory import bent
from . import ROOT
from .collect import FOLDER, frozen


def evaluate():
    plan = frozen()
    train = geometry.load(2024)
    with (FOLDER/"blocks.csv").open() as f:
        rows = list(csv.DictReader(f))
    test = {k:np.array([float(r[k]) for r in rows]) for k in ("ghi","dhi","dni","exterior")}
    test["date"] = np.array([r["utc"][:10] for r in rows])
    with (ROOT/"twilight.csv").open() as f:
        heights = np.array([float(r["upper_deg"]) for r in csv.DictReader(f)])

    def design(d, q):
        x = d["exterior"]
        terms = (x, np.ones_like(x), x*x) if q is None else (bent(x,1.,q), np.ones_like(x))
        return d["dni"][:,None]*np.column_stack(terms)

    y = train["ghi"]-train["dhi"]

    def loss(q):
        x = design(train,q)
        coef = np.linalg.lstsq(x,y,rcond=None)[0]
        return np.mean((x @ coef-y)**2)

    # Bracket the minimum after profiling out both calibration coefficients.
    grid = np.linspace(0., .12, 121)
    best = int(np.argmin([loss(q) for q in grid]))
    fit = minimize_scalar(loss, method="bounded", bounds=(grid[max(0,best-1)], grid[min(120,best+1)]))
    if not fit.success:
        raise ArithmeticError(fit.message)
    q = min((0., fit.x, .12), key=loss)
    params = dict(affine=0., fixed=plan["fixed_q"], inverse=q, quadratic=None)
    coef = {k:np.linalg.lstsq(design(train,v),y,rcond=None)[0] for k,v in params.items()}
    out = dict(q=q, cutoff_deg=degrees(asin(q)), conflicts_at_one_degree=int((heights+1 < degrees(asin(q))).sum()),
               coefficients={k:v.tolist() for k,v in coef.items()}, years={})
    for year in (2022,2023,2025):
        d = test if year == 2022 else geometry.load(year)
        obs = d["ghi"]-d["dhi"]
        err = {k:abs(design(d,v) @ coef[k]-obs) for k,v in params.items()}
        out["years"][str(year)] = dict(blocks=len(obs), mae={k:x.mean() for k,x in err.items()},
                vs_quadratic=geometry.contrast(d["date"], err["inverse"]-err["quadratic"]))
    return out


if __name__ == "__main__":
    save(ROOT/"common.json", evaluate())
