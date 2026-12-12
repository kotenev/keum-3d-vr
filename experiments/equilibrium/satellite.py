"""Archive independent monthly KNMI fields for a fixed ten-year seasonal reference."""

import argparse
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from experiments.discrimination.solar import as_csv
from experiments.persistent import read, save, sha

from . import ROOT

DIR = ROOT / "msr2"
CSV = Path("mkdocs/assets/equilibrium-msr2-2026-12-12.csv")
URL = "https://d1qb6yzwaaq4he.cloudfront.net/protocols/o3field/msr2/"
KEYS = [f"{year}{month:02d}" for year in range(2015, 2025) for month in range(1, 13)]
PLAN = {
    "years": [2015, 2024],
    "source": "10.21944/temis-ozone-msr2",
    "url": URL,
    "rule": "Monthly total column. All 120 months. Area weights from latitude edges clipped at poles. Require complete coverage. Equal year climatology. Compare 12 monthly global means, non-leap calendar and MAE. Compare day 1096-1460, separately report 1096-1186, no parameter adjustment.",
}


def path(key):
    return DIR / f"o3col{key}aver.hdf"


def fetch(key):
    f = path(key)
    if f.exists():
        return
    url = URL + key[:4] + "/" + f.name
    raw = subprocess.check_output(["curl", "-fLsS", "--retry", "2", "--max-time", "30", url])
    if not raw.startswith(b"\x0e\x03\x13\x01"):
        raise ValueError(url)
    with f.open("xb") as out:
        out.write(raw)
    print(key, len(raw), flush=True)


def field(key):
    from pyhdf.SD import SD

    f = SD(str(path(key)))
    try:
        meta = f.attributes()
        if (
            meta["Ozone_field_date"] != [int(key[:4]), int(key[4:])]
            or meta["Latitude_range"] != [-90.0, 90.0]
            or meta["Units"] != "Dobson units"
            or meta["Data_created_by"] not in ("TM3-DAM (version 3.3)", "TM3-DAM (version 3.3) / MSR-2")
            or meta["Latitude_step"] != 0.5
            or meta["Longitude_step"] != 0.5
        ):
            raise ValueError(key)
        o3 = f.select("Average_O3_column")[:].astype(float)
        if o3.shape != (361, 720) or o3.min() < 0 or not np.isfinite(o3).all():
            raise ValueError("Incomplete map")
        return o3
    finally:
        f.end()


def weights():
    edges = np.r_[-90.0, np.arange(-89.75, 90.0, 0.5), 90.0]
    return np.diff(np.sin(np.deg2rad(edges))) / 2


def extract():
    if read("plan.json", DIR) != PLAN:
        raise ValueError("Protocol changed")
    rows = []
    for key in KEYS:
        v = field(key)
        # Zero is the documented missing-data code. No partial field is
        # converted to a global mean. Keep all dates and the uncovered area.
        missing = weights() @ (v == 0).mean(1)
        rows.append(
            {
                "month": key,
                "sha256": sha(path(key).read_bytes()),
                "missing_area": missing,
                "DU": weights() @ v.mean(1) if missing == 0 else None,
            }
        )
    return as_csv(rows)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("step", choices=("plan", "fetch", "extract"))
    stage = cli.parse_args().step
    if stage == "plan":
        save(DIR / "plan.json", PLAN)
    elif stage == "fetch":
        if read("plan.json", DIR) != PLAN:
            raise ValueError("Protocol missing")
        with ThreadPoolExecutor(3) as pool:
            list(pool.map(fetch, KEYS))
    else:
        text = extract()
        with CSV.open("x") as f:
            f.write(text)
