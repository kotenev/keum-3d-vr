"""Frozen SURFRAD solar geometry comparison. Neither NOAA zenith nor net solar is an input."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path
import json
import subprocess
import zipfile

from experiments.profiles.collect import save, sha

ROOT = Path("data/concavity_2026-12-12")
CACHE = Path("build/geometry-noaa")
BASE = "https://gml.noaa.gov/aftp/data/radiation/surfrad/"
SITES = ("bon", "fpk", "gwn", "tbl", "dra", "psu", "sxf")
DATES = [date(2024,m,d)+timedelta(days=i) for m,d in ((3,20),(6,21),(9,22),(12,21)) for i in range(2)]
PLAN = ROOT/"design.json"
RAW = ROOT/"surfrad.zip"


def design():
    sources = {}
    for day in DATES:
        for site in SITES:
            name = site+day.strftime("%y%j")+".dat"
            sources[name] = dict(site=site, date=day.isoformat(), url=BASE+site+"/2024/"+name)
    return dict(sources=sources, channels=["dw_solar","diffuse","direct_n"],
                qc=0, min_direct=300, block_minutes=5, min_valid_per_block=5,
                max_relative_range_direct=.12, orbit_ratio=.57*17/29, radius_km=6371.,
                observer_km=.002, atmosphere_km=120., allowed_offset_wm2=20.,
                allowed_relative=.05, angle_slack_deg=1.,
                primary="Test lower bound for all straight rays from the laboratory orbit, regardless of phase. Use cosine of zenith from three sensors.",
                secondary="Exterior predictions from astronomy.ephemeris only. Sensitivity to arbitrary internal radius, and a common source across simultaneous sites.",
                exclusions="Reject bad or missing channels and incomplete or unstable blocks. Preserve the unbounded measured ratio. No screening by agreement.")


def fetch(task, cache=CACHE):
    name, src = task
    path = cache/name
    if not path.exists():
        try:
            raw = subprocess.check_output(["curl","-fLsS","--http1.1","--retry","2",
                                           "--retry-all-errors","--max-time","25",src["url"]])
        except subprocess.CalledProcessError:
            print("Unavailable", name, flush=True)
            return
        if not (200 < len(raw) < 2000000) or b"<html" in raw.lower():
            raise ValueError(f"Unexpected bytes in {name}")
        with path.open("xb") as f:
            f.write(raw)
    print(name, path.stat().st_size, flush=True)


def acquire():
    plan = json.loads(PLAN.read_bytes())
    if plan != design():
        raise ValueError("Source plan changed")
    CACHE.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(3) as pool:
        list(pool.map(fetch, plan["sources"].items()))


def pack(folder=ROOT, cache=CACHE, plan=None):
    hashes = {}
    with zipfile.ZipFile(folder/RAW.name, "x") as archive:
        for name in (plan or design())["sources"]:
            path = cache/name
            if path.exists():
                raw = path.read_bytes()
                archive.writestr(zipfile.ZipInfo(name), raw, compress_type=zipfile.ZIP_DEFLATED)
                hashes[name] = sha(raw)
    save(folder/"sources.json", hashes)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["plan","fetch","pack"])
    {"plan": lambda: save(PLAN, design()), "fetch": acquire, "pack": pack}[parser.parse_args().command]()
