"""Matched external and inverse controls on the same global grids and time steps."""
import argparse
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from experiments.continuum.joint import bind
from . import ROOT, planet, audit, save, read, sha

EXTRA = {"outside_fine": ("outside", 6, 20., True), "outside_half": ("outside", 4, 10., True),
         "inverse_8": ("inverse", 8, 20., True), "outside_8": ("outside", 8, 20., True)}
CASES = planet.CASES | EXTRA
PAIRS = [("inverse", "outside"), ("fine", "outside_fine"), ("inverse_8", "outside_8"),
         ("half", "outside_half")]


def design():
    return dict(pairs=list(map(list, PAIRS)), cases={k: list(v) for k, v in EXTRA.items()},
                metric="Inverse minus external, integrated ozone loss at 60 s / external loss",
                driver=sha(Path(__file__).read_bytes()), physics=sha(Path(planet.__file__).read_bytes()))


def check():
    if read("pairs.json") != design():
        raise ValueError("Stale comparison")
    module = SimpleNamespace(**dict(vars(planet), CASES=CASES))
    case = bind(audit.globe_case, planet=module)
    result = []
    for key, reference in PAIRS:
        a, b = case(key), case(reference)
        _, n, dt, _ = CASES[key]
        if CASES[key][1:] != CASES[reference][1:]:
            raise ArithmeticError("Unmatched grids")
        result.append(dict(n=n, dt=dt, inverse=a["loss_m2"], exterior=b["loss_m2"],
                           relative=a["loss_m2"]/b["loss_m2"]-1, olr_delta=a["olr"]-b["olr"],
                           worst_drift=max(a["worst_drift"], b["worst_drift"]),
                           worst_heat=max(a["worst_heat"], b["worst_heat"])))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=ROOT/"planet")
    parser.add_argument("--jobs", type=int, default=7)
    parser.add_argument("--cases", nargs="+", choices=EXTRA, default=list(EXTRA))
    args = parser.parse_args()
    if not (ROOT/"pairs.json").exists():
        save(ROOT/"pairs.json", design())
    if read("pairs.json") != design():
        raise ValueError("Plan mismatch")
    with ProcessPoolExecutor(args.jobs) as pool:
        for key in args.cases:
            bind(planet.run, CASES=CASES)(args.folder, key, pool)
