"""Centred WR-28 air guide, coordinates in mm, VNA phasors exp(+i omega t)."""

from functools import lru_cache

import numpy as np
from scipy.constants import c
from scipy.interpolate import CubicHermiteSpline
from scipy.sparse import coo_matrix
from scipy.sparse.linalg import spsolve

from experiments.discrimination.solar import as_csv
from experiments.equilibrium import guide, maxwell
from experiments.persistent import save

from . import ROOT
from .sun import ASSETS

PORT = 7.112
HEIGHT = 3.556
GRID = np.arange(29000, 31001, 25)
PREDICTION = ASSETS / "bench-wave.csv"
NAMES = ("s11", "s21", "s12", "s22")
COLUMNS = ["mount", "sample", "calibration", "MHz"] + [
    k + "_" + component for k in NAMES for component in ("re", "im")
]


def core(x):
    u = 1.0 - 0.002 * (x - 30.0)
    a = guide.A / u**2
    width = guide.WAVELENGTH * 500 / np.sqrt(1 - a * a)
    return width, width * 0.004 * a * a / (u * (1 - a * a))


@lru_cache(maxsize=8)
def transitions(error):
    a, d = core(30.0)
    b, e = core(130.0)
    return (
        CubicHermiteSpline([10, 30], [PORT, a + error], [0, d]),
        CubicHermiteSpline([130, 150], [b + error, PORT], [e, 0]),
    )


def shape(x, error=0.0, flat=False):
    x = np.asarray(x, float)
    if not np.all((0 <= x) & (x <= 160)):
        raise ValueError("Invalid x")
    width = np.full_like(x, PORT)
    slope = np.zeros_like(x)
    if not flat:
        active = (30 <= x) & (x <= 130)
        width[active], slope[active] = core(x[active])
        width[active] += error
        for spline, (a, b) in zip(transitions(error), [(10, 30), (130, 150)]):
            ix = (a < x) & (x < b)
            width[ix] = spline(x[ix])
            slope[ix] = spline(x[ix], 1)
    return width, slope


@lru_cache(maxsize=6)
def assemble(n, m, error, flat):
    # Centred taper preserves parity. Only odd TE(j,0) modes couple to TE10.
    if n % 16 or n < 16 or m < 1:
        raise ValueError("Resolve each transition")
    harmonics = np.arange(1, 2 * m, 2)
    x, w = np.polynomial.legendre.leggauss(max(48, 8 * m))
    t = np.pi * harmonics * (1 + x[:, None]) / 2
    basis = np.sqrt(2) * np.sin(t)
    b = -0.5 * basis - np.sqrt(2) * np.cos(t) * (t - np.pi * harmonics / 2)
    mix = (basis.T * w) @ b / 2
    square = (b.T * w) @ b / 2
    np.testing.assert_allclose(mix + mix.T, 0.0, atol=1.0e-11)
    identity = np.eye(m)
    dx = 160 / n
    stiffness = np.zeros((n, 5 * m, 5 * m))
    mass = np.zeros_like(stiffness)
    for t, w, v, g in maxwell.element():
        width, slope = shape((np.arange(n) + t) * dx, error, flat)
        h = (slope / width)[:, None, None]
        potential = identity * (np.pi * harmonics / width[:, None, None]) ** 2 + h * h * square
        stiffness += (
            dx
            * w
            * (
                np.kron(np.outer(g, g) / dx**2, identity)
                + h * np.kron((np.outer(g, v) - np.outer(v, g)) / dx, mix)
                + np.kron(np.outer(v, v), potential)
            )
        )
        mass += dx * w * np.kron(np.outer(v, v), identity)
    indices = np.arange(n)[:, None] * 4 * m + np.arange(5 * m)
    i, j = np.broadcast_arrays(indices[:, :, None], indices[:, None, :])
    return stiffness, mass, i.ravel(), j.ravel(), harmonics


def solve(mhz, n=160, m=4, error=0.0, flat=False):
    k = 2 * np.pi * mhz * 1.0e3 / c
    if not (29000 <= mhz <= 31000 and abs(error) <= 0.02):
        raise ValueError("Unverified geometry or frequency")
    stiff, mass, i, j, orders = assemble(n, m, error, flat)
    size = (4 * n + 1) * m
    a = coo_matrix(((stiff - k * k * mass).ravel(), (i, j)), shape=(size, size)).tocsc().astype(complex)
    d = -np.sqrt(((np.pi * orders / PORT) ** 2 - k * k).astype(complex))
    # With positive time convention, outward derivative is -i beta.
    diag = a.diagonal()
    diag[:m] -= d
    diag[-m:] -= d
    a.setdiag(diag)
    ends = [0, size - m]
    rhs = np.zeros((size, 2), complex)
    rhs[ends, [0, 1]] = -2 * d[0]
    u = spsolve(a, rhs, permc_spec="NATURAL")
    s = u[ends] - np.eye(2)
    if max(abs(a @ u - rhs).max(), abs(s - s.T).max(), abs(s.conj().T @ s - np.eye(2)).max()) > 1.0e-8:
        raise ArithmeticError("Maxwell residual or port flux")
    return s.T.ravel()


def coefficients(s):
    return {
        f"{name}_{label}": float(value)
        for name, z in zip(NAMES, s, strict=True)
        for label, value in zip(("re", "im"), (z.real, z.imag))
    }


def delay(s):
    return -1.0e6 * np.gradient(np.unwrap(np.angle(s)), GRID, edge_order=2) / (2 * np.pi)


def report():
    rows = []
    summary = {}
    for label, error, flat in (
        ("reference", 0.0, True),
        ("graded", 0.0, False),
        ("narrow", -0.01, False),
        ("wide", 0.01, False),
    ):
        vals = np.array([solve(f, error=error, flat=flat) for f in GRID])
        delays = delay(vals[:, 1])
        for f, s, d in zip(GRID, vals, delays, strict=True):
            rows.append(dict(sample=label, MHz=f, **coefficients(s), delay_ps=d))
        summary[label] = {
            "delay_ps_30GHz": delays[len(GRID) // 2],
            "max_reflected_power": max(abs(vals[:, 0]) ** 2),
            "min_delay_ps": min(delays),
            "max_delay_ps": max(delays),
        }
        if flat:
            exact = np.exp(-160j * np.sqrt((2 * np.pi * GRID * 1.0e3 / c) ** 2 - (np.pi / PORT) ** 2))
            summary[label]["max_complex_error"] = abs(vals[:, 1] - exact).max()
        if label == "graded":
            for n, m in [(80, 4), (320, 4), (160, 2), (160, 8)]:
                summary[f"{n}x{m}"] = max(
                    abs(s - solve(f, n, m)).max() for f, s in zip(GRID[::20], vals[::20])
                )
    x = np.linspace(0, 160, 16001)
    w = shape(x)[0]
    summary["limits"] = {
        "min_width_mm": w.min(),
        "max_width_mm": w.max(),
        "highest_fc10_GHz": c / (2.0e6 * (w.min() - 0.01)),
        "lowest_other_GHz": c / (2.0e6 * max(HEIGHT, (w.max() + 0.01) / 2)),
    }
    return summary, as_csv(rows)


if __name__ == "__main__":
    result, csv = report()
    save(ROOT / "wave.json", result)
    with PREDICTION.open("x") as f:
        f.write(csv)
    with (ASSETS / "bench-vna.csv").open("x") as f:
        f.write(",".join(COLUMNS) + "\n")
    print(result)
