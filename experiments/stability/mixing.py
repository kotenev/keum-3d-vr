"""Fixed physical vertical diffusion for scalar fields in the lower atmosphere."""

from concurrent.futures import ProcessPoolExecutor

import numpy as np
from scipy.linalg import solve_banded

from experiments.continuum.globe import CP, G

from . import ROOT, fall

FOLDER = ROOT / "mixing"
CASES = [(z, 900) for z in (80, 160, 320, 640)]
K = 10.0


def operator(dz, mass, dt, k):
    """No boundary flux. Face conductance uses the harmonic mean of density."""
    if not (np.all(dz > 0) and np.all(mass > 0) and dt > 0 and k >= 0):
        raise ValueError("Check mixing parameters")
    rho = mass / dz
    z = np.cumsum(dz)[:-1]
    conductance = 2 * k * (1.0 - z / dz.sum()) / (dz[:-1] / rho[:-1] + dz[1:] / rho[1:])
    flux = dt * conductance
    matrix = np.zeros((3, len(mass)))
    matrix[0, 1:] = -flux
    matrix[2, :-1] = -flux
    matrix[1] = mass - matrix[0] - matrix[2]
    return matrix


def diffuse(p, dt):
    k = len(p.mass) * 6 // 20
    mass = p.mass[:k]
    dz = p.dz[:k]
    air = p.air[:k]
    geopotential = G * 0.5 * (p.z[:k] + p.z[1 : k + 1]) / CP
    # Diffuse mixing ratios, condensate mass fractions and dry static energy/CP.
    rhs = np.concatenate(
        (
            p.gas[:, :k, :] / air[:, None],
            p.water[:, :, :k].transpose(1, 2, 0) / mass[:, None],
            (p.t[:, :k] + geopotential)[..., None],
        ),
        axis=2,
    )
    y = rhs.transpose(1, 0, 2).reshape(k, -1)
    result = solve_banded((1, 1), operator(dz, mass, dt, K), mass[:, None] * y)
    x = result.reshape(k, len(p.t), 26).transpose(1, 0, 2)
    p.gas[:, :k, :] = x[:, :, :22] * air[:, None]
    p.water[:, :, :k] = x[:, :, 22:25].transpose(2, 0, 1) * mass
    p.t[:, :k] = x[:, :, 25] - geopotential


class Mixed(fall.Plume):
    def phases(self, model, dt):
        diffuse(self, dt)
        return super().phases(model, dt)


def run(task):
    fall.run(task, Mixed, FOLDER)


if __name__ == "__main__":
    FOLDER.mkdir(exist_ok=False)
    with ProcessPoolExecutor(2) as pool:
        list(pool.map(run, [(c, k) for c in CASES for k in fall.KINDS]))
