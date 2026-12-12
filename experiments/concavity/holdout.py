"""Freeze calibration on 2024, then evaluate once on the 15th of each month of 2025."""
from datetime import date
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
import json
from pathlib import Path
import numpy as np
from scipy.optimize import least_squares
from . import acquire
from .geometry import records, write_csv
from .trajectory import bent
from .acquire import ROOT, design, sha, save, SITES

FOLDER = ROOT/"holdout"
PLAN = FOLDER/"design.json"
CACHE = Path("build/geometry-noaa-2025")


def corpus():
    plan = design()
    plan["sources"] = {}
    for month in range(1, 13):
        d = date(2025, month, 15)
        for site in SITES:
            name = site+d.strftime("%y%j")+".dat"
            plan["sources"][name] = dict(site=site, date=d.isoformat(),
                                         url=acquire.BASE+site+"/2025/"+name)
    return plan


def train():
    path = ROOT/"blocks.csv"
    with path.open() as f:
        rows = list(csv.DictReader(f))
    x, y = [np.array([float(r[k]) for r in rows]) for k in ("exterior", "observed")]
    fit = least_squares(lambda v: bent(x, *v)-y, [.9, .06], bounds=([.25, 1e-6], [1., .999999]))
    if not fit.success:
        raise ArithmeticError(fit.message)
    return dict(training=sha(path.read_bytes()), n=len(rows), kq=fit.x.tolist(),
                affine=np.polyfit(x, y, 1).tolist(), offset=float(np.mean(y-x)),
                quadratic=float((1-x*x)@(y-x)/np.sum((1-x*x)**2)),
                primary="Paired mean absolute GHI residual W/m2 on all eligible blocks. Also report ratio MAE and days won.",
                comparison="Same 2024 data for curved and affine two-parameter fits. Constant and 1-mu^2 corrections use one parameter. No refitting on 2025.")


def verified_fit():
    fit = json.loads((FOLDER/"fit.json").read_bytes())
    if fit["training"] != sha((ROOT/"blocks.csv").read_bytes()) or corpus() != json.loads(PLAN.read_bytes()):
        raise ValueError("Frozen plan mismatch")
    return fit


def fetch():
    verified_fit()
    CACHE.mkdir(exist_ok=True, parents=True)
    with ThreadPoolExecutor(3) as pool:
        list(pool.map(lambda task: acquire.fetch(task, CACHE), corpus()["sources"].items()))


def evaluate(output=FOLDER):
    fit = verified_fit()
    output.mkdir(parents=True, exist_ok=True)
    rows = list(records(corpus(), FOLDER))
    for r in rows:
        x = r["exterior"]
        r.update(curved=bent(x, *fit["kq"]), affine=np.polyval(fit["affine"], x),
                 offset=x+fit["offset"], quadratic=x+fit["quadratic"]*(1-x*x))
    write_csv(output/"blocks.csv", rows)
    def score(sub):
        return {k: dict(mae_W_m2=np.mean([abs(r[k]-r["observed"])*r["dni"] for r in sub]),
                        mae=np.mean([abs(r[k]-r["observed"]) for r in sub]))
                for k in ("exterior", "curved", "affine", "offset", "quadratic")}
    daily = {day: score([r for r in rows if r["utc"][:10] == day])
             for day in sorted({r["utc"][:10] for r in rows})}
    wins = {k: int(sum(d["curved"]["mae_W_m2"] < d[k]["mae_W_m2"] for d in daily.values()))
            for k in ("exterior", "affine", "offset", "quadratic")}
    sites = {s: score([r for r in rows if r["site"] == s]) for s in SITES}
    report = dict(blocks=len(rows), all=score(rows), curved_days_won=wins, dates=daily, sites=sites)
    print(len(rows), report["all"], wins)
    save(output/"scores.json", report)


def freeze():
    save(FOLDER/"fit.json", train())
    save(PLAN, corpus())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["freeze","fetch","pack","evaluate"])
    parser.add_argument("--output", type=Path, default=FOLDER)
    args = parser.parse_args()
    {"freeze": freeze, "fetch": fetch, "pack": lambda: acquire.pack(FOLDER, CACHE, corpus()),
     "evaluate": lambda: evaluate(args.output)}[args.command]()
