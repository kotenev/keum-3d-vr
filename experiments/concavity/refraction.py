"""Test whether a power-law optical metric can be explained by ordinary near-surface air."""
import argparse
import json
from pathlib import Path
import zipfile
import numpy as np
from experiments.profiles import features
from .acquire import ROOT, sha, save
from .geometry import write_csv


def index(p, t, rh):
    """NIST B1, 633 nm only. Pressure kPa, temperature Celsius and RH percent."""
    if not (50 <= p <= 120 and 0 <= t <= 35 and 0 <= rh <= 100):
        return None
    return 1+7.86e-4*p/(273+t)-1.5e-11*rh*(t*t+160)


def pair(raw, k):
    flight, _ = features.parse(raw)
    lines = raw.decode("utf-8-sig").splitlines()
    first = flight["rows"][0]
    target = first["altitude_m"]+1000
    last = min(flight["rows"], key=lambda row: abs(row["altitude_m"]-target))
    if abs(last["altitude_m"]-target) > 60:
        return None

    def sample(row):
        rh = float(lines[row["source_line"]-1].split()[6])
        if row["pressure_Pa"] is None or row["temperature_K"] is None:
            return None
        return index(row["pressure_Pa"]/1000, row["temperature_K"]-273.15, rh)

    a, b = sample(first), sample(last)
    if a is None or b is None:
        return None
    lower, upper = [r["altitude_m"]/1000 for r in (first, last)]
    ratio = (6371-lower)/(6371-upper)
    return dict(lower_km=lower, upper_km=upper, n_lower=a, n_upper=b,
                air_ppm=1e6*(b/a-1), metric_ppm=1e6*(ratio**(1+k)-1),
                min_family_ppm=1e6*(ratio**1.25-1))


def run(folder):
    k = json.loads((ROOT/"holdout/fit.json").read_bytes())["kq"][0]
    source = features.SOURCE
    hashes = json.loads((source.parent/"sources.json").read_bytes())
    rows, skipped = [], []
    with zipfile.ZipFile(source) as arc:
        if sorted(arc.namelist()) != sorted(hashes):
            raise ValueError("Missing flights")
        for name in hashes:
            raw = arc.read(name)
            if sha(raw) != hashes[name]:
                raise ValueError(name)
            result = pair(raw, k)
            if result is None:
                skipped.append(name)
            else:
                rows.append(dict(file=name, **result))
    summary = dict(source=sha(source.read_bytes()), k=k, accepted=len(rows), unavailable=len(skipped),
                   decreasing=sum(r["air_ppm"] < 0 for r in rows),
                   below_min_family=sum(r["air_ppm"] < r["min_family_ppm"] for r in rows),
                   nist="https://emtoolbox.nist.gov/Wavelength/Documentation.asp#AppendixB")
    for key in ("air_ppm", "metric_ppm", "min_family_ppm"):
        values = [r[key] for r in rows]
        summary[key] = dict(min=min(values), median=float(np.median(values)), max=max(values))
    print(summary)
    folder.mkdir(exist_ok=True, parents=True)
    write_csv(folder/"index.csv", rows)
    save(folder/"index.json", dict(summary, excluded=skipped))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=ROOT)
    run(parser.parse_args().folder)
