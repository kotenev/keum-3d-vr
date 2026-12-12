"""Conservative sublayer integration of saturation and cloud cover."""

import argparse
import ctypes
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache
from pathlib import Path
from unittest.mock import patch

import numpy as np

from experiments.diurnal.moist import LF, LV, capacity
from experiments.equilibrium import mesh
from experiments.persistent.model import atmosphere
from experiments.seasonal import cloud

from . import ROOT

FOLDER = ROOT / "cloud"
SCALE = 200
SUBGRID = 240
HORIZONTAL = [(12, 40, 450), (20, 40, 450), (24, 40, 450)]


@lru_cache(maxsize=1)
def kernel():
    func = ctypes.CDLL(str(Path("build/bench-phase.so").resolve())).partition
    ptr = np.ctypeslib.ndpointer(np.float64, flags="C_CONTIGUOUS")
    func.argtypes = [ctypes.c_int] * 4 + [ctypes.c_double] * 3 + [ptr] * 7
    func.restype = ctypes.c_int
    return func


@lru_cache(maxsize=1)
def table():
    return capacity(123 + np.arange(209 * SCALE + 1) / SCALE, 1.0)[0]


@lru_cache(maxsize=12)
def samples(layers, fine):
    if layers <= 0 or fine < layers or fine % layers or layers % 20:
        raise ValueError("Nested layers required")
    r = fine // layers
    z, t, air, _ = atmosphere(fine)
    n = 6 * fine // 20
    depth = np.diff(z)[:n].reshape(-1, r)
    ratio = air[:n].reshape(-1, r) * depth
    ratio /= ratio.sum(1, keepdims=True)
    ref = t[:n].reshape(-1, r)
    delta = ref - (ref * ratio).sum(1, keepdims=True)
    return ratio, delta, depth


def partition(t, gas, liquid, ice, dz, heat, width, fine=SUBGRID):
    if t.ndim != 2 or dz.ndim != 1 or t.size == 0 or len(dz) * 10 % 3 or not 0 < width < 1:
        raise ValueError("Invalid column")
    layers = len(dz) * 10 // 3
    mass, offset, depth = samples(layers, fine)
    data = np.stack((t, gas, liquid, ice), axis=-1)
    if (
        t.shape[1] != len(dz)
        or heat.shape != dz.shape
        or heat.min() <= 0
        or not np.isfinite(data).all()
        or not np.isfinite(heat).all()
        or data[:, :, 1:].min() < 0
        or not np.allclose(dz, depth.sum(1), rtol=1.0e-12, atol=0.0)
    ):
        raise ValueError("Invalid state")
    out = np.empty((*t.shape, 5))
    status = kernel()(
        t.size,
        len(dz),
        fine // layers,
        SCALE,
        LV,
        LF,
        width,
        table(),
        mass,
        offset,
        depth,
        np.ascontiguousarray(heat, dtype=float),
        np.ascontiguousarray(data, dtype=float),
        out,
    )
    if status or not np.isfinite(out).all():
        raise ArithmeticError(("Partition failed", status))
    return tuple(np.moveaxis(out, -1, 0))


def run(task):
    # The existing driver is reused intact. Process-local substitution only.
    with patch.object(mesh, "FOLDER", FOLDER), patch.object(cloud, "equilibrium", partition):
        mesh.run(task)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--jobs", type=int, default=3)
    group = cli.add_mutually_exclusive_group()
    group.add_argument("--fine", action="store_true")
    group.add_argument("--horizontal", action="store_true")
    args = cli.parse_args()
    FOLDER.mkdir(parents=True, exist_ok=True)
    cases = [mesh.FINE] if args.fine else HORIZONTAL if args.horizontal else mesh.CASES
    with ProcessPoolExecutor(args.jobs) as pool:
        list(pool.map(run, [(c, k) for c in cases for k in mesh.KINDS]))
