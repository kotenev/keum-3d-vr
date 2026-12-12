"""Fixed-state sensitivity to how the hemisphere is partitioned near the horizon."""
import argparse
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from types import SimpleNamespace
import numpy as np
from . import instant
from .adaptive import DEFAULT, model, radiation

# Low-level transport experiment, independent of the supported UI presets.
DESIGN = {"uniform": (16, 24, 32, 40, 48), "quadratic": (4, 8, 16, 32),
          "gauss": (16, 24, 32, 40, 48)}


def mapped(n):
    mu, weights = instant.composite(n)
    # Half-range substitution |mu| = x^2, d|mu| = 2x dx.
    return mu*abs(mu), weights*2*abs(mu)


def run(task):
    name, n = task
    c, z, w, t, air, state = instant.initial(2)
    ordinates = {"gauss": radiation.angular_quadrature,
                 "uniform": instant.composite, "quadratic": mapped}[name]
    mu, weights = ordinates(n)
    model.require(np.isclose(weights.sum(), 2.) and np.isclose(abs(mu)@weights, 1.),
                  "Angular moments")
    inputs = SimpleNamespace(**{**vars(c), "n_streams": n}), z, w, t, air, state
    rates = instant.measure(inputs, w, instant.solve(inputs, w, ordinates))
    print(name, n, rates, flush=True)
    return name, n, rates.tolist()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=DEFAULT)
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    code = model.sha(Path(__file__).read_bytes())
    jobs = sorted([(k, n) for k, levels in DESIGN.items() for n in levels],
                  key=lambda pair: -pair[1])
    results = {k: {} for k in DESIGN}
    with ProcessPoolExecutor(args.workers) as pool:
        for name, n, rates in pool.map(run, jobs):
            results[name][str(n)] = rates
    model.require(code == model.sha(Path(__file__).read_bytes()), "Changed code")
    model.write_new(args.folder/"grazing.json", dict(code=code, unit="m^-2 s^-1",
                    channels=instant.CHANNELS, results=results))
