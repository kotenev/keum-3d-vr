"""Advance EUV and ions and exchange shared neutrals across the 100 km interface."""
import numpy as np
from scipy.constants import atomic_mass, Boltzmann
from experiments.continuum.plasma import ion, MASS, diffuse, secondary

REF = ion.reference_thermosphere()
EDGES = REF["z_edges_m"]
DZ = np.diff(EDGES)
T = REF["temperature_K"]
TI, TE = np.maximum(300., T), np.maximum(500., T)
SPECIES = ion.ion_mechanism(300, 500)["species"]
SUN = ion.euvac_spectrum(80., 80.)["photons_m2_s_per_bin"]


def initial():
    return {k: REF["concentrations_m3"].get(k, np.zeros_like(T)).copy() for k in SPECIES}


def exchange(neutral, plasma, lower_dz, dt, diffusion=10.):
    # Constant-density flux law on the two adjacent cells. Exchange equal molecule counts.
    length = dt*diffusion/(.5*(lower_dz+DZ[0]))
    if length < 0 or length >= min(DZ[0], lower_dz):
        raise ValueError("Interface CFL")
    moved = {}
    for key in ("O", "O2", "N2", "NO", "O1D", "O1S"):
        amount = length*(plasma[key][0]-neutral[key][-1])
        neutral[key][-1] += amount/lower_dz
        plasma[key][0] -= amount/DZ[0]
        moved[key] = amount
    return moved


def transport(state, dt):
    d = np.minimum(1.e7, 1.e21/sum(state[k] for k in ion.ABSORBERS))
    gravity = 9.80665*(6371000/(6371000+REF["z_m"]))**2
    for k, m in MASS.items():
        scale = Boltzmann*(TI+TE)/(m*atomic_mass*gravity)
        state[k] = diffuse(state[k], EDGES, d, scale, dt)
    state["e"] = sum(state[k] for k in ion.IONS)


def step(x, mu, factor, dt):
    transport(x, dt/2)
    rad = ion.euv_photoionization(EDGES, x, np.rad2deg(np.arccos(mu)),
                                  incident_photons_m2_s_per_bin=SUN*factor)
    events, _ = secondary(x, rad, dt, .5)
    result = ion.integrate_ionosphere(x, T, TI, TE, rad["photoionization_s1"], dt, temperature_policy="clip")
    state = result["concentrations_m3"]
    transport(state, dt/2)
    glow = {line["name"]: float(line["integrated_photons_m3"] @ DZ)/(2*dt)
            for line in result["emission_lines"]}
    return state, glow, dict(secondary_m2=events@DZ, electrons_m2=state["e"]@DZ,
                             charge=result["diagnostics"]["max_relative_charge_error"])
