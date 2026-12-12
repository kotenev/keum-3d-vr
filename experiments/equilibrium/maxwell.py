"""Axisymmetric E_phi Maxwell sector in a tapered, perfectly conducting annulus.

Galerkin in the moving sine basis across the plates, quartic finite elements
in radius, outgoing cylindrical modes in two straight extensions. Frequency
domain with exp(-i omega t); only transverse mode one carries port power.
"""

import math
from pathlib import Path

import numpy as np
from scipy.constants import c
from scipy.sparse import coo_matrix
from scipy.sparse.linalg import spsolve
from scipy.special import h1vp, hankel1, ive, kve

from experiments.discrimination.solar import as_csv
from experiments.persistent import save

from . import ROOT, guide

CSV = Path("mkdocs/assets/equilibrium-wave-2026-12-12.csv")
RI = guide.INNER * guide.RADIUS
RO = guide.RADIUS


def transverse(m):
    # At fixed z, d_r psi_j equals (d'/d) times B_j / sqrt(d).
    x, w = np.polynomial.legendre.leggauss(max(48, 4 * m))
    eta = (x[:, None] + 1) / 2
    t = eta * np.pi * np.arange(1, m + 1)
    psi = math.sqrt(2) * np.sin(t)
    b = -0.5 * psi - math.sqrt(2) * t * np.cos(t)
    np.testing.assert_allclose((psi.T * w) @ psi / 2, np.eye(m), atol=2.0e-13)
    mix = (psi.T * w) @ b / 2
    np.testing.assert_allclose(mix + mix.T, 0.0, atol=1.0e-11)
    return mix, (b.T * w) @ b / 2


def ports(r, d, k, m, outer):
    kt = np.pi * np.arange(1, m + 1) / d
    if not kt[0] < k < 2 * kt[0]:
        raise ValueError("Expected exactly one open E_phi mode")
    beta = np.sqrt(k * k - kt[0] ** 2)
    a = beta * h1vp(1, beta * r) / hankel1(1, beta * r)
    out = np.empty(m, complex)
    out[0] = a if outer else -a.conjugate()
    decay = np.sqrt(kt[1:] ** 2 - k * k)
    x = r * decay
    # Outward derivative divided by field; use scaled Bessel functions
    # so that the exponentially decaying/regular solutions remain finite.
    fun = kve if outer else ive
    out[1:] = -0.5 * decay * (fun(0, x) + fun(2, x)) / fun(1, x)
    return out


def element():
    # Lagrange functions on [0,1] and their reference derivatives.
    nodes = np.linspace(0, 1, 5)
    x, w = np.polynomial.legendre.leggauss(7)
    for t, wt in zip((x + 1) / 2, w / 2):
        v = np.zeros(5)
        g = np.zeros(5)
        for i in range(5):
            p = np.poly1d(np.delete(nodes, i), True)
            v[i] = p(t) / p(nodes[i])
            g[i] = p.deriv()(t) / p(nodes[i])
        yield t, wt, v, g


def solve(n, m, ratio=1.0, flat=False):
    if n < 4 or m < 1 or ratio <= 0:
        raise ValueError("Invalid trial")
    k = 2 * np.pi * guide.FREQ * ratio / c
    dr = (RO - RI) / n
    knots = RI + np.arange(n) * dr
    width = lambda r: guide.gap(np.ones_like(r) if flat else r / RO)
    mix, square = transverse(m)
    eye = np.eye(m)
    block = np.zeros((n, 5 * m, 5 * m))
    for t, w, v, g in element():
        r = knots + dr * t
        d = width(r)
        a = guide.A * (RO / r) ** 2
        h = np.zeros_like(r) if flat else -2 * a * a / (r * (1 - a * a))
        mass = r * dr * w
        # Integral r [(d_r E)^2+(d_z E)^2+(1/r^2-k^2)E^2] dr dz.
        potential = (
            eye
            * ((np.pi * np.arange(1, m + 1) / d[:, None]) ** 2 + (1 / r**2 - k * k)[:, None])[:, None, :]
        )
        potential += h[:, None, None] ** 2 * square
        block += mass[:, None, None] * (
            np.kron(np.outer(g, g) / dr**2, eye)
            + h[:, None, None] * np.kron((np.outer(g, v) - np.outer(v, g)) / dr, mix)
            + np.kron(np.outer(v, v), potential)
        )
    indices = np.arange(n)[:, None] * 4 * m + np.arange(5 * m)
    size = (4 * n + 1) * m
    i, j = np.broadcast_arrays(indices[:, :, None], indices[:, None, :])
    a = coo_matrix((block.ravel(), (i.ravel(), j.ravel())), shape=(size, size)).tocsc().astype(complex)
    diag = a.diagonal()
    inside = ports(RI, width(RI), k, m, False)
    outside = ports(RO, width(RO), k, m, True)
    diag[:m] -= RI * inside
    diag[-m:] -= RO * outside
    a.setdiag(diag)
    rhs = np.zeros(size, complex)
    rhs[-m] = RO * (outside[0].conjugate() - outside[0])
    sol = spsolve(a, rhs, permc_spec="NATURAL")
    residual = np.linalg.norm(a @ sol - rhs) / np.linalg.norm(rhs)
    reflection = abs(sol[-m] - 1) ** 2
    transmission = RI * inside[0].imag * abs(sol[0]) ** 2 / (RO * outside[0].imag)
    if residual > 1.0e-8 or abs(reflection + transmission - 1) > 1.0e-8:
        raise ArithmeticError("Port flux mismatch")
    if flat:
        b = math.sqrt(k * k - (math.pi / width(RO)) ** 2)
        ref = (hankel1(1, b * RI) / hankel1(1, b * RO)).conjugate()
        phase = np.angle(ref)
    else:
        phase = k * guide.ray(0, ratio)["phase_m"]
    return {
        "flat": flat,
        "cells": n,
        "modes": m,
        "frequency_ratio": ratio,
        "reflected": reflection,
        "transmitted": transmission,
        "phase_offset_rad": float(np.angle(sol[0] * np.exp(-1j * phase))),
        "relative_residual": residual,
        "flux_error": abs(reflection + transmission - 1),
    }


def report():
    rows = [solve(n, 1, flat=True) for n in (48, 96, 192)]
    rows.extend(solve(n, 4) for n in (48, 96, 192, 384))
    rows.extend(solve(192, m) for m in (1, 2, 8, 12))
    rows.extend(solve(192, 8, f) for f in (0.99, 0.999, 1.001, 1.01))
    result = {
        "runs": rows,
        "maximum_flux_error": max(r["flux_error"] for r in rows),
        "maximum_residual": max(r["relative_residual"] for r in rows),
    }
    return result, as_csv(rows)


if __name__ == "__main__":
    result, csv = report()
    save(ROOT / "maxwell.json", result)
    with CSV.open("x") as f:
        f.write(csv)
    print(csv)
