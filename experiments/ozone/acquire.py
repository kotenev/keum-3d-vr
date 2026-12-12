"""Fetch the preselected monthly files from the same public NOAA directory."""
from pathlib import Path
import json
import re
import subprocess

from research_tools.atmosphere_ozonesonde import BASE, sha

FOLDER = Path("data/ozone_adaptive_2026-12-12/sondes")


def selected(raw):
    names = set(re.findall(r"bu\d+_202[45]_\d\d_\d\d_\d\d\.l100", raw.decode()))
    flights = sorted(names, key=lambda s: (s.split("_", 1)[1], s))
    return [next(f for f in flights if f"_{y}_{m:02}_" in f)
            for y in [2024, 2025] for m in range(1, 13)]


if __name__ == "__main__":
    plan = json.loads((FOLDER/"selection.json").read_bytes())
    for name in plan["files"]:
        if not re.fullmatch(r"bu\d+_202[45]_\d\d_\d\d_\d\d\.l100", name):
            raise ValueError(name)
        path = FOLDER/name
        if not path.exists():
            raw = subprocess.check_output(["curl", "-fLsS", "--http1.1", "--max-time", "25",
                                           "--retry", "2", "--retry-all-errors", BASE+name])
            if len(raw) < 4000 or b"<html" in raw.lower():
                raise ValueError(name)
            with path.open("xb") as file:
                file.write(raw)
        print(name, sha(path.read_bytes()), flush=True)
