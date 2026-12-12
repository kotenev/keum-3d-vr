"""Out-of-year solar projection check with frozen 2024 coefficients and paired dates."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
import argparse
import csv
import numpy as np
from experiments.concavity import acquire, holdout, geometry
from experiments.concavity.trajectory import bent
from experiments.persistent import save, read, sha
from . import ROOT

CACHE = Path("build/diurnal-surfrad-2023")
FOLDER = ROOT/"observations"
MODELS = ("exterior", "inverse", "affine", "offset", "quadratic")


def design():
    plan = acquire.design()
    plan["sources"] = {}
    for month in range(1, 13):
        d = date(2023, month, 15)
        for site in acquire.SITES:
            name = site+d.strftime("%y%j")+".dat"
            plan["sources"][name] = dict(site=site, date=d.isoformat(), url=acquire.BASE+site+"/2023/"+name)
    plan.update(primary="Paired mean absolute GHI residual over all qualifying blocks in 2023",
                secondary="Paired 2023 date-cluster bootstrap of inverse minus each comparator, days won, leave-site-out",
                fit_sha256=sha((holdout.FOLDER/"fit.json").read_bytes()),
                seed=12122026, draws=20000, controls=list(MODELS))
    return plan


def frozen(folder):
    plan = read("plan.json", folder)
    if plan != design():
        raise ValueError("Frozen plan mismatch")
    return plan


def fetch(folder):
    CACHE.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(3) as pool:
        list(pool.map(lambda item: acquire.fetch(item, CACHE), frozen(folder)["sources"].items()))


def score(rows, plan):
    dates = sorted({row["utc"][:10] for row in rows})
    days = np.array([dates.index(row["utc"][:10]) for row in rows])
    sites = np.array([row["site"] for row in rows])
    errors = np.array([[abs(r[k]-r["observed"])*r["dni"] for k in MODELS] for r in rows])
    sums = np.stack([errors[days == d].sum(0) for d in range(len(dates))])
    counts = np.bincount(days)
    draw = np.random.default_rng(plan["seed"]).integers(len(dates), size=(plan["draws"], len(dates)))
    boots = sums[draw].sum(1)/counts[draw].sum(1)[:, None]
    contrasts = {}
    for i, key in enumerate(MODELS):
        if key == "inverse":
            continue
        diff = errors[:, 1]-errors[:, i]
        contrasts[key] = dict(mean=float(diff.mean()), interval=np.quantile(boots[:, 1]-boots[:, i], [.025, .975]).tolist(),
                              wins=int((sums[:, 1] < sums[:, i]).sum()),
                              leave_site_out={s: float(diff[sites != s].mean()) for s in sorted(set(sites.tolist()))})
    return dict(blocks=len(rows), dates=len(dates), stations=sorted(set(sites.tolist())),
                mae_W_m2=dict(zip(MODELS, errors.mean(0).tolist())), contrast_W_m2=contrasts)


def predict(folder):
    plan = frozen(folder)
    fit = holdout.verified_fit()
    rows = list(geometry.records(plan, folder))
    for r in rows:
        x = r["exterior"]
        r.update(inverse=bent(x, *fit["kq"]), affine=np.polyval(fit["affine"], x),
                 offset=x+fit["offset"], quadratic=x+fit["quadratic"]*(1-x*x))
    return rows


def evaluate(folder):
    plan = frozen(folder)
    rows = predict(folder)
    geometry.write_csv(folder/"blocks.csv", rows)
    save(folder/"scores.json", score(rows, plan))


def check(folder):
    plan = frozen(folder)
    with (folder/"blocks.csv").open() as f:
        rows = list(csv.DictReader(f))
    for row in rows:
        for key in ("observed", "dni", *MODELS):
            row[key] = float(row[key])
    if score(rows, plan) != read("scores.json", folder):
        raise ValueError("Observation score mismatch")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["plan", "fetch", "pack", "evaluate", "check"])
    parser.add_argument("--folder", type=Path, default=FOLDER)
    args = parser.parse_args()
    if args.command == "plan":
        save(args.folder/"plan.json", design())
    elif args.command == "fetch":
        fetch(args.folder)
    elif args.command == "pack":
        plan = frozen(args.folder)
        if not all((CACHE/f).is_file() for f in plan["sources"]):
            raise ValueError("Missing station-day")
        acquire.pack(args.folder, CACHE, plan)
    elif args.command == "evaluate":
        evaluate(args.folder)
    else:
        check(args.folder)
