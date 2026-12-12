"""Follow-up to the observed angular and source-grid sensitivity at fixed dt."""
import argparse
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from . import midpoint, sensitivity
from .campaign import model


def plan():
    first = midpoint.plan()
    base = first["tasks"]["mid_n4"]
    variants = {"streams16": {"n_streams": 16},
                "spectrum005": {"source_relative_tolerance": .005},
                "spectrum0025": {"source_relative_tolerance": .0025},
                "cross": {"n_streams": 4, "source_relative_tolerance": .01}}
    return dict(upstream_sha256=first["upstream_sha256"], policy=first["policy"],
                predictor_sha256=first["runner_sha256"], runner_sha256=model.sha(Path(__file__).read_bytes()),
                controller_sha256=model.sha(Path(sensitivity.__file__).read_bytes()),
                tasks={k: dict(base, **v) for k, v in variants.items()},
                observational_validation=False)


def execute(args):
    run = model.backend.batched._bind(sensitivity.run, plan=plan)
    return run(args)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    directory = parser.parse_args().directory
    p = plan()
    if not (directory / "plan.json").exists():
        model.write_new(directory / "plan.json", p)
    with ProcessPoolExecutor(4) as pool:
        for name in pool.map(execute, [(directory, name) for name in p["tasks"]]):
            print(name, flush=True)
