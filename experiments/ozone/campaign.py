"""Recompute 20 s AFGL cases with the original solver and retain O3 fields."""
import argparse
from concurrent.futures import ProcessPoolExecutor
import json
from pathlib import Path
import time

from research_tools import atmosphere_knot_aligned as model

ROOT = model.ROOT
BASE = ROOT / "data/research_followup_2026-12-11/ozone-knot-aligned"
OUTPUT = ROOT / "data/ozone_joint_2026-12-12"


def plan():
    original = model.read_plan(BASE)
    tasks = {}
    for level in (1, 2):
        for steps in (1, 2, 4, 8, 16):
            name = f"z{level}_n{steps}"
            tasks[name] = dict(original["tasks"][f"r{level}_height"], coupling_step_s=20/steps)
    return dict(upstream_sha256=original["plan_sha256"], policy=original["policy"],
                runner_sha256=model.sha(Path(__file__).read_bytes()), tasks=tasks,
                observables=["final_column", "loss"], time_steps=[1, 2, 4, 8, 16],
                vertical_levels=[1, 2, 3, 4], observational_validation=False)


def extract(result):
    d = result["diagnostics"]
    model.require(d["source_unchanged_during_run"] and result["status"] == "completed",
                  "Run incomplete or solver changed")
    return dict(parameters=result["parameters"], runtime=result["runtime"],
                sources=result["source_binding"]["sha256"], backend=result["execution_backend"],
                edges=result["grid"]["z_edges_m"],
                wavelengths_sha256=model.canonical(result["grid"]["wavelengths_nm"]),
                initial=result["initial_concentrations_m3"]["O3"],
                final=result["concentrations_m3"]["O3"],
                history=[[h["time_s"], h["species_columns_m2"]["O3"]] for h in result["history"]],
                element_drift=d["relative_element_column_drift"],
                chemistry_retries=sum(step["retry_count"] for step in d["chemistry_steps"]))


def run(args):
    directory, name = args
    p = plan()
    model.require(p == json.loads((directory / "plan.json").read_bytes()), "Plan changed")
    path = directory / f"{name}.json"
    if path.exists():
        return name
    start = time.monotonic()
    def log(event):
        print(name, round(time.monotonic()-start, 2), event["phase"], event["fraction"], flush=True)
    data = extract(model.run_experiment(p["tasks"][name], progress=log))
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
        for name in pool.map(run, [(args.directory, t) for t in reversed(p["tasks"])]):
            print("finished", name, flush=True)
