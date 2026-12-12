"""Refine the driven energy column. SW is two-stream, LW angles are refined."""
import argparse
from concurrent.futures import ProcessPoolExecutor
import json
from pathlib import Path
from types import SimpleNamespace
import numpy as np
from . import ROOT, joint, linked, save, sha
from .joint import bind, model, photodata

PLAN = ROOT / "thermal.json"


def design():
    return dict(levels=[1, 2, 3, 4], upstream=joint.design(),
                method="SW two-stream with L spectral subdivisions, 140L layers, 2L LW angles "
                       "per hemisphere, L steps. Fixed condensate, EUV and correlated-k tables.",
                code={Path(m.__file__).name: sha(Path(m.__file__).read_bytes())
                      for m in (linked, linked.energy, linked.ir)} | {"thermal.py": sha(Path(__file__).read_bytes())},
                gate="Unchanged POLICY for loss and final column across all four levels")


def run(task):
    folder, level = task
    plan = json.loads(PLAN.read_bytes())
    if design() != plan or level not in plan["levels"]:
        raise ValueError("Stale design")
    params = dict(plan["upstream"]["base"], vertical_refinement=level, coupling_step_s=20./level)
    config = model.AlignedExperiment.from_dict(params)
    z, w = config.grids()
    waves = joint.split(w, level)
    ref = photodata.reference_atmosphere(z, vertical_profile_policy="conservative")

    def initial(n):
        if n != 2:
            raise ValueError(n)
        return (config, z, waves, np.array(ref["T_K"]), np.array(ref["air_number_density_m3"]),
                {k: np.array(v) for k, v in ref["concentrations_m3"].items()})

    def solve(*args, **kwargs):
        return linked.ir.solve(*args, **dict(kwargs, order=2*level))

    instant = SimpleNamespace(initial=initial)
    energy = SimpleNamespace(simulate=bind(linked.energy.simulate, instant=instant))
    ir = SimpleNamespace(**dict(vars(linked.ir), solve=solve))
    simulate = bind(linked.simulate, instant=instant, energy=energy, ir=ir)
    fields = simulate(1, True, 20./level)
    fields.update(lw_order=2*level, level=level, design=model.canonical(plan))
    if design() != plan:
        raise ValueError("Model changed")
    save(folder / f"level_{level}.json", dict(fields=fields, sha256=model.canonical(fields)))
    return level, fields["loss_m2"], fields["residual_J_m2"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=ROOT / "thermal")
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--levels", nargs="+", type=int)
    args = parser.parse_args()
    if not PLAN.exists():
        save(PLAN, design())
    levels = args.levels or design()["levels"][::-1]
    with ProcessPoolExecutor(args.workers) as pool:
        for record in pool.map(run, [(args.folder, i) for i in levels]):
            print(record, flush=True)
