"""Hydrostatic and oscillator-strength costs of the radial index hypothesis."""
import json

import numpy as np
from scipy.constants import Boltzmann, c, e, epsilon_0, m_e
from scipy.integrate import quad
from scipy.optimize import brentq

from . import ROOT, save
from .medium import FIT, R, N0, RED, lorentz_lorenz, shoot


def hydrostatic(height):
    """Prescribe the required number density. Integrate dp/dz = -rho*g from the wall."""
    gas, gravity, temp, p0 = 287., 9.80665, 293.15, 101325.

    def ratio(z):
        return lorentz_lorenz(N0 / (1 - z / R)**2) / lorentz_lorenz(N0)

    p = p0 * (1 - gravity * quad(ratio, 0, height)[0] / (gas * temp))
    return dict(height_m=height, required_ratio=ratio(height), pressure_Pa=p,
                ideal_temperature_K=temp * (p / p0) / ratio(height),
                isothermal_ratio=np.exp(-gravity * height / (gas * temp)))


def equivalent_density(index, resonance_nm):
    """Single bound-electron oscillator, unit strength and bare electron mass."""
    prefactor = epsilon_0 * m_e / e**2 * (2 * np.pi * c * 1.e9)**2
    return prefactor * (index**2 - 1) * (resonance_nm**-2 - RED**-2)


def solve(q, tolerance):
    theta = np.deg2rad(55.)

    def mismatch(resonance, nodes=64):
        angles = [shoot(q, theta, wavelength, resonance, nodes)["angle_deg"]
                  for wavelength in (450., 700.)]
        return abs(angles[1] - angles[0]) * 60 - tolerance

    res = brentq(mismatch, .1, 150.)
    if abs(mismatch(res, 192)) > 1.e-7:
        raise ArithmeticError("Angular solution changed under quadrature refinement")
    wall = equivalent_density(N0, res)
    return dict(target_arcmin=tolerance, resonance_nm=res, wall_m3=wall,
                per_air_molecule=wall * Boltzmann * 293.15 / 101325.,
                source_m3=equivalent_density(N0 / q**2, res),
                damping_limit=shoot(q, theta, RED, res)["damping_at_unit_depth"])


def run():
    q = json.loads(FIT.read_bytes())["kq"][1]
    boundary = brentq(lambda z: hydrostatic(z)["pressure_Pa"], 1000., 5000.)
    return dict(pressure_zero_m=boundary, hydrostatic=[hydrostatic(h) for h in (100., 500., 1000.)],
                oscillator=[solve(q, tolerance) for tolerance in (10., 1., .1)])


if __name__ == "__main__":
    save(ROOT / "constraints.json", run())
