"""Matched temporal refinement. Compare each original grid with two full half steps."""
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import argparse
import numpy as np
from experiments.continuum import joint
from . import column, ROOT, sha, save, read


def design():
    return dict(column.design(), time="2L full coupled steps. All other axes identical to column.json.",
                primary=[3, 4, 5, 6], additional="Report 2..6 as well as 3..6, no threshold change.",
                runner=sha(Path(__file__).read_bytes()))


def run(task):
    folder, level, workers = task
    plan = read("substeps.json")
    if plan != design() or level not in plan["levels"]:
        raise ValueError(level)
    config, base, seed, *_ = joint.instant.initial(2)
    z = joint.split(np.unique(np.r_[base, np.arange(0., 8001., 400.)]), level)
    waves = joint.split(seed, level)
    t, air, x = column.atmosphere(z)
    ground = t[0]
    initial, t0 = x, t.copy()
    liquid, ice = column.linked.paths(z)
    glow = {k: v/600. for k, v in column.audit.read("plasma/secondary.json")["photons_m2"].items()}
    spec = column.light.Spectrum(waves)
    history = []
    for i in range(2*level):
        x, t, ground, row = column.step(config, spec, level+2, workers, z, t, air, x, ground,
                                        liquid, ice, np.sin(np.deg2rad(35)), glow, 10./level)
        history.append(dict(row, time_s=(i+1)*10./level))
        print(level, i+1, row["ozone_m2"], row["residual_J_m2"], flush=True)
    elements = [joint.coupled._element_columns(v, z, column.kinetics.MECH) for v in (initial, x)]
    drift = max(abs(elements[1][k]/v-1) for k,v in elements[0].items() if v)
    summary = dict(level=level, edges=z.tolist(), initial=initial["O3"].tolist(), final=x["O3"].tolist(),
                   delta_temperature_K=(t-t0).tolist(), delta_ground_K=ground-t0[0],
                   max_element_drift=drift, dt=10./level, history=history, angles=2*(level+2),
                   waves=len(waves), native=spec.count, design=joint.model.canonical(plan))
    if drift > 1e-8 or plan != design():
        raise ArithmeticError("Inventory or design changed")
    save(folder/f"level_{level}.json", summary)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=ROOT/"substeps")
    parser.add_argument("--levels", type=int, nargs="+", default=column.LEVELS[::-1])
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--jobs", type=int, default=3)
    args = parser.parse_args()
    if not (ROOT/"substeps.json").exists():
        save(ROOT/"substeps.json", design())
    with ProcessPoolExecutor(args.jobs) as pool:
        list(pool.map(run, [(args.folder, i, args.workers) for i in args.levels]))
