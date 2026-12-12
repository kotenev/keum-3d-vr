"""Cross-check the predictor on 280 cells and vary one input at a time."""
from concurrent.futures import ProcessPoolExecutor
import argparse
import json
from pathlib import Path

from . import midpoint
from .campaign import model


def plan():
    first = midpoint.plan()
    base = first["tasks"]["mid_n4"]
    variants = {"streams4": {"n_streams": 4}, "streams8": {"n_streams": 8},
                "spectrum": {"source_relative_tolerance": 0.01},
                "tight": {"chemistry_rtol": 1e-9}, "closed_layers": {"eddy_diffusivity_m2_s": 0}}
    tasks = {f"fine_n{n}": dict(base, vertical_refinement=2, coupling_step_s=20/n)
             for n in (8, 4, 2, 1)}
    tasks.update({key: dict(base, **value) for key, value in variants.items()})
    return dict(upstream_sha256=first["upstream_sha256"], policy=first["policy"],
                predictor_sha256=first["runner_sha256"], runner_sha256=model.sha(Path(__file__).read_bytes()),
                tasks=tasks, time_refinements=[1, 2, 4, 8], observational_validation=False)


def run(args):
    directory, name = args
    p = plan()
    model.require(p == json.loads((directory / "plan.json").read_bytes()), "Plan changed")
    path = directory / f"{name}.json"
    if not path.exists():
        # Use the same integrator with this experiment's fixed parameter table.
        simulate = model.backend.batched._bind(midpoint.simulate, plan=plan)
        data = simulate(p["tasks"][name])
        model.require(p == plan(), "Implementation changed during run")
        model.write_new(path, dict(plan=model.canonical(p), fields=data, sha256=model.canonical(data)))
    return name


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--workers", type=int, default=2)
    args = parser.parse_args()
    p = plan()
    if not (args.directory / "plan.json").exists():
        model.write_new(args.directory / "plan.json", p)
    with ProcessPoolExecutor(args.workers) as pool:
        for name in pool.map(run, [(args.directory, t) for t in p["tasks"]]):
            print(name, flush=True)
