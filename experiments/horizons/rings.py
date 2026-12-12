"""Axisymmetric stationary illumination control, full column physics without horizontal flow."""
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from types import SimpleNamespace
import argparse
import numpy as np
from scipy.integrate import quad, simpson
from experiments.coupled import tiles, planet, replay_pairs
from experiments.continuum.joint import bind
from research_tools.atmosphere_convergence import analyze_sequence
from . import ROOT, save, sha
from .climate import Q
from .sphere import KINDS

LEVELS = (16, 32, 64, 128)


def geometry(q, x):
    distance = np.sqrt(1+q*q-2*q*x)
    return (x-q)/distance, distance**-2


def norm(q):
    return 2*quad(lambda x: np.prod(geometry(q, x)), q, 1.)[0]


def control(task):
    s, mu, factor = task
    grid = SimpleNamespace(n=1, lat=np.zeros((1, 1)), lon=np.full((1, 2), np.arccos(s)))
    init = bind(planet.initialize, project=lambda g, u, v: (u, v))
    lower, ions, t, ground, water, *_ = init(grid)
    lower, ions = [{k: v[:, 0, 0].copy() for k, v in z.items()} for z in (lower, ions)]
    t, ground, water = t[:, 0, 0], ground[0, 0], water[:, :, 0, 0]
    rain = 0.
    for _ in range(3):
        lower, ions, t, ground, water, info = tiles.physics(
            (lower, ions, t, ground, water, mu, factor, 20., True))
        rain += info["precip"]
        if not (info["charge"] < 1.e-8 and abs(info["residual_J_m2"]) < .001):
            raise ArithmeticError(info)
    return [float(tiles.DZ @ (tiles.REF["O3"]-lower["O3"])), info["olr"], info["electrons_m2"], rain]


def tasks(kind, n):
    q = Q if kind == "inverse" else 0.
    factor = norm(q)
    for x in np.linspace(-1., q, n//4+1):
        yield (x, 0., 0.)
    # One-sided limit at sunrise. Cluster points where mu changes rapidly.
    for u in np.linspace(0., 1., n+1):
        x = q+(1-q)*u**2
        mu, f = geometry(q, x)
        yield (x, mu, f/factor)


def integrate(kind, values):
    q = Q if kind == "inverse" else 0.
    estimates = []
    for n in LEVELS:
        step = LEVELS[-1]//n
        cut = LEVELS[-1]//4+1
        dark, sun = values[:cut:step], values[cut::step]
        u = np.linspace(0., 1., n+1)
        estimates.append(.5*(1+q)*simpson(dark, dx=4/n, axis=0)
                         +(1-q)*simpson(sun*u[:, None], x=u, axis=0))
    return {k: analyze_sequence(LEVELS, v.tolist()) for k, v in
            zip(("loss_m2", "olr", "electrons_m2", "rainout"), np.array(estimates).T, strict=True)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=ROOT)
    parser.add_argument("--jobs", type=int, default=5)
    args = parser.parse_args()
    with ProcessPoolExecutor(args.jobs, initializer=replay_pairs.initialize) as pool:
        for kind in KINDS:
            points = list(tasks(kind, LEVELS[-1]))
            values = np.array(list(pool.map(control, points)))
            scores = integrate(kind, values)
            print(kind, scores["loss_m2"]["values"], flush=True)
            save(args.folder/(kind+"_rings.json"), dict(points=points, values=values.tolist(),
                 scores=scores, code=sha(Path(__file__).read_bytes())))
