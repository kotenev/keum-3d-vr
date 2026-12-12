"""A stratified sucrose cell. x and downward z are millimetres. Angles from horizontal."""

from math import asin, atan, degrees, hypot, radians, sin, sqrt, tan

import numpy as np
from scipy.integrate import quad, solve_ivp
from scipy.interpolate import PchipInterpolator
from scipy.optimize import brentq

from . import ASSETS, ROOT
from .iofiles import as_csv, save

# OIML R 142-2:2025 table B.1, p.20, relative to air at 589 nm and 20 C.
BRIX = np.array([0, 5, 10, 15, 20, 25, 26])
INDEX = np.array([1.332986, 1.340264, 1.347824, 1.355679, 1.363842, 1.372328, 1.374065])
WATER = INDEX[0]
LENGTH = 400.0
DEPTH = 100.0
RADIUS = 7000.0
WALL = 3.0
ACRYLIC = 1.49
ANGLE = 5.0
HEIGHTS = (12.5, 22.5, 32.5, 42.5)
CENTERS = np.arange(2.5, DEPTH, 5.0)
CSV = ASSETS / "returnmap-rays.csv"
RECIPE = ASSETS / "returnmap-recipe.csv"
OBS = ASSETS / "returnmap-spots.csv"
PROBE = ASSETS / "returnmap-profile.csv"
SPOTS = ["run", "calibration", "entry_mm", "water_mm", "solution_mm", "difference_bound_mm"]
PROFILES = ["run", "calibration", "z_mm", "n589", "temperature_C"]


def target(z):
    return WATER / (1 - np.asarray(z) / RADIUS) ** 2


def law(name):
    if name == "target":
        return target, lambda z: 2 / (RADIUS - z)
    if name == "water":
        return lambda z: WATER, lambda z: 0.0
    if name == "linear":
        slope = (target(DEPTH) - WATER) / DEPTH
        return lambda z: WATER + slope * z, lambda z: slope / (WATER + slope * z)
    raise ValueError(name)


def start(entry, angle=ANGLE, wall=WALL):
    return entry + wall * tan(asin(sin(radians(angle)) / ACRYLIC))


def screen(z, v, n, wall=WALL):
    return z + wall * tan(asin(n * sin(atan(v)) / ACRYLIC))


def ray(entry, functions, angle=ANGLE, wall=WALL, length=LENGTH, step=5.0):
    n, g = functions
    z0 = start(entry, angle, wall)
    v0 = tan(asin(sin(radians(angle)) / n(z0)))

    def rhs(x, y):
        z, v = y
        return v, (1 + v * v) * g(z)

    sol = solve_ivp(
        rhs, (0, length), (z0, v0), method="DOP853", max_step=step, rtol=1.0e-10, atol=1.0e-11
    )
    if not sol.success or sol.y[0].min() < 0 or sol.y[0].max() > DEPTH:
        raise ValueError("Ray outside tank")
    z, v = sol.y[:, -1]
    invariant = np.array([n(x) / hypot(1.0, y) for x, y in sol.y.T])
    if not np.isfinite(invariant).all() or np.ptp(invariant) > 2.0e-7:
        raise ArithmeticError("Broken ray invariant")
    return {
        "exit_mm": z,
        "screen_mm": screen(z, v, n(z), wall),
        "exit_deg": degrees(atan(v)),
        "invariant_error": np.ptp(invariant),
    }


def integral(entry):
    z = start(entry)
    conserved = sqrt(target(z) ** 2 - sin(radians(ANGLE)) ** 2)

    def distance(end):
        return (
            quad(lambda h: conserved / sqrt(target(h) ** 2 - conserved**2), z, end, epsabs=1.0e-9)[0]
            - LENGTH
        )

    return brentq(distance, z, DEPTH)


def layered(entry, levels):
    # Snell's law on horizontal interfaces preserves the horizontal optical momentum.
    z = start(entry)
    dz = DEPTH / len(levels)
    i = int(z / dz)
    conserved = sqrt(levels[i] ** 2 - sin(radians(ANGLE)) ** 2)
    x = 0.0
    for j in range(i, len(levels)):
        n = levels[j]
        if n <= conserved:
            raise ValueError("Turning or trapped ray")
        slope = sqrt((n / conserved) ** 2 - 1.0)
        width = ((j + 1) * dz - z) / slope
        if x + width >= LENGTH:
            return screen(z + (LENGTH - x) * slope, slope, n)
        z = (j + 1) * dz
        x += width
    raise ValueError("Ray met tank bottom")


def recipe():
    f = PchipInterpolator(BRIX, INDEX)
    rows = []
    for i, z in enumerate(reversed(CENTERS), 1):
        percent = brentq(lambda p, depth=z: f(p) - target(depth), 0.0, 26.0)
        # Prepare excess by mass, dispense by volume. Density varies with Brix.
        rows.append(
            {
                "order": i,
                "depth_mm": z,
                "index_589": target(z),
                "percent_mass": percent,
                "sucrose_g": round(percent * 0.8, 2),
                "water_g": round(80 - percent * 0.8, 2),
                "dose_ml": 50,
            }
        )
    return as_csv(rows)


def report():
    rows = []
    for z in HEIGHTS:
        ref = ray(z, law("water"))
        ideal = ray(z, law("target"))
        numerical = abs(ideal["exit_mm"] - integral(z))
        if numerical > 1.0e-7:
            raise ArithmeticError("Disagreeing solvers")
        change = ideal["screen_mm"] - ref["screen_mm"]
        linear = ray(z, law("linear"))["screen_mm"]
        corners = [
            ray(z + b, law("target"), ANGLE + a)["screen_mm"]
            - ray(z + b, law("water"), ANGLE + a)["screen_mm"]
            for a in (-0.15, 0.15)
            for b in (-0.3, 0.3)
        ]
        row = {
            "entry_mm": z,
            "water_screen_mm": ref["screen_mm"],
            "ideal_screen_mm": ideal["screen_mm"],
            "displacement_mm": change,
            "exit_angle_deg": ideal["exit_deg"],
            "linear_minus_ideal_mm": linear - ideal["screen_mm"],
            "crosscheck_mm": numerical,
            "min_scenario_mm": min(corners),
            "max_scenario_mm": max(corners),
        }
        for count in (20, 40, 80, 160, 320):
            levels = target((np.arange(count) + 0.5) * DEPTH / count)
            row[f"layers_{count}_mm"] = layered(z, levels) - ref["screen_mm"]
        rows.append(row)
    return rows, as_csv(rows)


if __name__ == "__main__":
    result, data = report()
    save(ROOT / "tank.json", result)
    for path, text in (
        (CSV, data),
        (RECIPE, recipe()),
        (OBS, ",".join(SPOTS) + "\n"),
        (PROBE, ",".join(PROFILES) + "\n"),
    ):
        with path.open("x") as f:
            f.write(text)
    print(result[0])
