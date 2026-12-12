"""Recompute the clear-sky ozone signal with all 256 thermal g-points at saved states."""
import argparse
from pathlib import Path
import numpy as np
from scipy.constants import Boltzmann
from experiments.continuum import infrared
from .model import NAMES
from .run import Planet, THETA, KINDS
from . import ROOT, save


def outgoing(chem, temperature, ground, gas, ozone):
    n = chem.opt.shape[0]
    dry = chem.air[:n]-gas[:n, 12]
    mix = {k.lower(): gas[:n, NAMES.index(k)]/dry for k in ("H2O", "N2O", "CO2", "N2", "O2", "NO2")}
    mix.update(ch4=1.9e-6, co=1.e-7, o3=ozone[:n]/dry)
    p = chem.air[:n]*Boltzmann*chem.t[:n]
    tau, frac = infrared.gas_optics(p, temperature[:n], dry*chem.dz[:n]*1.e-4, mix)
    up, _, _ = infrared.solve(tau, frac, temperature[:n], ground, emissivity=1., order=6)
    return up[-1].sum()


def compare(planet):
    c = planet.chem
    ground = (planet.t+THETA*(planet.t-planet.prev))[[0, 1, 3, 4]]+273.15
    columns = c.t+np.exp(-c.z[:-1]/6500.)*(ground[:, :, None]-2.-c.t[0])
    full = np.empty((2, c.cells))
    for k in range(2):
        i = 2*k+1
        for j in range(c.cells):
            args = c, columns[i, j], ground[i, j], c.state[i, j]
            full[k, j] = outgoing(*args, c.state[i-1, j, :, 5])-outgoing(*args, c.state[i, j, :, 5])
    # The kernel samples flux before evolving the state. Do this on a disposable snapshot.
    approx = c.update(ground, np.full_like(ground, .29), planet.mu[0], planet.scale[0])[1::2, :, 1]
    return {kind: dict(online_W_m2=x @ planet.weights, full_W_m2=y @ planet.weights,
                       rms_difference_W_m2=np.sqrt((x-y)**2 @ planet.weights))
            for kind, x, y in zip(KINDS, approx, full)}


def run(folder):
    result = {}
    for name in ("t24", "wet24"):
        planet = Planet(4, 24, 20, 12, 2, rain=name == "wet24")
        for year in (100, 300):
            with np.load(folder/name/f"{year}.npz") as snapshot:
                planet.restore(snapshot)
            result[f"{name}_{year}"] = compare(planet)
    save(folder/"infrared.json", result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=ROOT)
    run(parser.parse_args().folder)
