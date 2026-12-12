"""Finite annular analogue, scalar wave benchmark and measured near-horizon DNI."""
from datetime import datetime
import argparse
import json
from pathlib import Path
import zipfile
import numpy as np
from scipy.constants import c
from scipy.integrate import solve_ivp, quad
from scipy.special import hankel1, h1vp
from astronomy.ephemeris import horizontal, sun_equatorial
from experiments.concavity import holdout
from experiments.concavity.trajectory import bent
from research_tools.atmosphere_surfrad import parse_surfrad
from . import ROOT, save, sha

F0, RADIUS, INNER, WALL = 60.e9, .6, .8, .50


def gap(x):
    """First nonzero transverse mode between ideal conducting plates in vacuum."""
    return c/(2*F0*np.sqrt(1-(WALL/x**2)**2))


def phase(x, frequency=F0, offset=0.):
    v = 1-(c/(2*frequency*(gap(x)+offset)))**2
    if np.any(v <= 0):
        raise ValueError("Cutoff")
    return np.sqrt(v)


def sweep(degrees, freq=F0, offset=0.):
    b = phase(1., freq, offset)*np.sin(np.deg2rad(degrees))

    def derivative(x):
        return b/(x*np.sqrt((x*phase(x, freq, offset))**2-b**2))

    turn = quad(derivative, INNER, 1., epsabs=1.e-12)[0]
    target = np.deg2rad(degrees)-np.arcsin(INNER*np.sin(np.deg2rad(degrees)))
    return np.rad2deg(turn), np.rad2deg(turn-target)


def wave(m):
    """Test scalar radial Helmholtz propagation against transformed Hankel waves."""
    k = 2*np.pi*F0*RADIUS/c
    s = k*WALL
    init = [hankel1(m, s), -s*h1vp(m, s)]
    x = np.linspace(1., INNER, 201)

    def rhs(r, y):
        return [y[1], -y[1]/r-((k*phase(r))**2-(m/r)**2)*y[0]]

    sol = solve_ivp(rhs, (1., INNER), init, t_eval=x, method="DOP853", rtol=2.e-11, atol=1.e-13)
    if not sol.success:
        raise ArithmeticError(sol.message)
    exact = hankel1(m, s/x)
    return float(np.max(abs(sol.y[0]/exact-1)))


def analogue(q):
    x = np.linspace(INNER, 1., 201)
    errors = {str(m): wave(m) for m in (0, 100, 250, 350)}
    if max(errors.values()) > 1e-7:
        raise ArithmeticError(errors)
    rows = []
    for deg in (15, 30, 45, 60):
        for df, um in ((0, 0), (-.01, 0), (.01, 0), (0, -10), (0, 10)):
            angle, delta = sweep(deg, F0*(1+df), um*1.e-6)
            rows.append(dict(input_deg=deg, frequency_GHz=F0*(1+df)/1.e9, gap_offset_um=um,
                             central_deg=angle, error_deg=delta))
    # Rescale the whole profile so the source phase index stays below one.
    a = .8*q*q
    return dict(radius_mm=(1000*RADIUS*x).tolist(), gap_mm=(1000*gap(x)).tolist(),
                n=phase(x).tolist(), radial_modes=errors, rays=rows,
                full_contrast=q**-2, rescaled_wall=a,
                full_cutoff_margin=1-np.sqrt(1-a*a),
                full_gap_margin_m=c/(2*F0)*(1/np.sqrt(1-a*a)-1))


def near_horizon(q):
    folder = holdout.FOLDER
    hashes = json.loads((folder/"sources.json").read_bytes())
    sources = holdout.corpus()["sources"]
    rows = []
    usable = 0
    with zipfile.ZipFile(folder/"surfrad.zip") as arc:
        if sorted(arc.namelist()) != sorted(sources):
            raise ValueError("Incomplete station data")
        for name, src in sources.items():
            raw = parse_surfrad(arc.read(name), source_uri=src["url"], expected_sha256=hashes[name])
            lat, lon = (raw["station"][k] for k in ("latitude_deg_north", "longitude_deg_east"))
            for r in raw["records"]:
                dni = r["values"]["direct_n"]
                if r["qc"]["direct_n"] != 0 or dni is None:
                    continue
                usable += 1
                if dni < 5:
                    continue
                t = [datetime.fromisoformat(r["time"][k]) for k in ("start_utc", "midpoint_utc", "end_utc")]
                # Give each geometry the highest elevation in the exposure.
                alt = max(horizontal(*sun_equatorial(v), v, lat, lon)[0] for v in t)
                if alt > 3.:
                    continue
                inv = np.rad2deg(np.arcsin(bent(np.sin(np.deg2rad(alt)), 1., q)))
                rows.append(dict(file=name, end_utc=t[-1].isoformat(), dni=dni,
                                 exterior=alt, inverse=inv, line=r["source_line"]))
    trials = []
    for threshold in (5, 10, 20, 50):
        for arcmin in (16, 50, 75, 100):
            for kind in ("exterior", "inverse"):
                hits = [r for r in rows if r["dni"] >= threshold and r[kind] < -arcmin/60.]
                trials.append(dict(min_DNI=threshold, allowance_arcmin=arcmin, kind=kind, minutes=len(hits),
                                   station_days=len(set(r["file"] for r in hits))))
    return dict(archive=sha((folder/"surfrad.zip").read_bytes()), usable=usable, rows=rows, trials=trials)


def report():
    k, q = holdout.verified_fit()["kq"]
    if abs(k-1) > 1e-12:
        raise ValueError("Wrong inversion")
    return dict(q=q, horizon_shift_deg=np.rad2deg(np.arcsin(q)), bench=analogue(q), survey=near_horizon(q))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=ROOT)
    save(parser.parse_args().folder/"optics.json", report())
