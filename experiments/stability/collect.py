"""Hold out station-years disjoint from the five-station comparison."""

import argparse
import re
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from experiments.persistent import read, save, sha
from experiments.validation import collect as old

from . import ROOT

CACHE = Path("build/stability-sondes")
D = ROOT / "sondes"
YEARS = (2026, 2022, 2026, 2017, 2026)
TARGETS = (128, 256, 365)


def design():
    sources = {}
    previously = old.frozen()
    for i, (site, y) in enumerate(zip(old.STATIONS, YEARS, strict=True)):
        values = (old.FOLDER / f"{i}.html").read_text()
        names = set(re.findall('href="' + old.PATTERN.replace("2025", str(y)) + '"', values))
        if not names or names.intersection(previously):
            raise ValueError("Check station/year separation")
        for file in sorted(names):
            day = datetime.strptime(file[-18:-5], "%Y_%m_%d_%H").timetuple().tm_yday
            target = min(TARGETS, key=lambda t: abs((day - t + 182) % 365 - 182))
            offset = (day - target + 182) % 365 - 182
            if abs(offset) <= 10:
                sources[file] = {
                    "station": site,
                    "day": day,
                    "target": target,
                    "offset": offset,
                    "url": old.url(site) + file,
                }
    return {
        "years": list(YEARS),
        "sources": sources,
        "selection": "All files within 10 circular days. 5-25 km with 90% coverage per layer. Report missing or invalid observations.",
        "score": "Mean flight sum of absolute layer errors divided by measured partial column. Also equal station weights. No fit.",
        "comparison": "Same 821 start, deposited model vs vertically limited at days 858 and 986. At 1095 compare to baseline. No extrapolation.",
    }


def selection():
    s = read("plan.json", D)
    if s != design():
        raise ValueError("Selection changed")
    return s["sources"]


def plan():
    s = design()
    save(D / "plan.json", s)
    print(len(s["sources"]), next(iter(s["sources"].values())))


def fetch():
    CACHE.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(3) as pool:
        list(pool.map(old.get, [(r["url"], CACHE / f) for f, r in selection().items()]))


def pack():
    hashes = {}
    with zipfile.ZipFile(D / "observations.zip", "x") as archive:
        for name in selection():
            f = CACHE / name
            if not f.exists():
                hashes[name] = None
                continue
            raw = f.read_bytes()
            hashes[name] = sha(raw)
            archive.writestr(zipfile.ZipInfo(name), raw, compress_type=zipfile.ZIP_DEFLATED)
    save(D / "hashes.json", hashes)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    steps = {"plan": plan, "fetch": fetch, "pack": pack}
    cli.add_argument("stage", choices=steps)
    steps[cli.parse_args().stage]()
