"""Cross-site and cross-year tests of radiometric identifiability."""
from pathlib import Path
import argparse
import csv
import numpy as np
from experiments.concavity import holdout
from experiments.concavity.trajectory import bent
from experiments.diurnal.observations import FOLDER
from experiments.persistent import save, sha
from . import ROOT

INPUTS = {2024: holdout.ROOT/"blocks.csv", 2023: FOLDER/"blocks.csv", 2025: holdout.FOLDER/"blocks.csv"}
DRAWS = 20000


def load(year):
    with INPUTS[year].open() as stream:
        rows = list(csv.DictReader(stream))
    data = {k: np.array([float(r[k]) for r in rows]) for k in ("exterior", "observed", "dni", "ghi", "dhi")}
    data["date"] = np.array([r["utc"][:10] for r in rows])
    data["site"] = np.array([r["site"] for r in rows])
    np.testing.assert_allclose(data["observed"]*data["dni"], data["ghi"]-data["dhi"])
    if not all(s.startswith(str(year)) for s in data["date"]):
        raise ValueError("Wrong year")
    return data


def calibrated(tr, test, q, quadratic=False):
    # Both hypotheses receive the same two nuisance parameters. Weight by DNI
    # so the least-squares loss has flux rather than dimensionless units.
    def design(d):
        x = d["exterior"]
        terms = (x, np.ones_like(x), x*x) if quadratic else (bent(x, 1., q), np.ones_like(x))
        return d["dni"][:, None]*np.stack(terms, axis=1)
    x, y = design(tr), tr["ghi"]-tr["dhi"]
    z = design(test)
    out = np.empty(len(z))
    parameters = {}
    for site in np.unique(test["site"]):
        train = tr["site"] != site
        mask = test["site"] == site
        coef, _, rank, _ = np.linalg.lstsq(x[train], y[train], rcond=None)
        if rank != x.shape[1] or coef[0] <= 0:
            raise ValueError("Degenerate calibration")
        parameters[site] = coef.tolist()
        out[mask] = z[mask] @ coef
    return out, parameters


def contrast(days, diff):
    dates, idx = np.unique(days, return_inverse=True)
    daily, counts = np.bincount(idx, diff), np.bincount(idx)
    rng = np.random.default_rng(20261212)
    sample = rng.integers(len(dates), size=(DRAWS, len(dates)))
    boot = daily[sample].sum(1)/counts[sample].sum(1)
    return dict(mean_W_m2=diff.mean(), dates=len(dates), inverse_wins=int((daily < 0).sum()),
                interval_W_m2=np.quantile(boot, [.025, .975]).tolist())


def evaluate():
    tr = load(2024)
    q = holdout.verified_fit()["kq"][1]
    result = {"sha256": {str(path): sha(path.read_bytes()) for path in INPUTS.values()}, "q": q}
    scores = []
    best = {}
    for trial in np.linspace(0., .12, 121):
        # Fit on 2024 excluding one site, score on those same training rows.
        g = tr["dni"][:, None]*np.stack((bent(tr["exterior"], 1., trial), np.ones(len(tr["dni"]))), axis=1)
        errors = {}
        for site in np.unique(tr["site"]):
            use = tr["site"] != site
            y = tr["ghi"][use]-tr["dhi"][use]
            coef = np.linalg.lstsq(g[use], y, rcond=None)[0]
            errors[site] = np.mean((g[use] @ coef-y)**2)
        scores.append(errors)
    for site in np.unique(tr["site"]):
        best[site] = np.argmin([r[site] for r in scores])*.001
    for year in (2023, 2025):
        d = load(year)
        x = d["exterior"]
        obs = d["ghi"]-d["dhi"]
        external, a = calibrated(tr, d, 0.)
        inverse, b = calibrated(tr, d, q)
        poly, c = calibrated(tr, d, 0., quadratic=True)
        # Refit q excluding the test station too, to diagnose leakage through
        # the historical geometry parameter. The grid includes the exterior limit.
        free = np.empty(len(obs))
        for site, trial in best.items():
            mask = d["site"] == site
            free[mask] = calibrated(tr, d, trial)[0][mask]
        error = {k: abs(y-obs) for k, y in dict(exterior=external, inverse=inverse, polynomial=poly,
                  cross_fitted=free, raw_exterior=d["dni"]*x, raw_inverse=d["dni"]*bent(x, 1., q)).items()}
        diff = error["inverse"]-error["exterior"]
        result[str(year)] = dict(blocks=len(x), calibrated_coefficients=dict(exterior=a, inverse=b, polynomial=c),
              mae_W_m2={k: v.mean() for k, v in error.items()}, cross_fitted_q=best,
              by_site_W_m2={s: diff[d["site"] == s].mean() for s in np.unique(d["site"])},
              fixed=contrast(d["date"], diff), refit=contrast(d["date"], error["cross_fitted"]-error["exterior"]),
              against_polynomial=contrast(d["date"], error["cross_fitted"]-error["polynomial"]))
    return result


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--root", type=Path, default=ROOT)
    save(cli.parse_args().root/"geometry.json", evaluate())
