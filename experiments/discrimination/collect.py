"""Fix a new station/date test and all parameters before acquiring the measurements."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from experiments.concavity import acquire
from experiments.seasonal import ROOT as PREVIOUS
from experiments.seasonal import geometry
from experiments.persistent import save, sha, read
from . import ROOT

CACHE = Path("build/surfrad-2022")
FOLDER = ROOT/"observations"


def design():
    plan = acquire.design()
    sources = {}
    for month in range(1, 13):
        for day in (7, 22):
            d = date(2022, month, day)
            for site in acquire.SITES:
                name = site+d.strftime("%y%j")+".dat"
                sources[name] = dict(site=site, date=d.isoformat(), url=acquire.BASE+site+"/2022/"+name)
    prior = read("geometry.json", PREVIOUS)
    return dict(sources=sources, channels=plan["channels"], qc=0, min_direct=300, block_minutes=5,
                min_valid_per_block=5, max_relative_range_direct=.12, allowed_offset_wm2=20.,
                allowed_relative=.05, angle_slack_deg=1., prior=sha((PREVIOUS/"geometry.json").read_bytes()),
                training=sha(geometry.INPUTS[2024].read_bytes()), fixed_q=prior["q"],
                site_q=prior["2023"]["cross_fitted_q"],
                primary="Paired mean absolute flux error of 2024 cross-fitted inversion minus quadratic",
                secondary="Affine exterior, fixed q, per-site and quarterly contrasts. No calibration on 2022.",
                intervals="20000 paired draws of whole dates with replacement", seed=20261212,
                horizon="At least two successive valid one-minute direct readings at or above threshold, both minute endpoints below the predicted direct-light horizon",
                dni_thresholds=[20., 50., 100.], angle_allowance_deg=[0., .5, 1.],
                exclusions="Require entire station-day archive; no selection on residual or agreement.")


def frozen(folder=FOLDER):
    plan = read("plan.json", folder)
    if plan != design():
        raise ValueError("Frozen plan mismatch")
    return plan


def fetch(folder):
    sources = frozen(folder)["sources"]
    CACHE.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda item: acquire.fetch(item, CACHE), sources.items()))
    if not all((CACHE/f).is_file() for f in sources):
        raise RuntimeError("Missing station-day")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("stage", choices=("plan", "fetch", "pack"))
    cli.add_argument("--folder", type=Path, default=FOLDER)
    opt = cli.parse_args()
    if opt.stage == "plan":
        save(opt.folder/"plan.json", design())
    elif opt.stage == "fetch":
        fetch(opt.folder)
    else:
        plan = frozen(opt.folder)
        if not all((CACHE/f).is_file() for f in plan["sources"]):
            raise ValueError("Missing station-day")
        acquire.pack(opt.folder, CACHE, plan)
