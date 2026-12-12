"""Current-composition clear-sky transfer for both members of each climate pair."""
import ctypes as ct
from functools import lru_cache
from pathlib import Path
import numpy as np
from scipy.constants import Boltzmann
from experiments.continuum import infrared
from experiments.persistent.model import ARRAY, INTS, NAMES, atmosphere

LIB = Path("build/trajectory.so")
# The continuum terms depend on pressure, instantaneous water and total density.
TERMS = {("h2o", "h2o", 1, 1): 2, ("h2o", "h2o", 1, 0): 3,
         ("co2", "", 0, 0): 4, ("o3", "", 0, 0): 5, ("n2o", "", 0, 0): 6,
         ("co", "", 0, 0): 7, ("o2", "", 1, 0): 8,
         ("n2", "", 1, 0): 9, ("n2", "n2", 1, 0): 10}


@lru_cache(maxsize=2)
def coefficients(layers):
    """Only pressure is fixed. Interpolate microscopic coefficients, never climate responses."""
    _, t, air, _ = atmosphere(layers)
    g = infrared.load("gas")
    p = air*Boltzmann*t
    p = p[p >= g["press_ref"][-1]]
    n = len(p)
    region = (p <= g["press_ref_trop"]).astype(int)
    press = np.interp(-np.log(p), -np.log(g["press_ref"]), np.arange(59))
    np.testing.assert_array_equal(g["temp_ref"], np.arange(160, 356, 15))
    if (g["gas_names"][:6] != ["h2o", "co2", "o3", "n2o", "co", "ch4"]
            or [NAMES[i] for i in (3, 5, 6, 7, 12, 21)] != ["O2", "O3", "N2", "CO2", "H2O", "N2O"]):
        raise ValueError("Unexpected gas layout")
    minor = dict(zip(g["identifier_minor"], g["gas_minor"]))
    table = np.zeros((16, n, 14, 9, 11, 16))
    meta = np.empty((16, n, 17))
    for band, (lo, hi) in enumerate(g["bnd_limits_gpt"]):
        for i, r in enumerate(region):
            side = ("lower", "upper")[r]
            a, c = g["key_species"][band, r]
            if a == c == 0:
                a = c = 2
            if max(a, c) > 6 or hi-lo != 15:
                raise ValueError("Unexpected absorbers")
            meta[band, i, :3] = a, c, .01*p[i]
            meta[band, i, 3:] = g["vmr_ref"][:, a, r]/g["vmr_ref"][:, c, r]
            j = min(57, int(press[i]))
            for pi in (j, j+1):
                for term, key in enumerate(("kmajor", "plank_fraction")):
                    table[band, i, :, :, term] += (1-abs(press[i]-pi))*g[key][:, pi+r, :, lo-1:hi]
            for m in np.flatnonzero(g["minor_limits_gpt_"+side][:, 0] == lo):
                gas = minor[g["minor_gases_"+side][m]]
                if gas not in ("h2o", "o3", "co2", "co", "n2o", "o2", "n2", "ch4", "no2"):
                    continue
                key = (gas, g["scaling_gas_"+side][m], g["minor_scales_with_density_"+side][m],
                       g["scale_by_complement_"+side][m])
                j0 = g["kminor_start_"+side][m]-1
                table[band, i, :, :, TERMS[key]] += g["kminor_"+side][:, :, j0:j0+16]
    x, w = np.polynomial.legendre.leggauss(6)
    return table, meta, np.ascontiguousarray(np.pi*g["totplnk"]), 2/(x+1), w*(x+1)/2


@lru_cache(maxsize=1)
def kernel():
    fun = ct.CDLL(str(LIB.resolve())).pair_flux
    fun.argtypes = [ct.c_int]*5+[INTS]+[ARRAY]*16
    fun.restype = None
    return fun


def flux(c, ground, albedo, mu, scale):
    ground, albedo, mu, scale = [np.ascontiguousarray(a, float) for a in (ground, albedo, mu, scale)]
    nz, nw = len(c.t), len(c.solar)
    if (any(v.shape != (4, c.cells) for v in (ground, albedo, mu, scale))
            or c.state.shape != (4, c.cells, nz, 22) or c.spec.shape != (101, nw, 29)
            or c.ids.shape != (12,) or not np.all((c.ids >= 0) & (c.ids < 22))
            or not np.all(c.state[..., 12] < c.air) or not np.isfinite(c.state).all() or c.state.min() < 0
            or not (160 <= ground.min() <= ground.max() <= 355 and 0 < mu.min() <= mu.max() <= 1
                    and 0 <= scale.min() <= scale.max() < 5 and 0 <= albedo.min() <= albedo.max() <= 1)):
        raise ValueError("Invalid input to paired radiation")
    t = c.t+np.exp(-c.z[:-1]/6500.)*(ground[:, :, None]-2.-c.t[0])
    if not 160 <= t.min() <= t.max() <= 355:
        raise ValueError("Temperature outside Planck table")
    table, meta, planck, secant, weights = coefficients(nz)
    result = np.empty((4, c.cells, 2))
    kernel()(c.cells, nz, table.shape[1], nw, c.workers, c.ids, c.air, c.dz, t, ground, c.state,
             table, meta, planck, secant, weights, c.spec, c.solar, mu, scale, albedo, result)
    if not np.isfinite(result).all() or result.min() < 0:
        raise ArithmeticError("Nonphysical outgoing flux")
    return result
