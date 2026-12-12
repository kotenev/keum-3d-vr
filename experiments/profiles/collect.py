"""Frozen monthly benchmark plus an untouched year of NOAA Boulder soundings."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import argparse
import json
import re
import subprocess
import zipfile

from research_tools.atmosphere_ozonesonde import BASE, sha
from experiments.ozone.acquire import FOLDER

ROOT = Path("data/ozone_profiles_2026-12-12")
CACHE = Path("build/ozone-raw")
PLAN = ROOT/"selection.json"
SOURCE = ROOT/"boulder.zip"
NAME = r"bu\d+_20(?:1[6-9]|2[0-6])_\d\d_\d\d_\d\d\.l100"


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x") as f:
        json.dump(data, f, indent=2, allow_nan=False)
        f.write("\n")


def prepare():
    raw = Path("build/boulder2.html").read_bytes()
    old = json.loads((FOLDER/"selection.json").read_bytes())
    if sha(raw) != old["listing_sha256"]:
        raise ValueError("Different listing")
    files = sorted(set(re.findall(NAME, raw.decode())), key=lambda s: (s.split("_", 1)[1], s))
    assert set(old["files"]) <= set(files)
    save(PLAN, dict(url=BASE, listing_sha256=sha(raw), files=files,
                    previous_2025=[s for s in old["files"] if "_2025_" in s],
                    selection="All named L100 files 2016 through 2026 in the frozen listing",
                    fit="2016-2022", tune="2023-2024", refit="2016-2024",
                    retest="2025, including the earlier twelve flights", unseen="2026, no refit",
                    objective="mean across flights of sum absolute errors / sum observed geometric column",
                    conditions=["height and date only", "same-flight non-ozone meteorology"],
                    exclusions="Acquisition/format failure, incompatible identity, no usable ozone bins or zero observed column. Report all exclusions."))


def fetch(name):
    if not re.fullmatch(NAME, name):
        raise ValueError(name)
    path = CACHE/name
    if not path.exists():
        local = FOLDER/name
        try:
            raw = local.read_bytes() if local.exists() else subprocess.check_output(
                ["curl", "-fLsS", "--http1.1", "--max-time", "25", "--retry", "2",
                 "--retry-all-errors", BASE+name])
        except subprocess.CalledProcessError:
            print("failed", name, flush=True)
            return name
        if b"SkySonde" not in raw or len(raw)>250_000:
            print("check format", name, raw[:50], flush=True)
            return name
        with path.open("xb") as f:
            f.write(raw)
    return None


def acquire():
    files = json.loads(PLAN.read_bytes())["files"]
    CACHE.mkdir(parents=True, exist_ok=True)
    failed = []
    with ThreadPoolExecutor(3) as pool:
        for i, err in enumerate(pool.map(fetch, files)):
            if err:
                failed.append(err)
            if not i % 25:
                print(i, "of", len(files), flush=True)
    print("Missing", len(failed), flush=True)


def pack():
    files = json.loads(PLAN.read_bytes())["files"]
    missing = [n for n in files if not (CACHE/n).exists()]
    if missing:
        raise ValueError(missing)
    hashes = {}
    with zipfile.ZipFile(SOURCE, "x") as archive:
        for name in files:
            raw = (CACHE/name).read_bytes()
            hashes[name] = sha(raw)
            archive.writestr(zipfile.ZipInfo(name), raw, compress_type=zipfile.ZIP_DEFLATED)
    save(ROOT/"sources.json", hashes)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["prepare", "acquire", "pack"])
    {"prepare": prepare, "acquire": acquire, "pack": pack}[parser.parse_args().command]()
