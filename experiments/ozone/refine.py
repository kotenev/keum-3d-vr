"""Follow-up after inspecting the coarse time levels. Keep all earlier results."""
from concurrent.futures import ProcessPoolExecutor
import argparse
import json
from pathlib import Path

from .campaign import BASE, model, extract


def plan():
    upstream = model.read_plan(BASE)
    return dict(upstream_sha256=upstream["plan_sha256"], policy=upstream["policy"],
                runner_sha256=model.sha(Path(__file__).read_bytes()),
                extractor_sha256=model.sha(Path(__file__).with_name("campaign.py").read_bytes()),
                tasks={f"z{z}_n{n}": dict(upstream["tasks"][f"r{z}_height"], coupling_step_s=20/n)
                       for z, n in [(1, 32), (3, 6)]},
                time_refinements=[4, 8, 16, 32], joint_steps=[2, 4, 6, 8],
                joint_levels=[1, 2, 3, 4], observational_validation=False)


def run(directory, name):
    p = plan()
    model.require(p == json.loads((directory / "plan.json").read_bytes()), "Plan changed")
    path = directory / f"{name}.json"
    if not path.exists():
        def log(event):
            print(name, event["phase"], event["fraction"], flush=True)
        data = extract(model.run_experiment(p["tasks"][name], progress=log))
        model.require(p == plan(), "Implementation changed during run")
        model.write_new(path, dict(plan=model.canonical(p), fields=data, sha256=model.canonical(data)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    directory = parser.parse_args().directory
    p = plan()
    if not (directory / "plan.json").exists():
        model.write_new(directory / "plan.json", p)
    with ProcessPoolExecutor(2) as pool:
        list(pool.map(run, [directory]*len(p["tasks"]), p["tasks"]))
