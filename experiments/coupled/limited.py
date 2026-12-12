"""Second-order tracer transport experiment on the same moist-convection problem."""
import argparse
import ctypes
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace
import numpy as np
from experiments.continuum import weather, joint
from . import mesh, ROOT, save, sha, read

LEVELS = [3, 4, 5, 6]


@lru_cache(maxsize=1)
def kernel():
    fun = ctypes.CDLL(str(Path("build/coupled-transport.so").resolve())).transport
    vec = np.ctypeslib.ndpointer(dtype=np.float64, flags="C_CONTIGUOUS")
    fun.argtypes = [ctypes.c_int]*2 + [ctypes.c_double]*3 + [vec]*6
    fun.restype = ctypes.c_int
    return fun


def tendency(x, flux, rho, spacing, K=5.):
    nz, n, m = x.shape
    if not (n == m and min(nz, n) >= 3 and len(set(spacing)) == 1 and len(flux) == 3
            and rho.shape == (nz, 1, 1) and min(spacing) > 0 and min(rho.ravel()) > 0
            and all(a.shape == x.shape for a in flux)):
        raise ValueError("Expected a uniform grid and density depending only on height")
    result = np.empty(x.shape)
    arrays = [np.ascontiguousarray(v, dtype=float) for v in (rho, *flux, x)]
    if kernel()(nz, n, spacing[0], 1., K, *arrays, result):
        raise ArithmeticError("Transport error")
    return result


def design():
    return dict(mesh.design(), levels=LEVELS, time_controls=[],
                method="SSPRK2 on frozen mass flux with minmod slopes, all advected quantities, dt 1 s",
                cpp=sha(Path(__file__).with_name("transport.cpp").read_bytes()),
                wrapper=sha(Path(__file__).read_bytes()))


def run(task):
    module = SimpleNamespace(**dict(vars(weather), simulate=joint.bind(weather.simulate, tendency=tendency)))
    joint.bind(mesh.run, weather=module, design=design)(task)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=ROOT/"limited")
    parser.add_argument("--levels", type=int, nargs="+", default=LEVELS[::-1])
    parser.add_argument("--jobs", type=int, default=3)
    args = parser.parse_args()
    if not (ROOT/"limited.json").exists():
        save(ROOT/"limited.json", design())
    if not set(args.levels) <= set(LEVELS) or read("limited.json") != design():
        raise ValueError("Unexpected design")
    with ProcessPoolExecutor(args.jobs) as pool:
        list(pool.map(run, [(args.folder, i, 1.) for i in args.levels]))
