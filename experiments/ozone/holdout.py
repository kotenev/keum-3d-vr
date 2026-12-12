"""Station-specific statistical correction. No feedback into the physical solver."""
import json
from itertools import product
from pathlib import Path

import numpy as np
from scipy.linalg import solve
from research_tools import atmosphere_ozonesonde_coordinates as coords
from .acquire import FOLDER, sha
from .adaptive import model


def flight(path, data):
    raw = coords.pilot.parse_l100(path.read_bytes())
    date = raw["launch_time_utc"]
    if date[:10].replace("-", "_") != path.name.split("_", 1)[1][:10]:
        raise ValueError(f"Flight date mismatch {path}")
    before, after = [coords.compare_profile(raw, data["edges"], data[k])["bins"]
                     for k in ("initial", "final")]

    def array(key, bins=after):
        return np.array([b[key] for b in bins], float)

    measured = array("observed_geometric_column_reconstruction_m2")
    predicted = array("geometric_column_m2")
    if not (np.all(measured > 0) and np.all(predicted > 0)):
        raise ValueError("Log response requires positive columns")
    return dict(day=date, name=path.name, digest=raw["raw_sha256"],
                z=array("geometric_center_m")/1000, month=int(date[5:7]),
                obs=measured, prior=array("geometric_column_m2", before), base=predicted,
                uncertainty=array("reported_uncertainty_percent")/100*measured)


def features(row, width, seasonal):
    # Height basis times calendar harmonics. All centres are fixed independently of data.
    phi = np.exp(-.5*((row["z"][:, None]-np.arange(0, 41, 1.5))/width)**2)
    if not seasonal:
        return phi
    phase = 2*np.pi*(row["month"]-1)/12
    return np.hstack([phi, phi*np.sin(phase), phi*np.cos(phase)])


def metrics(row, values):
    obs = row["obs"]
    err = values-obs
    return dict(relative_l1=float(abs(err).sum()/obs.sum()), bias=float(err.sum()/obs.sum()),
                outside_uncertainty=int((abs(err) > row["uncertainty"]).sum()))


def learn(training, seasonal):
    # Each flight has equal total weight. Refit without an entire ascent for each CV fold.
    scores = []
    for width, penalty in product((.75, 1.5, 3.), (.001, .01, .1, 1.)):
        xs = [features(r, width, seasonal) for r in training]
        gram = [x.T@x/len(x) for x in xs]
        rhs = [x.T@np.log(r["obs"]/r["base"])/len(x) for x, r in zip(xs, training)]
        a, b = sum(gram)+penalty*np.eye(xs[0].shape[1]), sum(rhs)
        cv = []
        for i, row in enumerate(training):
            coef = solve(a-gram[i], b-rhs[i], assume_a="pos")
            estimate = row["base"]*np.exp(xs[i]@coef)
            cv.append(metrics(row, estimate)["relative_l1"])
        scores.append((float(np.mean(cv)), width, penalty, solve(a, b, assume_a="pos")))
    error, width, penalty, coef = min(scores, key=lambda x: x[0])
    return dict(width_km=width, ridge=penalty, seasonal=seasonal,
                leave_flight_out_l1=error, coefficients=coef.tolist())


def predict(row, fit):
    x = features(row, fit["width_km"], fit["seasonal"])
    return row["base"]*np.exp(x@fit["coefficients"])


def report():
    plan = json.loads((FOLDER/"selection.json").read_bytes())
    run = json.loads((FOLDER.parent/"column_2.5.json").read_bytes())
    model.require(run["sha256"] == model.canonical(run["fields"]), "Column changed")
    train, test = [[flight(FOLDER/n, run["fields"]) for n in plan["files"] if f"_{y}_" in n]
                   for y in (2024, 2025)]
    for group in (train, test):
        model.require(sorted(r["month"] for r in group) == list(range(1, 13)), "Monthly split")
        model.require(all(np.isfinite(r["uncertainty"]).all() for r in group), "Missing uncertainty")
    fits = {k: learn(train, s) for k, s in [("height", False), ("seasonal", True)]}
    scores = {}
    for row in test:
        values = {k: predict(row, f) for k, f in fits.items()}
        values.update(prior=row["prior"], base=row["base"])
        scores[row["name"]] = dict(bins=len(row["obs"]), top_km=float(row["z"][-1]),
                                   **{k: metrics(row, v) for k, v in values.items()})
    losses = {k: np.array([r[k]["relative_l1"] for r in scores.values()])
              for k in ["prior", "base", *fits]}
    # Sensitivity to flight composition only. Adjacent months may be correlated.
    rng = np.random.default_rng(20261212)
    indices = rng.integers(0, len(test), (10000, len(test)))
    gain = losses["base"]-losses["seasonal"]
    return dict(selection_sha256=sha((FOLDER/"selection.json").read_bytes()),
                fields_sha256=run["sha256"], sources={r["name"]: r["digest"] for r in train+test},
                training_year=2024, evaluation_year=2025, fits=fits, test=scores,
                mean_relative_l1={k: float(v.mean()) for k, v in losses.items()},
                seasonal_wins_over_physics=int(sum(gain > 0)),
                paired_flight_gain_percentiles_2p5_97p5=np.quantile(
                    gain[indices].mean(axis=1), [.025, .975]).tolist(),
                scope="Partial soundings at Boulder, no time-matched meteorology or kinetic validation")


if __name__ == "__main__":
    result = report()
    print(result["mean_relative_l1"], result["seasonal_wins_over_physics"])
    model.write_new(FOLDER/"holdout.json", result)
