"""Fit the model disk to Santiago observations and test the orbit against NOAA fluxes."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import subprocess

import numpy as np
from scipy.optimize import brentq

from experiments.contrast import disk
from experiments.concavity.acquire import ROOT
from experiments.concavity.geometry import records


OUTPUT = Path("demos/solar-check.json")


def orbit():
    """Compare the browser trajectory with a separate analytic calculation."""
    script = """
import {DEFAULTS, SCENE_RADII, SOLAR_FIT, SOLAR_TILT_RAD, evaluateModel, sourceGeometry} from './demos/concave-physics.mjs';
const {diagnostics} = evaluateModel({geometry:'concave'});
let low = 90, high = -90, error = 0;
for (let i = 0; i <= 36000; i++) {
  const s = sourceGeometry({geometry:'concave', orbitalPhaseDeg:i/100});
  low = Math.min(low, s.elevationDeg);
  high = Math.max(high, s.elevationDeg);
  error = Math.max(error, Math.abs(Math.hypot(...s.position) - diagnostics.orbitRadiusKm));
}
console.log(JSON.stringify({earth:DEFAULTS.earthRadiusKm, altitude:DEFAULTS.observerAltitudeKm,
  fit:SOLAR_FIT, radii:SCENE_RADII, tilt:SOLAR_TILT_RAD, radius:diagnostics.orbitRadiusKm,
  floor:diagnostics.concaveSunMinimumElevationDeg, low, high, error}));
"""
    data = json.loads(subprocess.check_output(["node", "--input-type=module", "-e", script]))
    earth = data["earth"]
    r = earth - data["altitude"]
    radii = data["radii"]
    a = earth * (1 + radii["stars"] / radii["earth"]) / 2
    q = a / r
    tilt = data["tilt"]
    # Vertical component of the unit line of sight has its minimum at sin(f)*sin(i)=q.
    if not 0 < math.sin(tilt) < q < 1:
        raise ValueError("Check the extremum for this inclination")
    exact = dict(radius=a, floor=math.degrees(math.acos(q)), error=0,
                 low=math.degrees(math.atan2(r-a*math.sin(tilt), a*math.cos(tilt))),
                 high=math.degrees(math.atan2(r+a*math.sin(tilt), a*math.cos(tilt))))
    for key, value in exact.items():
        if abs(data[key] - value) > 1e-9:
            raise ValueError(f"Orbit mismatch at {key}")
    return data


def fit_disk(model):
    """Fit one sphere to a reduced angular benchmark, with equal weights per phase."""
    digest = hashlib.sha256(disk.FILE.read_bytes()).hexdigest()
    manifest = json.loads((disk.FILE.parent / "manifest.json").read_bytes())
    if digest != manifest[str(disk.FILE)]:
        raise ValueError("Santiago catalogue checksum mismatch")
    values = [v for table in disk.load().values() for v in table.values() if v is not None]
    mean = math.fsum(values) / len(values)
    target = math.radians(mean / 3600)
    # No mapping between calendar dates and animation phases is assumed.
    phases = np.linspace(0, math.tau, 36000, endpoint=False)
    r = model["earth"] - model["altitude"]
    a = model["radius"]
    d = np.sqrt(r*r + a*a - 2*r*a*math.sin(model["tilt"])*np.sin(phases))

    def derivative(radius):
        return np.mean((np.arcsin(radius/d) - target) / np.sqrt(d*d-radius*radius))

    radius = brentq(derivative, d.min()*math.sin(target), d.max()*math.sin(target))
    if (abs(model["fit"]["radiusKm"] - radius) > 1e-8 or
            abs(model["fit"]["semidiameterArcsec"] - mean) > 1e-8):
        raise ValueError(f"Update SOLAR_FIT in the kernel: {radius=}, {mean=}")
    diameters = 2*np.degrees(np.arcsin(radius/d))
    rms = math.sqrt(np.mean((3600*diameters - 2*mean)**2))
    return dict(doi=disk.DOI, sha256=digest, observations=len(values), phases=len(phases),
                meanSemidiameterArcsec=round(mean, 9), radiusKm=round(radius, 10),
                minAngleDeg=round(float(diameters.min()), 8),
                maxAngleDeg=round(float(diameters.max()), 8), rmsArcsec=round(rms, 5))


def score(rows, minimum):
    """Allow every measurement its own phase and orbit orientation."""
    excluded = sum(row["upper"] < minimum or row["lower"] > 1 for row in rows)
    residual = sum(row["dni"] * abs(row["observed"] - min(1, max(minimum, row["observed"])))
                   for row in rows)
    reference = sum(row["dni"] * abs(row["observed"] - row["exterior"]) for row in rows)
    return dict(blocks=len(rows), excluded=int(excluded), minimumMaeWm2=round(residual / len(rows), 2),
                ephemerisMaeWm2=round(reference / len(rows), 2))


def report():
    model = orbit()
    solar_disk = fit_disk(model)
    minimum = math.sin(math.radians(model["floor"]))
    manifest = json.loads((ROOT / "manifest.json").read_bytes())
    summary = {}
    for year, folder in (("2024", ROOT), ("2025", ROOT / "holdout")):
        for name in ("design.json", "sources.json", "surfrad.zip"):
            path = folder / name
            if hashlib.sha256(path.read_bytes()).hexdigest() != manifest[str(path)]:
                raise ValueError(f"Archive mismatch: {path}")
        plan = json.loads((folder / "design.json").read_bytes())
        if (plan["radius_km"], plan["observer_km"]) != (model["earth"], model["altitude"]):
            raise ValueError("Observer geometry changed")
        # Use the original measurement filters only. The archived orbit_ratio is obsolete.
        rows = list(records(plan, folder))
        sites = sorted({src["site"] for src in plan["sources"].values()})
        summary[year] = dict(files=len(plan["sources"]), all=score(rows, minimum),
                             sites={site: score([r for r in rows if r["site"] == site], minimum)
                                    for site in sites})
    return dict(orbit={k: round(model[k], 9) for k in ("earth", "altitude", "radius", "floor", "low", "high")},
                solarDisk=solar_disk, years=summary)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    content = json.dumps(report(), indent=2, allow_nan=False) + "\n"
    if args.check:
        if OUTPUT.read_text() != content:
            raise SystemExit(f"Rebuild {OUTPUT} with python -m labs.concave.solar_check")
    else:
        OUTPUT.write_text(content)
    print(content)


if __name__ == "__main__":
    main()
