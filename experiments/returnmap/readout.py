"""Blind analysis of independent refractometer profiles and paired screen positions."""

import argparse
import csv
from math import radians, sin, sqrt
from pathlib import Path

import numpy as np
from scipy.interpolate import PchipInterpolator

from . import tank
from .iofiles import save, sha


def read_runs(path, columns, grid):
    groups = {}
    with path.open(encoding="utf-8-sig", newline="") as stream:
        r = csv.DictReader(stream)
        if r.fieldnames != columns:
            raise ValueError("Check header")
        for row in r:
            if None in row or None in row.values():
                raise ValueError("Incomplete record")
            run = row["run"].strip()
            cal = row["calibration"].strip()
            if not run or not cal:
                raise ValueError("Missing run or calibration")
            values = [float(row[k]) for k in columns[2:]]
            if not np.isfinite(values).all():
                raise ValueError("Nonfinite data")
            name, items = groups.setdefault(run, (cal, {}))
            if name != cal or values[0] in items:
                raise ValueError("Duplicate or mixed calibration")
            items[values[0]] = values[1:]
    if len(groups) < 3:
        raise ValueError("Need at least three independent fills")
    for key, (cal, items) in groups.items():
        if sorted(items) != list(grid):
            raise ValueError("Incomplete grid")
        groups[key] = (cal, np.array([items[x] for x in grid]))
    return groups


def profile(v, bound):
    """Fit only the overall index scale. The exponent and radius remain frozen."""
    if v.shape != (20, 2) or not np.isfinite(v).all() or not 0 < bound < 0.01:
        raise ValueError("Invalid probe input")
    n, temperature = v.T
    z = tank.CENTERS
    if n.min() < 1.32 or n.max() > 1.4 or abs(temperature - 20).max() > 0.2 or (np.diff(n) < 0).any():
        raise ValueError("Check temperature, orientation and stratification")
    target = tank.target(z)
    lo, hi = (n - bound) / target, (n + bound) / target
    i, j = np.triu_indices(len(z), k=1)
    # A line exists iff the common interval of feasible slopes is nonempty.
    lower = max((n[j] - n[i] - 2 * bound) / (z[j] - z[i]))
    upper = min((n[j] - n[i] + 2 * bound) / (z[j] - z[i]))
    fitted = PchipInterpolator(z, n, extrapolate=False)
    derivative = fitted.derivative()

    def g(h):
        if not z[0] <= h <= z[-1]:
            raise ValueError("Outside measured profile")
        return float(derivative(h) / fitted(h))

    result = {
        "scale_interval": [max(lo), min(hi)],
        "scaled_inverse_square": bool(max(lo) <= min(hi)),
        "absolute_inverse_square": bool(max(lo) <= 1 <= min(hi)),
        "linear": bool(lower <= upper),
        "homogeneous": bool(np.ptp(n) <= 2 * bound),
        "max_index_error": max(abs(n - target)),
    }
    return result, (fitted, g)


def envelope(entry, indices, bound):
    """Bound all monotone interpolants, including jumps, at fixed mechanical settings.

    The conserved momentum is sqrt(n_entry² - sin²(angle)). Larger momentum
    reduces dz/dx at every depth. Within a probe interval use the two endpoint
    extremes. Monotonicity also bounds dz/dx below by its value at entry.
    A missing endpoint means the comparison path left the measured domain.
    """

    def endpoint(fast):
        z = tank.start(entry)
        first = np.searchsorted(tank.CENTERS, z) - 1
        transverse = sin(radians(tank.ANGLE))
        initial = indices[first] - bound if fast else indices[first + 1] + bound
        momentum = sqrt(initial**2 - transverse**2)
        remaining = tank.LENGTH
        for i in range(first, len(indices) - 1):
            n = indices[i + 1] + bound if fast else max(initial, indices[i] - bound)
            slope = sqrt((n / momentum) ** 2 - 1)
            width = (tank.CENTERS[i + 1] - z) / slope
            if remaining <= width:
                return tank.screen(z + remaining * slope, slope, n)
            remaining -= width
            z = tank.CENTERS[i + 1]
        return None

    return endpoint(False), endpoint(True)


def analyze(spots, profiles, bound, water_bound):
    if not np.isfinite(water_bound) or water_bound <= 0:
        raise ValueError("Invalid water bound")
    s = read_runs(spots, tank.SPOTS, tank.HEIGHTS)
    p = read_runs(profiles, tank.PROFILES, tank.CENTERS)
    if s.keys() != p.keys():
        raise ValueError("Runs do not match")
    results = {}
    for run, (cal, observations) in s.items():
        probe, v = p[run]
        info, law = profile(v, bound)
        rays = []
        for entry, (water, solution, err) in zip(tank.HEIGHTS, observations, strict=True):
            if not (0 < water < 100 and 0 < solution < 100 and err > 0):
                raise ValueError("Check screen coordinates")
            ref = tank.ray(entry, tank.law("water"))["screen_mm"]
            if abs(water - ref) > water_bound:
                raise ValueError(f"{run} at {entry} mm failed water control")
            obs = solution - water
            row = {
                "entry_mm": entry,
                "shift": obs,
                "bound_mm": err,
                "water_residual": water - ref,
                "zero_shift": bool(abs(obs) <= err),
            }
            for key, medium in (
                ("target", tank.law("target")),
                ("linear", tank.law("linear")),
                ("measured", law),
            ):
                prediction = tank.ray(entry, medium, step=1.0)["screen_mm"] - ref
                row[key] = {
                    "prediction": prediction,
                    "residual": obs - prediction,
                    "within": bool(abs(obs - prediction) <= err),
                }
            low, high = envelope(entry, v[:, 0], bound)
            row["monotone_shift_mm"] = [None if x is None else x - ref for x in (low, high)]
            row["monotone_disjoint"] = (
                None
                if low is None or high is None
                else bool(obs + err < low - ref or obs - err > high - ref)
            )
            rays.append(row)
        results[run] = {
            "screen_calibration": cal,
            "probe_calibration": probe,
            "profile": info,
            "rays": rays,
        }
    return {
        "screen_sha": sha(spots.read_bytes()),
        "profile_sha": sha(profiles.read_bytes()),
        "index_bound": bound,
        "water_bound_mm": water_bound,
        "runs": results,
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("spots", type=Path)
    cli.add_argument("profiles", type=Path)
    cli.add_argument("output", type=Path)
    cli.add_argument("--index-bound", required=True, type=float)
    cli.add_argument("--water-bound", required=True, type=float)
    args = cli.parse_args()
    save(args.output, analyze(args.spots, args.profiles, args.index_bound, args.water_bound))
