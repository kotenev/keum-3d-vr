"""Exploratory tests after the frozen comparison. Rotate once per 24 h in either sense."""
import argparse
import csv
from datetime import datetime
import math
from pathlib import Path
import numpy as np
from scipy.optimize import least_squares
from .acquire import DATES, ROOT, SITES, design, save
from .geometry import test_ball, write_csv


def sites(rows, sign):
    time = np.array([datetime.fromisoformat(r["utc"]).timestamp() % 86400 for r in rows])
    phi, lon = [np.radians([float(r[k]) for r in rows]) for k in ("lat", "lon")]
    lam = lon-sign*time*(2*np.pi/86400)
    return np.column_stack((np.cos(phi)*np.cos(lam), np.cos(phi)*np.sin(lam), np.sin(phi)))


def straight(u, p):
    delta = u-p
    return np.sum(delta*u, axis=1)/np.linalg.norm(delta, axis=1)


def spherical(v):
    r, a, b = v
    return r*np.array([math.cos(a)*math.cos(b), math.sin(a)*math.cos(b), math.sin(b)])


def bent(mu, k, q):
    """Meridian optical metric n=(R/r)^(1+k), outgoing branch in transformed coordinates."""
    a = q**k
    angle = k*np.arccos(np.clip(mu, -1, 1))
    return (np.cos(angle)-a)/np.hypot(np.cos(angle)-a, np.sin(angle))


def fit(train):
    y = np.array([float(r["observed"]) for r in train])
    best = None
    for sign in (-1, 1):
        u = sites(train, sign)
        for lon in np.linspace(-np.pi, np.pi, 6, endpoint=False):
            sol = least_squares(lambda v: straight(u, spherical(v))-y, [.93, lon, .5],
                                bounds=([0, -10., -math.pi/2], [.999999, 10., math.pi/2]),
                                max_nfev=300)
            if sol.success and (best is None or sol.cost < best[0]):
                best = (sol.cost, sign, spherical(sol.x))
    mu = np.array([float(r["exterior"]) for r in train])
    # k<=1 keeps central angles within pi on the chosen branch.
    optical = least_squares(lambda v: bent(mu, *v)-y, [.9, .06],
                            bounds=([.25, 1e-6], [1., .999999]))
    if not optical.success or best is None:
        raise ArithmeticError("No optimum")
    return best[1], best[2], optical.x


def daily(rows, sign):
    # A contradiction in any subset suffices. A witness must fit every row.
    u = sites(rows, sign)
    lo, hi = (np.array([float(r[k]) for r in rows]) for k in ("lower", "upper"))
    for n in (16, 64, len(rows)):
        subset = np.unique(np.linspace(0, len(rows)-1, n, dtype=int))
        result, point = test_ball(u[subset], lo[subset], hi[subset], cap=4096)
        if result == "excluded":
            return dict(status=result, constraints=len(subset), rows=subset.tolist())
    return dict(status=result, constraints=len(rows), xyz=point)


def run(folder):
    with (folder/"blocks.csv").open() as f:
        rows = list(csv.DictReader(f))
    days = {d.isoformat(): [r for r in rows if r["utc"][:10] == d.isoformat()] for d in DATES}
    test = {date: {str(s): daily(part, s) for s in (-1, 1)} for date, part in days.items()}
    predictions, models = [], []
    plan = design()
    ratio = (plan["radius_km"]-plan["observer_km"])/149597870.7
    for first, second in zip(DATES[::2], DATES[1::2]):
        for site in SITES:
            train = [r for r in days[first.isoformat()] if r["site"] != site]
            target = [r for r in days[second.isoformat()] if r["site"] == site]
            if not target:
                continue
            sign, p, opt = fit(train)
            models.append(dict(train=first.isoformat(), day=second.isoformat(), withheld=site,
                               n=len(train), count=len(target), sign=sign, xyz=p.tolist(), kq=opt.tolist()))
            for r, prediction in zip(target, straight(sites(target, sign), p)):
                mu = float(r["exterior"])
                predictions.append(dict(site=site, utc=r["utc"], observed=float(r["observed"]),
                             dni=float(r["dni"]), rotating=prediction, exterior=mu,
                             inversion=bent(mu, 1., ratio), lab_curved=bent(mu, 1., plan["orbit_ratio"]),
                             fitted_curved=bent(mu, *opt)))
    write_csv(folder/"forecast.csv", predictions)
    metrics = {}
    for key in ("rotating", "exterior", "inversion", "lab_curved", "fitted_curved"):
        err = [abs(r[key]-r["observed"]) for r in predictions]
        metrics[key] = dict(mae=np.mean(err), mae_W_m2=np.mean([e*r["dni"] for e, r in zip(err, predictions)]))
    save(folder/"trajectory.json", dict(day=test, held_out=len(predictions), metrics=metrics, fits=models))
    print(len(predictions), metrics, [(k, [v["status"] for v in x.values()]) for k, x in test.items()])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=ROOT)
    run(parser.parse_args().folder)
