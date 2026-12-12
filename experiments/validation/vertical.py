"""Conservative layer splitting for identical initial column and heat inventories."""

import numpy as np
from scipy.constants import Avogadro, Boltzmann

from experiments.coupled.tiles import MOLAR
from experiments.persistent.model import atmosphere


def refine(p, layers):
    if layers <= 20 or layers % 20 or p.time != 0 or len(p.mass) != 20:
        raise ValueError("Require nested layers at initialization")
    original_energy = p.energy()
    r = layers // 20
    z, ref, air, _ = atmosphere(layers)
    dz = np.diff(z)
    mass = air * dz * MOLAR / Avogadro
    grouped = mass.reshape(20, r)
    np.testing.assert_allclose(grouped.sum(1), p.mass, rtol=3e-14)
    # Restore the original mass-weighted reference in every parent, retaining
    # sublayer lapse rates. All children inherit the same anomaly and mixing ratios.
    parent = (ref.reshape(20, r) * grouped).sum(1) / p.mass
    ref = ref + np.repeat(p.ref - parent, r)
    p.t = ref + np.repeat(p.t - p.ref, r, axis=1)
    p.gas = np.repeat(p.gas / p.air[:, None], r, axis=1) * air[:, None]
    p.water = np.repeat(p.water / p.mass, r, axis=2) * mass
    p.u, p.v = (np.repeat(v, r, axis=0) for v in (p.u, p.v))
    p.z, p.ref, p.air, p.dz, p.mass = z, ref, air, dz, mass
    p.pressure = air * ref * Boltzmann
    p.cover = np.zeros_like(p.t)
    np.testing.assert_allclose(p.inventory(), p.start, rtol=2e-13)
    np.testing.assert_allclose(p.total_water(), p.start_water, rtol=2e-13)
    np.testing.assert_allclose(p.energy(), original_energy, rtol=2e-13)
