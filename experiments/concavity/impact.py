"""Necessary conditions for a central refractive medium. No assumption about n between endpoints."""
import csv
import json
import math
from pathlib import Path
import argparse
import numpy as np
from scipy.integrate import solve_ivp
from .acquire import ROOT, design, save, sha
from .trajectory import bent, daily
from .geometry import bound, summarize


def trace(theta, k, q):
    """Shoot from the source with Snell's differential equation and stop at the wall."""
    a = q**k
    launch = math.atan2(a*math.sin(k*theta), 1-a*math.cos(k*theta))
    def rhs(s, ray):
        point = ray[:2]
        x, y = math.cos(ray[2]), math.sin(ray[2])
        gradient = -(1+k)*point/(point@point)
        return [x, y, x*gradient[1]-y*gradient[0]]

    def wall(s, ray):
        return np.dot(ray[:2], ray[:2])-1
    wall.terminal = True
    # In transformed coordinates the source is at azimuth 0 and the observer at k*theta.
    # Radial inversion flips the radial component but leaves the tangent unchanged.
    sol = solve_ivp(rhs, (0., 20.), [q, 0., launch],
                    events=wall, max_step=.015, method="DOP853", rtol=2e-11, atol=1e-13)
    if not sol.success or len(sol.y_events[0]) != 1:
        raise ArithmeticError("No direct path to the observer")
    end = sol.y_events[0][0]
    target = np.array([math.cos(theta), math.sin(theta)])
    return np.linalg.norm(end[:2]-target), math.cos(end[2]-theta)


def analyze(folder):
    with (folder/"blocks.csv").open() as f:
        rows = list(csv.DictReader(f))
    for row in rows:
        for key in ("observed","lower","upper","exterior","dni"):
            row[key] = float(row[key])
    config = design()
    R = config["radius_km"]
    r = R-config["observer_km"]
    q = config["orbit_ratio"]*R/r
    required = np.array([bound(np.clip(row["upper"], 0, 1))/q for row in rows])
    metrics = summarize(rows, bound(q), bound((R-config["atmosphere_km"])/r))
    metrics.update(required_max=required.max(), required_median=np.median(required),
                   impossible={str(x): int(sum(required > x)) for x in (1., 1.001, 1.01, 1.5, 2., 2.5, 3.)},
                   source=sha((folder/"blocks.csv").read_bytes()))
    if folder != ROOT:
        days = sorted({r["utc"][:10] for r in rows})
        metrics["trajectories"] = {day: {str(sign): daily(
            [r for r in rows if r["utc"][:10] == day], sign) for sign in (-1, 1)} for day in days}
    return metrics


def run(output):
    k, q = json.loads((ROOT/"holdout/fit.json").read_bytes())["kq"]
    error = []
    for power, radius in ((k,q), (.25,.1), (.6,.2), (1.,.334)):
        for angle in np.linspace(.01, 1.55, 24):
            expected = bent(math.cos(angle), power, radius)
            if expected > 0:
                position, result = trace(angle, power, radius)
                error.append((position, abs(expected-result)))
    checks = dict(count=len(error), max_position=max(e[0] for e in error), max_ratio=max(e[1] for e in error))
    summary = dict(training=analyze(ROOT), holdout=analyze(ROOT/"holdout"), rays=checks,
                   fitted_index_ratio=q**(-1-k), fitted_external_distance_km=6370.998/q)
    save(output/"impact.json", summary)
    print(checks, summary["holdout"]["below_orbit"], summary["holdout"]["impossible"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=ROOT)
    run(parser.parse_args().folder)
