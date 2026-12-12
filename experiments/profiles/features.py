"""Preserve the previous observation operator. Build predictors without ozone channels."""
from dataclasses import dataclass
from datetime import datetime
import json
import zipfile
import numpy as np
from experiments.ozone import holdout
from .collect import FOLDER, PLAN, ROOT, SOURCE, sha

pilot = holdout.coords.pilot


@dataclass
class Sounding:
    name: str
    x: np.ndarray
    measured: np.ndarray
    old: np.ndarray
    physical: np.ndarray
    variant: str

    @property
    def year(self):
        return int(self.name.split("_")[1])


def parse(raw):
    # A second SkySonde layout shares all first 13 columns and replaces the
    # uncertainty column with two hygrometer channels. Never use these as QC.
    lines = raw.decode("utf-8-sig").splitlines()
    header = pilot.HEADER.removesuffix(" O3 Uncert")+" Ftemp Water"
    units = pilot.UNITS.removesuffix(" %")+" C ppmv"
    for i, line in enumerate(lines):
        if " ".join(line.split()) == header:
            if " ".join(lines[i+1].split()) != units:
                raise ValueError("Unexpected hygrometer units")
            lines[i:i+2] = [pilot.HEADER, pilot.UNITS]
            for j in range(i+2, len(lines)):
                parts = lines[j].split()
                if parts:
                    if len(parts) != 15:
                        raise ValueError("Unexpected hygrometer row")
                    lines[j] = " ".join(parts[:13]+["999"])
            return pilot.parse_l100("\n".join(lines).encode()), "hygrometer"
    return pilot.parse_l100(raw), "standard"


def predictors(z, day, altitude, pressure, temp, humidity):
    """z is geometric km. Upper-air predictors sampled in the reported coordinate."""
    d = datetime.fromisoformat(day)
    phase = 2*np.pi*(d.timetuple().tm_yday-1)/365.25
    out = [z, np.full_like(z, np.sin(phase)), np.full_like(z, np.cos(phase))]
    h = altitude
    def sampled(v, lower, upper):
        valid = (lower < v) & (v < upper)
        if not valid.any():
            return lambda x: np.full_like(x, (lower+upper)/2)
        return lambda x: np.interp(x, h[valid], v[valid])
    t = sampled(temp, 123, 353)
    rh = sampled(humidity, -1, 101)
    p = sampled(pressure, 0, 110000)
    # Inverse of the retained launch-anchored standard height mapping.
    ref = holdout.coords.HeightMapping(h[0]*1000, holdout.coords.MODES[0])
    x = np.array([ref.reported(v*1000)/1000 for v in z])
    out.extend([t(x), np.log(p(x)), rh(x), t(x)*(100000/p(x))**.286])
    for delta in (.3, 1., 2., 4.):
        out.extend([t(x+delta)-t(x), t(x)-t(x-delta), rh(x+delta), rh(x-delta)])
    # Free-atmosphere context, independent of the observed ozone profile.
    grid = np.arange(7., 18., .1)
    cold = grid[np.argmin(t(grid))]
    out.extend([z-cold, t(x)-t(cold), t(x)-t(12.), t(x)-t(20.)])
    for k in (8, 10, 12, 14, 16, 18, 20, 24):
        out.extend([np.full_like(z, t(k*1.)), np.full_like(z, np.log(p(k*1.)))])
    result = np.column_stack(out)
    if not np.all(np.isfinite(result)):
        raise ValueError("Nonfinite features")
    return result


def sounding(name, raw, data, fit):
    profile, variant = parse(raw)
    date = profile["launch_time_utc"]
    if date[:10].replace("-", "_") != name.split("_", 1)[1][:10] or profile["metadata"]["Station"] != "Boulder, CO":
        raise ValueError(f"Identity mismatch {name}")
    bins = holdout.coords.compare_profile(profile, data["edges"], data["final"])["bins"]
    z = np.array([b["geometric_center_m"]/1000 for b in bins])
    y = np.array([b["observed_geometric_column_reconstruction_m2"] for b in bins])/1e20
    base = np.array([b["geometric_column_m2"] for b in bins])/1e20
    old = holdout.predict(dict(z=z, month=int(date[5:7]), base=base), fit)
    lines = raw.decode("utf-8-sig").splitlines()
    rows = profile["rows"]
    h = np.array([r["altitude_m"]/1000 for r in rows])
    t = np.array([r["temperature_K"] for r in rows], float)
    p = np.array([r["pressure_Pa"] for r in rows], float)
    rh = np.array([float(lines[r["source_line"]-1].split()[6]) for r in rows])
    return Sounding(name, predictors(z, date, h, p, t, rh), y, old, base, variant)


def read_years(years):
    plan = json.loads(PLAN.read_bytes())
    previous = json.loads((FOLDER/"holdout.json").read_bytes())
    hashes = json.loads((ROOT/"sources.json").read_bytes())
    data = json.loads((FOLDER.parent/"column_2.5.json").read_bytes())
    if data["sha256"] != previous["fields_sha256"] or holdout.model.canonical(data["fields"]) != data["sha256"]:
        raise ValueError("Baseline changed")
    result = []
    with zipfile.ZipFile(SOURCE) as archive:
        if archive.namelist() != plan["files"] or set(hashes) != set(plan["files"]):
            raise ValueError("Source inventory differs")
        for name in plan["files"]:
            if int(name.split("_")[1]) not in years:
                continue
            raw = archive.read(name)
            if sha(raw) != hashes[name] or hashes[name] != previous["sources"].get(name, hashes[name]):
                raise ValueError(f"Source bytes changed for {name}")
            # Station identity is an exclusion registered before any scoring.
            if name == "bu1227_2026_10_16_15.l100":
                if parse(raw)[0]["metadata"]["Station"] != "Erker's Ranch, CO":
                    raise ValueError("Unexpected revision to the excluded launch")
                continue
            result.append(sounding(name, raw, data["fields"], previous["fits"]["seasonal"]))
    return result
