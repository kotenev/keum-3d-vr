"""Chronological selection of two nonnegative predictors and an L1-optimal convex blend."""
import argparse
from itertools import combinations
from pathlib import Path
import json
import numpy as np
from sklearn.ensemble import ExtraTreesRegressor, HistGradientBoostingRegressor
from threadpoolctl import threadpool_limits

from .collect import ROOT, PLAN, save, sha
from .features import read_years

SEED = 12062026
CANDIDATES = ("smooth", "median", "trees", "boost")
MODES = ("calendar", "weather")
SCALE = 10**10


def pack(rows):
    x = np.concatenate([r.x for r in rows])
    y = np.concatenate([r.measured for r in rows])
    w = np.concatenate([np.full(len(r.measured), 1/r.measured.sum()) for r in rows])
    return x, y, w


def predict(train, target, mode, method):
    x, y, w = pack(train)
    test = np.concatenate([r.x for r in target])
    if mode == "calendar":
        x, test = x[:, :3], test[:, :3]
    elif mode != "weather":
        raise ValueError(mode)
    if method == "trees":
        estimator = ExtraTreesRegressor(n_estimators=96, min_samples_leaf=65, max_features=.78,
                                        random_state=SEED, n_jobs=3)
    else:
        loss, leaves, rounds = {"smooth": ("absolute_error", 12, 150),
                                "median": ("absolute_error", 31, 220),
                                "boost": ("squared_error", 23, 170)}[method]
        estimator = HistGradientBoostingRegressor(loss=loss, learning_rate=.075,
            max_leaf_nodes=leaves, max_iter=rounds, min_samples_leaf=80,
            random_state=SEED, early_stopping=False, l2_regularization=.3)
    estimator.fit(x, y, sample_weight=w/w.mean())
    result = estimator.predict(test)
    if not np.all(np.isfinite(result)):
        raise ArithmeticError("Nonfinite prediction")
    return np.maximum(result, 0.)


def mixture(a, b, y, weight):
    # Minimize sum w |a + t(b-a) - y|. Breakpoints carry mass w |b-a|.
    delta = b-a
    active = delta != 0
    if not active.any():
        return 0.
    crossing = (y-a)[active]/delta[active]
    mass = weight[active]*abs(delta[active])
    order = np.argsort(crossing)
    j = np.searchsorted(np.cumsum(mass[order]), mass.sum()*.5)
    return float(np.clip(crossing[order[j]], 0., 1.))


def blend(a, b, t):
    if not 0 <= t <= 1:
        raise ValueError("Nonconvex combination")
    return (1-t)*a+t*b


def select(train, validation):
    if not (max(r.year for r in train) < min(r.year for r in validation)
            and max(r.year for r in validation) < 2025):
        raise ValueError("Wrong selection years")
    _, y, w = pack(validation)
    chosen = {}
    for mode in MODES:
        forecasts, scores = {}, []
        for method in CANDIDATES:
            forecasts[method] = predict(train, validation, mode, method)
            print("trained", mode, method, flush=True)
        for left, right in combinations(CANDIDATES, 2):
            a, b = forecasts[left], forecasts[right]
            t = mixture(a, b, y, w)
            error = float(np.dot(abs(blend(a, b, t)-y), w)/len(validation))
            scores.append(dict(left=left, right=right, weight=t, validation_l1=error))
        chosen[mode] = dict(best=min(scores, key=lambda x: x["validation_l1"]), pairs=scores,
                            individual={k: float(w@abs(v-y)/len(validation)) for k, v in forecasts.items()})
    return dict(models=chosen, seed=SEED, source_index=sha((ROOT/"sources.json").read_bytes()),
                selection=sha(PLAN.read_bytes()), implementation=sha(Path(__file__).read_bytes()),
                features=sha(Path(__file__).with_name("features.py").read_bytes()),
                n_train=len(train), n_validation=len(validation))


def refit(design, train, target):
    if max(r.year for r in train) >= 2025 or min(r.year for r in target) < 2025:
        raise ValueError("Holdout overlap")
    result = {}
    for mode in MODES:
        best = design["models"][mode]["best"]
        a, b = best["left"], best["right"]
        t = best["weight"]
        x = predict(train, target, mode, a) if t != 1 else None
        y = predict(train, target, mode, b) if t != 0 else None
        result[mode] = x if t == 0 else y if t == 1 else blend(x, y, t)
    return result


def evaluate(design, folder):
    train = read_years(range(2016, 2025))
    target = read_years((2025, 2026))
    pred = refit(design, train, target)
    actual = np.concatenate([r.measured for r in target])
    old = np.concatenate([r.old for r in target])
    # Publish fixed-point predictions and observations in units of 10^10 m^-2.
    table = np.column_stack((actual, old, pred["calendar"], pred["weather"]))
    if not np.isfinite(table).all() or np.min(table) < 0 or np.max(table) >= 1e6:
        raise ArithmeticError("Invalid prediction")
    table = np.rint(table*SCALE).astype(np.int64)
    with (folder/"predictions.txt").open("x") as f:
        start = 0
        for r in target:
            stop = start+len(r.measured)
            f.write(f"{r.name} {stop-start}\n")
            np.savetxt(f, table[start:stop], fmt="%d")
            start = stop


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("select", "evaluate"))
    parser.add_argument("--folder", type=Path, default=ROOT)
    args = parser.parse_args()
    choice = args.folder/"design.json"
    with threadpool_limits(limits=1):
        if args.stage == "select":
            save(choice, select(read_years(range(2016, 2023)), read_years([2023, 2024])))
        else:
            design = json.loads(choice.read_bytes())
            for key, path in (("implementation", Path(__file__)), ("features", Path(__file__).with_name("features.py")),
                              ("source_index", ROOT/"sources.json"), ("selection", PLAN)):
                if sha(path.read_bytes()) != design[key]:
                    raise ValueError(f"{key} changed")
            evaluate(design, args.folder)
