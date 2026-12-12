"""Necessary oscillator strength over a transparent interval, independent of pole count."""
import json

import numpy as np
from scipy.constants import c, e, epsilon_0, m_e, m_p
from scipy.integrate import quad

from . import ROOT, save
from .medium import R, RED, N0, FIT


def bound(q, blue_nm):
    if not (0 < q < 1 and 0 < blue_nm < RED):
        raise ValueError("Invalid shell or spectral interval")
    # For y=omega² and S=sum of oscillator strengths, Cauchy-Schwarz gives
    # S dχ/dy >= χ². Integrate -d(1/χ)/dy along a transparent interval
    # starting with positive χ. A finite χ at the blue end implies S > χ_red Δy.
    delta = (2*np.pi*c*1e9)**2 * (blue_nm**-2 - RED**-2)
    per_chi = epsilon_0*m_e/e**2 * delta
    wall = per_chi * (N0**2 - 1)
    source = per_chi * (N0**2 / q**4 - 1)
    # Whole isotropic spherical shell from qR to R. A path-only hypothesis
    # need not occupy this volume, so separately report the local condition.
    integral = N0**2 * (1/q - 1) - (1 - q**3)/3
    numeric = quad(lambda x: x*x*((N0/x**2)**2 - 1), q, 1., epsrel=1e-12)[0]
    if abs(integral/numeric - 1) > 1e-10:
        raise ArithmeticError("Shell integral mismatch")
    count = 4*np.pi*R**3 * per_chi * integral
    return dict(blue_nm=blue_nm, red_nm=RED, wall_m3=wall, source_m3=source,
                shell_electrons=count, electron_mass_kg=count*m_e,
                hydrogen_equivalent_kg=count*(m_p + m_e))


def run():
    q = json.loads(FIT.read_bytes())["kq"][1]
    return [bound(q, wavelength) for wavelength in (550., 450., 400.)]


if __name__ == "__main__":
    save(ROOT / "bandwidth.json", run())
