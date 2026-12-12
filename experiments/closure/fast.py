"""Optional kernel for the pinned RRTMGP table layout and black surface."""

import ctypes
import time
from functools import lru_cache
from pathlib import Path

import numpy as np

from experiments.continuum import infrared
from experiments.persistent import save
from experiments.persistent.model import NAMES
from experiments.seasonal import cloud
from experiments.seasonal.direct import pack

from . import ROOT, surface


@lru_cache(maxsize=1)
def kernel():
    g = infrared.load("gas")
    names = ["dry"] + g["gas_names"]
    mapping = dict(zip(g["identifier_minor"], g["gas_minor"]))
    spans, meta, minor = [0], [], []
    for b, (lo, hi) in enumerate(g["bnd_limits_gpt"]):
        if (lo, hi) != (16 * b + 1, 16 * b + 16):
            raise ValueError("Unexpected band layout")
        for side in ("lower", "upper"):
            limits = g["minor_limits_gpt_" + side]
            for i in np.flatnonzero(limits[:, 0] == lo):
                identifier = g["minor_gases_" + side][i]
                gas = g["scaling_gas_" + side][i]
                start = g["kminor_start_" + side][i] - 1
                meta.append(
                    [
                        names.index(mapping[identifier]),
                        g["minor_scales_with_density_" + side][i],
                        names.index(gas) if gas else 0,
                        g["scale_by_complement_" + side][i],
                    ]
                )
                minor.append(g["kminor_" + side][:, :, start : start + 16])
            spans.append(len(meta))
    key = g["key_species"].copy()
    key[(key == 0).all(-1)] = 2
    if len(names) != 20 or key.min() < 0 or key.max() >= 20:
        raise ValueError("Unexpected gas layout")
    tables = [
        np.ascontiguousarray(v, dtype=d)
        for v, d in zip(
            (key, g["vmr_ref"], g["kmajor"], g["plank_fraction"], spans, meta, minor),
            (np.int32, float, float, float, np.int32, np.int32, float),
        )
    ]
    func = ctypes.CDLL(str(Path("build/closure.so").resolve())).interpolate

    def ptr(dtype, shape=None):
        return np.ctypeslib.ndpointer(dtype, shape=shape, flags="C_CONTIGUOUS")

    f = ptr(float)
    func.argtypes = [
        ctypes.c_int,
        f,
        f,
        ptr(np.int32, (16, 2, 2)),
        ptr(float, (14, 20, 2)),
        ptr(float, (14, 60, 9, 256)),
        ptr(float, (14, 60, 9, 256)),
        ptr(np.int32, (33,)),
        ptr(np.int32, (94, 4)),
        ptr(float, (94, 14, 9, 16)),
        f,
        f,
    ]
    func.restype = None
    return func, tables


def optics(p, t, dry, mix):
    g = infrared.load("gas")
    if (
        t.ndim != 1
        or p.shape != t.shape
        or dry.shape != p.shape
        or not len(t)
        or not (
            160 <= t.min() <= t.max() <= 355
            and g["press_ref"][-1] <= p.min() <= p.max() <= g["press_ref"][0]
        )
        or dry.min() <= 0
    ):
        raise ValueError("Invalid atmosphere")
    col = np.stack([dry] + [dry * mix.get(s, 0.0) for s in g["gas_names"]], axis=1)
    if col.shape != (len(t), 20) or not np.isfinite(col).all() or col.min() < 0:
        raise ValueError("Invalid species")
    coords = np.column_stack(
        [
            np.interp(t, g["temp_ref"], np.arange(14)),
            np.interp(-np.log(p), -np.log(g["press_ref"]), np.arange(59)),
            p <= g["press_ref_trop"],
            p,
            t,
        ]
    )
    tau = np.zeros((len(t), 256))
    frac = np.zeros_like(tau)
    func, tables = kernel()
    func(len(t), coords, col, *tables, tau, frac)
    if not all(np.isfinite(a).all() and a.min() >= 0 for a in (tau, frac)):
        raise ArithmeticError("Invalid optics")
    return tau, frac


def absorption_flux(tau, frac, temp, ground, order):
    # The black lower boundary makes both rays independent. Reuse transmission.
    src = infrared.planck(temp, frac)
    bottom = infrared.planck(ground, frac[0])
    x, w = np.polynomial.legendre.leggauss(order)
    up = np.zeros((len(temp) + 1, *bottom.shape))
    down = np.zeros_like(up)
    for m, weight in zip(0.5 * (x + 1), w):
        delta = -np.expm1(-(tau / m))
        a, b = bottom, np.zeros_like(bottom)
        up[0] += weight * m * a
        for i in range(len(temp)):
            j = len(temp) - 1 - i
            a = a + delta[i] * (src[i] - a)
            b = b + delta[j] * (src[j] - b)
            up[i + 1] += weight * m * a
            down[j] += weight * m * b
    return (down - up).sum(-1).T


def transfer(self, mu, cloudy):
    radius, f = cloud.sizes(self)
    sw = cloud.shortwave(self, mu, radius, f) * cloudy
    n = np.count_nonzero(self.pressure >= infrared.load("gas")["press_ref"][-1])
    t = self.t[:, :n].T
    nc = t.shape[1]

    def flat(a):
        return a[:, :n].T.ravel()

    dry = np.repeat(self.air[:n], nc) - flat(self.gas[..., 12])
    mix = {
        s.lower(): flat(self.gas[..., NAMES.index(s)]) / dry
        for s in ("H2O", "O3", "N2O", "CO2", "N2", "O2", "NO2")
    }
    mix.update(ch4=1.9e-6, co=1.0e-7)
    tau, frac = optics(
        np.repeat(self.pressure[:n], nc), t.ravel(), dry * np.repeat(self.dz[:n], nc) * 1.0e-4, mix
    )
    if cloudy:
        tau += cloud.absorption(*(flat(a) for a in (*self.water[:2], radius, f)))
    flux = absorption_flux(tau.reshape(n, nc, -1), frac.reshape(n, nc, -1), t, self.ground, self.order)
    return sw, np.pad(flux, ((0, 0), (0, len(self.dz) - n)), mode="edge")


def benchmark(kind):
    models = [surface.initial(kind, "control") for _ in range(2)]
    models[1].transfer = transfer.__get__(models[1])
    kernel()
    elapsed = np.zeros(2)
    for tick in range(96):
        data = {}
        for i in (tick % 2, 1 - tick % 2):
            start = time.perf_counter()
            data[i] = models[i].step(900)
            elapsed[i] += time.perf_counter() - start
        for a, b in zip(data[0], data[1]):
            np.testing.assert_array_equal(a, b)
        for key, a in pack(models[0]).items():
            np.testing.assert_array_equal(a, pack(models[1])[key])
    with np.load(surface.FOLDER / "control" / kind / "1.npz") as f:
        for key, a in pack(models[1]).items():
            np.testing.assert_array_equal(a, f[key])
    return {
        "reference": elapsed[0],
        "compiled": elapsed[1],
        "speedup": elapsed[0] / elapsed[1],
        "ticks": 96,
    }


if __name__ == "__main__":
    result = {k: benchmark(k) for k in surface.KINDS}
    print(result)
    save(ROOT / "timings.json", result)
