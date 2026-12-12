"""Exploratory fit constrained by station-day near-horizon detections in 2024."""
from math import asin, degrees
import csv
import numpy as np
from experiments.seasonal import geometry
from experiments.concavity.trajectory import bent
from experiments.persistent import save
from . import ROOT, twilight
from .collect import FOLDER, frozen


def projection_residual(q, x):
    """Polynomial minus exact projection, without cancellation near q=0."""
    d = np.sqrt(1-2*q*x+q*q)
    return q*q*(1-x*x)*(x*d+2*x-q)/(d*(d+1-q*x))


def evaluate():
    plan = frozen()
    train = geometry.load(2024)
    horizon = twilight.scan(2024, plan)
    with (ROOT/"twilight.csv").open() as f:
        events = list(csv.DictReader(f))
    with (FOLDER/"blocks.csv").open() as f:
        rows = list(csv.DictReader(f))
    test = {k: np.array([float(r[k]) for r in rows]) for k in ("ghi","dhi","dni","exterior")}
    test["site"] = np.array([r["site"] for r in rows])
    dates = np.array([r["utc"][:10] for r in rows])
    obs = test["ghi"]-test["dhi"]
    poly = geometry.calibrated(train, test, 0., quadratic=True)[0]
    fits = {}
    for allowance in (0., .5, 1., 1.5, 2.):
        q_by_site, pred = {}, np.empty_like(obs)
        for site in np.unique(test["site"]):
            # Bound q using training sites only. No observation from 2022,
            # 2023 or 2025 enters the fit or the choice of its domain.
            ceiling_deg = min(r["upper_deg"] for r in horizon if r["site"] != site)+allowance
            maximum = min(.12, np.sin(np.deg2rad(ceiling_deg)))
            if maximum < 0:
                raise ValueError("No compatible nonnegative q")
            trials = np.unique(np.r_[np.arange(0., maximum, .001), maximum])
            ix = train["site"] != site
            x, dni = train["exterior"][ix], train["dni"][ix]
            y = train["ghi"][ix]-train["dhi"][ix]
            def loss(q):
                design = np.stack((dni*bent(x,1.,q), dni), axis=1)
                coeff = np.linalg.lstsq(design, y, rcond=None)[0]
                return np.mean((design @ coeff-y)**2)
            q = min(trials, key=loss)
            q_by_site[site] = q
            mask = test["site"] == site
            pred[mask] = geometry.calibrated(train, test, q)[0][mask]
        conflicts = [r for r in events if float(r["upper_deg"])+allowance < degrees(asin(q_by_site[r["site"]]))]
        fits[str(allowance)] = dict(q=q_by_site, mae_2022=abs(pred-obs).mean(),
            minus_quadratic=geometry.contrast(dates, abs(pred-obs)-abs(poly-obs)),
            horizon_conflicts=len(conflicts), tested=len(events))
    x, q = test["exterior"], plan["fixed_q"]
    exact = bent(x, 1., q)
    approx = x-q*(1-x*x)
    residual = projection_residual(q,x)
    np.testing.assert_allclose(approx-exact, residual, rtol=0., atol=1.e-15)
    return dict(training_site_days=len(horizon), constraints=fits,
                approximation=dict(q=q, max_cosine_error=abs(residual).max(),
                                   max_flux_error_W_m2=abs(residual*test["dni"]).max(),
                                   mean_flux_error_W_m2=abs(residual*test["dni"]).mean()))


if __name__ == "__main__":
    save(ROOT/"joint.json", evaluate())
