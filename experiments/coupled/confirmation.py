"""One held-out angular, spectral, altitude and time refinement, L=7."""
import argparse
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace
import numpy as np
from experiments.continuum import joint
from . import audit, horizon, ordinates, light, column, ROOT, save, read, sha

LARGE = Path("build/coupled-large.so")
kernel = lru_cache(maxsize=1)(joint.bind(light.kernel.__wrapped__, LIB=LARGE))


def design():
    report = audit.thermal(horizon)["full"]
    if not report["all_passed"]:
        raise ArithmeticError("No consistent baseline")
    forecast = {}
    for key in ("column", "loss", "surface_change", "olr"):
        row = report[key]
        p = row["orders"][-1]
        a, b = row.get("values_m2", row.get("values"))[-2:]
        forecast[key] = b+(b-a)*(7**-p-6**-p)/(6**-p-5**-p)
    return dict(horizon.design(), levels=[2, 3, 4, 5, 6, 7], forecast=forecast,
                confirmation=sha(Path(__file__).read_bytes()), add="L=7 only, audit all six levels")


def solve(tau, scatter, ray, source, mu, emission, albedo, order, threads):
    n, nw = tau.shape
    if not (1 <= order <= 16 and 1 <= threads <= 16 and 0 < mu <= 1 and 0 <= albedo <= 1
            and 0 < n <= 2048 and 0 < nw <= 16384 and source.shape == (nw,)
            and all(a.shape == (n, nw) for a in (scatter, ray, emission))
            and np.all(tau > 0) and np.all(tau >= scatter) and np.all(scatter >= ray)
            and min(source.min(), ray.min(), emission.min()) >= 0
            and all(np.isfinite(a).all() for a in (tau, scatter, ray, emission, source))):
        raise ValueError("Invalid optics")
    x, w = ordinates.nodes(order, "quadratic")
    arrays = [np.ascontiguousarray(a.T, dtype=float) for a in (tau, scatter, ray, emission, source)]
    scalar, net = np.empty((nw, n)), np.empty((nw, n+1))
    status = kernel()(n, nw, order, threads, mu, albedo, (x+1)/2, w/2, *arrays, scalar, net)
    if status or not np.isfinite(scalar).all() or scalar.min() < 0 or not np.isfinite(net).all():
        raise ArithmeticError("Angular solve failed")
    mismatch = np.diff(net.T, axis=0) - (tau-scatter)*scalar.T + emission
    if (abs(mismatch)/np.maximum(1., source+emission.sum(0))).max() > 5.e-10:
        raise ArithmeticError("Heat closure")
    return scalar.T, net.T


def run(folder, workers):
    if read("confirmation.json") != design():
        raise ValueError("Stale forecast")
    execute = joint.bind(horizon.run, design=design, read=lambda _: read("confirmation.json"),
                         ordinates=SimpleNamespace(transport=lambda _: solve))
    execute((folder, 7, workers))


def check():
    plan = design()
    rows = [read(f"horizon/level_{i}.json") for i in plan["levels"]]
    final = rows[-1]
    if not (plan == read("confirmation.json") and final["design"] == joint.model.canonical(plan)
            and final["angles"] == 26 and final["lw_angles"] == 18 and len(final["history"]) == 7
            and final["history"][-1]["time_s"] == 20. and final["max_element_drift"] < 1.e-8
            and max(abs(r["residual_J_m2"]) for r in final["history"]) < .001):
        raise ValueError("Invalid confirmation")
    result = audit.ozone(plan["levels"], rows)
    result["prediction_relative_error"] = {
        key: abs(value/result[key].get("values", result[key].get("values_m2"))[-1]-1)
        for key, value in plan["forecast"].items()}
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=ROOT/"horizon")
    parser.add_argument("--workers", type=int, default=9)
    args = parser.parse_args()
    if not (ROOT/"confirmation.json").exists():
        save(ROOT/"confirmation.json", design())
    run(args.folder, args.workers)
