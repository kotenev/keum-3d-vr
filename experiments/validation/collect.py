"""Preserve station listings, locked matching rules, raw files and digests."""

import re
import subprocess
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from experiments.persistent import read, save, sha

from . import ROOT

BASE = "https://gml.noaa.gov/aftp/data/ozwv/Ozonesonde/"
STATIONS = (
    "Hilo, Hawaii",
    "Trinidad Head, California",
    "Pago Pago, American Samoa",
    "Huntsville, Alabama",
    "South Pole, Antartica",
)
CACHE = Path("build/validation-sondes")
FOLDER = ROOT / "sondes"
TARGETS = (91, 128, 256, 365)
PATTERN = r"([a-zA-Z0-9_-]+_2025_\d\d_\d\d_\d\d\.l100)"


def url(station):
    return BASE + station.replace(" ", "%20") + "/100%20Meter%20Average%20Files/"


def get(task):
    link, path = task
    if path.exists():
        return
    for u in dict.fromkeys((link, link.replace(",", "%2C"))):
        try:
            raw = subprocess.check_output(["curl", "-fLsS", "--http1.1", "--max-time", "20", u])
        except subprocess.CalledProcessError:
            continue
        if not (b"SkySonde" in raw if path.suffix == ".l100" else b"href=" in raw):
            continue
        with path.open("xb") as f:
            f.write(raw)
        print(path.name, len(raw), flush=True)
        return
    print("Unavailable", path.name, flush=True)


def listings():
    CACHE.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(3) as pool:
        list(pool.map(get, [(url(s), CACHE / f"{i}.html") for i, s in enumerate(STATIONS)]))


YEARS = (2025, 2023, 2025, 2019, 2025)


def design(folder):
    sources, hashes = {}, {}
    for i, (station, year) in enumerate(zip(STATIONS, YEARS, strict=True)):
        raw = (folder / f"{i}.html").read_bytes()
        hashes[station] = sha(raw)
        files = sorted(
            set(re.findall('href="' + PATTERN.replace("2025", str(year)) + '"', raw.decode()))
        )
        if not files:
            raise ValueError(station)
        for file in files:
            day = datetime.strptime(file[-18:-5], "%Y_%m_%d_%H").timetuple().tm_yday
            nearest = min(TARGETS, key=lambda x: abs((day - x + 182) % 365 - 182))
            sources[file] = {
                "station": station,
                "year": year,
                "day": day,
                "url": url(station) + file,
                "nearest": nearest,
                "offset": (day - nearest + 182) % 365 - 182,
            }
    return {
        "years": list(YEARS),
        "listings": hashes,
        "sources": sources,
        "ozone": "Compare both unmodified area cells at end of nearest model day 91,128,256,365; circular window +/-10 days. Observed 100 m averages over 5-25 km with at least 90% coverage per 2.5 km layer. Mean across flights of column-weighted absolute profile error. Repeat day 91 at 456. No fitting.",
        "optical": "First full bin above station, and 1000 m higher. Require valid NIST B1 domain at both ends. Test n ratio for r^-2 and nominal k>=0.25, 633 nm. Sensitivity +/-1 kPa, 1 K, 10 RH points, 100 m per level plus 0.15 ppm per index, restricted to domain.",
        "exclusion": "Retain failures and report counts separately for each diagnostic.",
    }


def plan():
    for i in range(len(STATIONS)):
        path = FOLDER / f"{i}.html"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as f:
            f.write((CACHE / path.name).read_bytes())
    spec = design(FOLDER)
    save(FOLDER / "plan.json", spec)
    print(len(spec["sources"]))


def frozen():
    config = read("plan.json", FOLDER)
    if config != design(FOLDER):
        raise ValueError("Sounding plan mismatch")
    return config["sources"]


def fetch():
    tasks = [(r["url"], CACHE / k) for k, r in frozen().items()]
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(get, tasks))


def pack():
    hashes = {}
    with zipfile.ZipFile(FOLDER / "profiles.zip", "x") as archive:
        for name in frozen():
            if not (CACHE / name).exists():
                raise FileNotFoundError(name)
            raw = (CACHE / name).read_bytes()
            hashes[name] = sha(raw)
            archive.writestr(zipfile.ZipInfo(name), raw, compress_type=zipfile.ZIP_DEFLATED)
    save(FOLDER / "sources.json", hashes)


if __name__ == "__main__":
    import argparse

    cli = argparse.ArgumentParser(description=__doc__)
    stages = {"listings": listings, "plan": plan, "fetch": fetch, "pack": pack}
    cli.add_argument("stage", choices=stages)
    stages[cli.parse_args().stage]()
