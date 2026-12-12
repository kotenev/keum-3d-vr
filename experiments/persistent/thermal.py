"""Pack only bands in which ozone matters. Other bands cancel in the paired difference."""
import ctypes as ct
from functools import lru_cache
import numpy as np
from scipy.constants import Boltzmann
from experiments.continuum import infrared
from .model import ARRAY, atmosphere, native


@lru_cache(maxsize=3)
def pack(layers):
    z, t, air, _ = atmosphere(layers)
    g = infrared.load("gas")
    p = air*Boltzmann*t
    p = p[p >= g["press_ref"][-1]]
    n = len(p)
    region = (p <= g["press_ref_trop"]).astype(int)
    press = np.interp(-np.log(p), -np.log(g["press_ref"]), np.arange(59))
    np.testing.assert_array_equal(g["temp_ref"], np.arange(160, 356, 15))
    names = ["dry"]+g["gas_names"]
    if names[:6] != ["dry", "h2o", "co2", "o3", "n2o", "co"]:
        raise ValueError("Gas layout")
    minor = dict(zip(g["identifier_minor"], g["gas_minor"]))
    bands = []
    for b, (lo, hi) in enumerate(g["bnd_limits_gpt"]):
        active = 3 in g["key_species"][b]
        for side in ("lower", "upper"):
            ids = np.flatnonzero(g["minor_limits_gpt_"+side][:, 0] == lo)
            active |= any(minor[g["minor_gases_"+side][i]] == "o3" for i in ids)
        if active:
            bands.append(b)
    if bands != [3, 4, 6, 7, 12]:
        raise ValueError("Gas table bands changed")
    table = np.zeros((5, n, 14, 9, 8, 16))
    meta = np.empty((5, n, 17))
    for k, b in enumerate(bands):
        lo, hi = g["bnd_limits_gpt"][b]
        for i, r in enumerate(region):
            side = ("lower", "upper")[r]
            a, c = g["key_species"][b, r]
            if a == c == 0:
                a = c = 2
            if max(a, c) > 5 or hi-lo != 15:
                raise ValueError("Unexpected band layout")
            meta[k, i, :3] = a, c, .01*p[i]
            meta[k, i, 3:] = g["vmr_ref"][:, a, r]/g["vmr_ref"][:, c, r]
            j = min(57, int(press[i]))
            for pi in (j, j+1):
                for term, key in enumerate(("kmajor", "plank_fraction")):
                    table[k, i, :, :, term] += (1-abs(press[i]-pi))*g[key][:, pi+r, :, lo-1:hi]
            for m in np.flatnonzero(g["minor_limits_gpt_"+side][:, 0] == lo):
                gas = minor[g["minor_gases_"+side][m]]
                if gas not in names[:6]:
                    if gas in ("ch4", "o2", "n2", "no2"):
                        raise ValueError("Unhandled active gas")
                    continue
                if g["minor_scales_with_density_"+side][m]:
                    if gas != "h2o" or g["scaling_gas_"+side][m] != "h2o":
                        raise ValueError("Unexpected continuum")
                    term = 2 if g["scale_by_complement_"+side][m] else 3
                else:
                    term = {"co2": 4, "o3": 5, "n2o": 6, "co": 7}[gas]
                start = g["kminor_start_"+side][m]-1
                table[k, i, :, :, term] += g["kminor_"+side][:, :, start:start+16]
    x, w = np.polynomial.legendre.leggauss(6)
    planck = np.pi*g["totplnk"][bands]
    return table, meta, planck, 2/(x+1), w*(x+1)/2


def feedback(chem, ground, temperature):
    if (ground.shape != (4, chem.cells) or temperature.shape != (4, chem.cells, len(chem.t))
            or chem.state.shape != temperature.shape+(22,)
            or any(not 160 <= v.min() <= v.max() <= 355 for v in (ground, temperature))
            or not np.all(chem.state[:, :, :, 12] < chem.air)):
        raise ValueError("Invalid thermal input")
    table, *data = pack(len(chem.t))
    result = np.empty((2, chem.cells))
    solve = native()[0].thermal
    solve.argtypes = [ct.c_int]*4+[ARRAY]*11
    solve.restype = None
    solve(chem.cells, len(chem.t), table.shape[1], chem.workers, chem.air, chem.dz,
          temperature, ground, chem.state, table, *data, result)
    return result
