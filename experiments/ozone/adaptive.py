"""Clear-sky angular basis integration. No change to production optics."""
import argparse
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache
import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from labs.concave.advanced import coupled, radiation
from labs.concave.advanced.column_profiles import normalized_exponential_cell_means
from . import midpoint
from .campaign import model

backend = model.backend
bind = backend.batched._bind
DEFAULT = Path("data/ozone_adaptive_2026-12-12")


@lru_cache(maxsize=8)
def basis(ordinates, sun, g):
    # Both terms are linear in their scattering coefficients *before*
    # discrete probability normalization. Integrate each once per angle set.
    mu = np.asarray(ordinates)
    a, b = mu[:, None, None], np.r_[mu, sun][None, :, None]
    count = max(64, 4*len(mu))
    phi = (np.arange(count)+.5)*2*np.pi/count
    c = np.clip(a*b + np.sqrt(1-a*a)*np.sqrt(1-b*b)*np.cos(phi), -1, 1)
    return (.75*(1+c*c)).mean(-1), ((1-g*g)/(1+g*g-2*g*c)**1.5).mean(-1)


def mixture(config, edges, waves, air):
    if config.cloud_liquid_water_g_m3 or config.vertical_profile_policy != "conservative":
        raise ValueError("Only conservative clear-sky profiles")
    mol = air[:, None]*radiation.rayleigh_cross_section(waves, uv_policy="lambda4")
    shape = normalized_exponential_cell_means(edges, 1200.)
    aerosol = (shape[:, None]*config.aerosol_optical_depth_550
               *(waves[None, :]/550)**(-config.aerosol_angstrom)
               *config.aerosol_single_scattering_albedo)
    fraction = aerosol/(mol+aerosol)

    @lru_cache(maxsize=1)
    def slab(wave, ordinates, weights, sun):
        ray, hg = basis(ordinates, sun, config.aerosol_asymmetry)
        f = fraction[:, wave, None, None]
        p = (1-f)*ray+f*hg
        norms = np.asarray(weights) @ p / 2
        if not (np.all(np.isfinite(p)) and np.min(p) >= 0 and np.min(norms) > 0):
            raise ArithmeticError("Invalid scattering probabilities")
        return p/norms[:, None, :], np.max(abs(norms-1), axis=1)

    def redistribute(mu, weights, mu0, phase, g, moments=None, phase_function=None):
        if moments is not None or not getattr(phase_function, "__defaults__", None):
            raise ValueError("Expected the indexed column phase callback")
        layer, wave = phase_function.__defaults__
        p, errors = slab(wave, tuple(mu), tuple(weights), mu0)
        return p[layer, :, :-1], p[layer, :, -1], errors[layer]

    return redistribute


def fast_state(config, edges, waves, temp, air, *args, **kwargs):
    kernel = bind(backend.batched._solve_wavelength,
                  _redistribution=mixture(config, edges, waves, air))
    solve = bind(backend.solve_column, _kernel=kernel)
    state = bind(coupled._radiation_state, radiation=SimpleNamespace(solve_column=solve))
    return state(config, edges, waves, temp, air, *args, **kwargs)


def plan():
    first = midpoint.plan()
    base = first["tasks"]["mid_n4"]
    designs = dict(angle32=(32, .02), joint16=(16, .0001), joint8=(8, .0001),
                   check8=(8, .02), spectral1=(2, .00125), spectral2=(2, .000625),
                   spectral3=(2, .0003125), spectral4=(2, .0001))
    return dict(predictor=model.canonical(first), code=model.sha(Path(__file__).read_bytes()),
                tasks={k: dict(base, n_streams=s, source_relative_tolerance=t)
                       for k, (s, t) in designs.items()})


def run(args):
    folder, key = args
    p = plan()
    path = folder / f"{key}.json"
    model.require(p == json.loads((folder/"design.json").read_bytes()), "Changed design")
    if not path.exists():
        local = SimpleNamespace(AlignedExperiment=model.AlignedExperiment, canonical=model.canonical,
                                backend=SimpleNamespace(_radiation_state=fast_state))
        fields = bind(midpoint.simulate, plan=plan, model=local)(p["tasks"][key])
        model.require(p == plan(), "Changed implementation")
        model.write_new(path, dict(plan=model.canonical(p), fields=fields,
                                   sha256=model.canonical(fields)))
    return key


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=DEFAULT)
    parser.add_argument("--workers", type=int, default=3)
    args = parser.parse_args()
    if not (args.folder/"design.json").exists():
        model.write_new(args.folder/"design.json", plan())
    with ProcessPoolExecutor(args.workers) as pool:
        for key in pool.map(run, [(args.folder, k) for k in plan()["tasks"]]):
            print(key, flush=True)
