"""Finite-wavelength and ray tests of a scalar TE1 laboratory analogue."""

import math
from pathlib import Path

import numpy as np
from scipy.constants import c, mu_0
from scipy.integrate import quad_vec
from scipy.special import hankel1

from experiments.continuum.medium import FIT
from experiments.discrimination.solar import as_csv
from experiments.persistent import read, save

from . import ROOT

CSV = Path("mkdocs/assets/equilibrium-guide-2026-12-12.csv")
FREQ = 30.0e9
RADIUS = 2.0
INNER = 0.8
A = 0.45
WAVELENGTH = c / FREQ
ANGLES = (0, 30, 60)
SIGMA = 5.8e7


def gap(x):
    if np.any(np.asarray(x) < INNER) or np.any(np.asarray(x) > 1):
        raise ValueError("Outside specified annulus")
    return WAVELENGTH / (2 * np.sqrt(1 - (A / x**2) ** 2))


def ray(angle, ratio=1.0, offset=0.0, wedge=0.0):
    """Angle relative to inward radial direction. Errors are signed micrometres."""
    if not 0 <= angle < 90 or ratio <= 0:
        raise ValueError("Invalid ray")

    def local(x):
        d = gap(x) + 1.0e-6 * (offset + wedge * (2 * (x - INNER) / (1 - INNER) - 1))
        cutoff = WAVELENGTH / (2 * d * ratio)
        if not 0.5 < cutoff < 1.0:
            raise ValueError("Cutoff or additional TE mode")
        n = math.sqrt(1 - cutoff**2)
        return d, n

    freq = FREQ * ratio
    rs = math.sqrt(math.pi * freq * mu_0 / SIGMA)
    b = local(1.0)[1] * math.sin(math.radians(angle))

    def path(x):
        d, n = local(x)
        if n * x <= b:
            raise ValueError("Grazing or turning ray")
        denom = math.sqrt((n * x) ** 2 - b * b)
        ds = RADIUS * n * x / denom
        alpha = 2 * (1 - n * n) * rs / (n * c * mu_0 * d)
        return np.array([b / (x * denom), ds, ds * n, ds / n, ds * alpha])

    v, err = quad_vec(path, INNER, 1.0, epsabs=1.0e-12, epsrel=1.0e-12)
    if err > 1.0e-9:
        raise ValueError("Ray quadrature")
    phi, length, phase, group, damping = v
    expected = math.radians(angle) - math.asin(INNER * math.sin(math.radians(angle)))
    return {
        "angle": angle,
        "ratio": ratio,
        "offset_um": offset,
        "wedge_um": wedge,
        "rotation_deg": math.degrees(phi),
        "error_deg": math.degrees(phi - expected),
        "arc_error_mm": RADIUS * INNER * 1000 * (phi - expected),
        "length_m": length,
        "phase_m": phase,
        "delay_ns": group / c * 1.0e9,
        "loss_dB": 20 * math.log10(math.e) * damping,
    }


def wave(cells, mode):
    # t=-log(x), Helmholtz mode u'' + ((kRA exp(t))^2 - m^2) u=0.
    # March from two exact Cauchy samples, compare all subsequent values.
    if cells < 32 or mode < 0:
        raise ValueError("Invalid mode or mesh")
    t = np.linspace(0.0, -math.log(INNER), cells + 1)
    x = np.exp(-t)
    kr = 2 * math.pi * RADIUS / WAVELENGTH
    if mode >= kr * A:
        raise ValueError("Evanescent mode")
    coef = (kr * x) ** 2 * (1 - (WAVELENGTH / (2 * gap(x))) ** 2) - mode**2
    exact = hankel1(mode, kr * A / x)
    exact /= exact[0]
    u = np.empty_like(exact)
    u[:2] = exact[:2]
    w = coef * t[1] ** 2 / 12
    for i in range(1, cells):
        u[i + 1] = (2 * (1 - 5 * w[i]) * u[i] - (1 + w[i - 1]) * u[i - 1]) / (1 + w[i + 1])
    return float(abs(u / exact - 1).max())


def limits(inner, peak):
    if not 0 < inner <= 1 or not 0 < peak < 1:
        raise ValueError("Invalid index range")
    n = peak * inner**2
    # Stable computation even extremely close to cutoff.
    margin = n * n / (1 + math.sqrt(1 - n * n))
    return {
        "inner": inner,
        "peak": peak,
        "outer": n,
        "ratio": 1 / inner**2,
        "cutoff_margin_Hz": FREQ * margin,
        "gap_margin_nm": 1.0e9 * WAVELENGTH * 0.5 * margin / (1 - margin),
        "outer_group_index": 1 / n,
    }


def report():
    q = read(FIT.name, FIT.parent)["kq"][1]
    shapes = [(1.0, 0.0, 0.0)]
    for sign in (-1, 1):
        shapes.extend([(1 + sign * f, 0.0, 0.0) for f in (0.001, 0.01, 0.05)])
        for err in (1.0, 5.0, 20.0):
            shapes.extend(((1.0, sign * err, 0.0), (1.0, 0.0, sign * err)))
    rows = [ray(a, *s) for a in ANGLES for s in shapes]
    if (
        max(
            abs(r["error_deg"]) for r in rows if (r["ratio"], r["offset_um"], r["wedge_um"]) == shapes[0]
        )
        > 1.0e-10
    ):
        raise ValueError("Ray mismatch")
    modes = [round(2 * math.pi * RADIUS / WAVELENGTH * A * math.sin(math.radians(a))) for a in ANGLES]
    sizes = (256, 512, 1024, 2048, 4096)
    errors = {str(m): [wave(n, m) for n in sizes] for m in modes}
    return {
        "design": limits(INNER, A / INNER**2),
        "extension": limits(q, 0.8),
        "absolute_upper": limits(q, math.nextafter(1.0, 0.0)),
        "gap_mm": [1000 * gap(x) for x in (1.0, INNER)],
        "cells": list(sizes),
        "errors": errors,
        "nominal": [r for r in rows if (r["ratio"], r["offset_um"], r["wedge_um"]) == shapes[0]],
    }, as_csv(rows)


if __name__ == "__main__":
    result, csv = report()
    save(ROOT / "guide.json", result)
    with CSV.open("x") as f:
        f.write(csv)
    print(result)
