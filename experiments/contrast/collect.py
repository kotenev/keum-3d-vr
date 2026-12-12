"""Prespecify untouched station-years, scoring and negative controls."""

import argparse
import re
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from experiments.persistent import read, save, sha
from experiments.stability import collect as prior
from experiments.validation import collect as old

from . import ROOT

CACHE = Path("build/contrast-sondes")
D = ROOT / "sondes"
YEARS = ((2019, 2021), (2019, 2021), (2019, 2021), (2015, 2016), (2019, 2021))


def design(confirmation=False):
    sources = {}
    previously = set(old.frozen()) | set(prior.selection())
    schedule = YEARS
    if confirmation:
        previously.update(selection())
        schedule = ((2024,), (2024,), (2024,), (2018,), (2024,))
    for i, (site, years) in enumerate(zip(old.STATIONS, schedule, strict=True)):
        values = (old.FOLDER / f"{i}.html").read_text()
        for y in years:
            names = set(re.findall('href="' + old.PATTERN.replace("2025", str(y)) + '"', values))
            if not names or names.intersection(previously):
                raise ValueError("Check station/year separation")
            for file in sorted(names):
                day = datetime.strptime(file[-18:-5], "%Y_%m_%d_%H").timetuple().tm_yday
                if day <= 90:
                    sources[file] = {"station": site, "day": day, "year": y, "url": old.url(site) + file}
    doc = {
        "years": [list(v) for v in schedule],
        "sources": sources,
        "selection": "All named L100 profiles, ordinal days 1 to 90. Verify station/date and require 90% coverage of each 2.5 km layer, 5 to 25 km. Retain exclusions.",
        "clock": "Model day 1096.0 corresponds to Jan 1 12:00 UTC. Linear interpolation between hourly snapshots using recorded launch time. Same seasonal trajectory across years.",
        "primary": "Equal station weight on full-strength paired flight loss difference (inverse minus outside). Loss = sum absolute partial-layer differences divided by observed partial column, containing grid cell, polar zonal mean. No fit.",
        "sensitivity": "Flight weighting, station deletion, exact paired site sign flips, resample entire sites. Also compare shape, half limiter, crossed illumination at both fixed initial states, noon and 12-hour phase-shift diagnostics.",
        "scope": "No optimization on observations. A tighter profile alone cannot identify geometry.",
    }
    if confirmation:
        doc["calibration"] = (
            "Use the two earlier years per station for training only. Compare the station mean layer "
            "density baseline to multiplicative correction (observed / model mean layer densities) "
            "and its convex blend with baseline. One shared blend coefficient chosen by two-way "
            "year transfer on training data, equal sites and geometries, L1, smallest minimizer. "
            "Evaluate on all eligible new profiles, no refitting. Report containing cell and bilinear "
            "grid samples, primary raw contrast remains containing cell. Report each method separately."
        )
    return doc


def folder(confirmation):
    return ROOT / "confirmation" if confirmation else D


def selection(confirmation=False):
    doc = read("plan.json", folder(confirmation))
    if doc != design(confirmation):
        raise ValueError("Selection changed")
    return doc["sources"]


def plan(confirmation):
    s = design(confirmation)
    save(folder(confirmation) / "plan.json", s)
    print(len(s["sources"]), next(iter(s["sources"].values())))


def fetch(confirmation):
    CACHE.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(3) as pool:
        list(pool.map(old.get, [(r["url"], CACHE / f) for f, r in selection(confirmation).items()]))


def pack(confirmation):
    directory = folder(confirmation)
    hashes = {}
    with zipfile.ZipFile(directory / "observations.zip", "x") as archive:
        for name in selection(confirmation):
            f = CACHE / name
            if not f.exists():
                hashes[name] = None
                continue
            raw = f.read_bytes()
            hashes[name] = sha(raw)
            archive.writestr(zipfile.ZipInfo(name), raw, compress_type=zipfile.ZIP_DEFLATED)
    save(directory / "hashes.json", hashes)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    steps = {"plan": plan, "fetch": fetch, "pack": pack}
    cli.add_argument("stage", choices=steps)
    cli.add_argument("--confirmation", action="store_true")
    args = cli.parse_args()
    steps[args.stage](args.confirmation)
