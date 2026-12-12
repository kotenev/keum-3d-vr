"""Integrity checks and diagnostics computed from saved trajectories."""
from pathlib import Path
import argparse
import numpy as np
from experiments.horizons import seasons
from . import ROOT, read, save, sha
from .model import MECH, NAMES, atmosphere
from .run import LABELS, KINDS, DU

CASES = {
    "t12": dict(steps=12), "t24": {}, "t48": dict(steps=48), "t96": dict(steps=96),
    "s4": dict(stride=4), "s1": dict(stride=1), "z40": dict(layers=40), "h6": dict(n=6),
    "wet24": dict(rain=True), "wet48": dict(rain=True, steps=48),
    "ir24": dict(rain=True, detailed=True), "ir48": dict(rain=True, detailed=True, steps=48),
}


def replay(folder, repeat, name="wet24"):
    source = folder/name
    run = read("run.json", repeat)
    if run["restart_sha256"] != sha((source/"100.npz").read_bytes()) or (run["steps_done"] != 200*read("run.json", source)["steps"]):
        raise ValueError("Invalid restart")
    for name in ("300.npz", "annual.npz"):
        with np.load(source/name) as expected, np.load(repeat/name) as actual:
            if set(expected) != set(actual):
                raise ValueError("Snapshot keys")
            for key, x in expected.items():
                target = x[100:] if name == "annual.npz" and x.shape[0] == 300 else x
                if target.dtype != actual[key].dtype or target.shape != actual[key].shape or (
                        target.tobytes() != actual[key].tobytes()):
                    raise ValueError(f"Restart mismatch {name} {key}")
    save(folder/("replay.json" if name == "wet24" else "replay_ir48.json"), run)


def check(name, folder=ROOT):
    directory = folder/name
    data = read("run.json", directory)
    cfg = dict(n=4, steps=24, stride=12, layers=20, rain=False, detailed=False)
    cfg.update(CASES[name])
    if (any(data.get(k, False) != v for k, v in cfg.items()) or data["labels"] != LABELS
            or tuple(data["species"]) != NAMES or tuple(data["kinds"]) != KINDS
            or data["start"] != 0 or data["end"] != 300 or data["steps_done"] != 300*cfg["steps"]
            or data["worst_W_m2"] > 1.e-8 or data["drift"] > 1.e-8):
        raise ValueError(f"Run metadata or budget {name}")
    for f in ("annual.npz", "100.npz", "300.npz"):
        if sha((directory/f).read_bytes()) != data["files"][f]:
            raise ValueError(f"Archive {name}/{f}")
    with np.load(directory/"annual.npz") as a:
        arrays = dict(a)
    for k, v in arrays.items():
        if not np.isfinite(v).all() or (k not in ("history", "net") and v.min() < 0):
            raise ArithmeticError(k)
    n = cfg["n"]
    z, _, _, initial = atmosphere(cfg["layers"])
    area, _ = seasons.operator(n)
    weights = area/area.sum()
    dz = np.diff(z)
    h = arrays["history"]
    if h.shape != (300, 2, len(LABELS)) or arrays["inventory"].shape != (300, 4, 22):
        raise ValueError("Incomplete trajectory")
    np.testing.assert_array_equal(arrays["z"], z)
    np.testing.assert_allclose(h[:, :, 3], h[:, :, 1]-h[:, :, 2], atol=1.e-13)
    np.testing.assert_allclose(h[:, :, 6:8].reshape(300, 4), arrays["profile"] @ dz/DU)
    inventory = arrays["inventory"].copy()
    if cfg["rain"]:
        inventory[..., 12] += arrays["store"]
    start = dz @ initial
    drift = abs((inventory @ MECH.element_matrix[:4].T)/(MECH.element_matrix[:4] @ start)-1.)
    np.testing.assert_allclose(drift, arrays["drift"], atol=1.e-13)
    if drift.max() > 1.e-8 or arrays["work"][..., 1].min() < 2*n*n*len(dz)*cfg["steps"]:
        raise ArithmeticError("Atom balance or missing chemistry work")
    for year in (100, 300):
        with np.load(directory/f"{year}.npz") as snapshot:
            y = snapshot["state"]
            if (int(snapshot["step"]) != year*cfg["steps"] or y.min() < 0
                    or y.shape != (4, len(area), len(dz), 22) or not np.isfinite(y).all()):
                raise ValueError("Invalid checkpoint")
            total = np.einsum("i,z,cizs->cs", weights, dz, y)
            np.testing.assert_allclose(total, arrays["inventory"][year-1], rtol=2.e-13)
            if cfg["rain"]:
                np.testing.assert_allclose(snapshot["store"] @ weights, arrays["store"][year-1])
    return dict(**cfg, bands=data["bands"], steps_done=data["steps_done"], energy_W_m2=data["worst_W_m2"],
                drift=data["drift"], cell_steps=data["steps_done"]*4*len(area)*len(dz),
                bisections=int(arrays["work"][..., 0].sum()), initial_DU=start[5]/DU,
                N2O_final_ratio=(inventory[-1, :, 21]/start[21]).tolist(),
                years={str(i): h[i-1].tolist() for i in (1, 10, 50, 100, 101, 200, 300)})


def report(folder=ROOT):
    runs = {name: check(name, folder) for name in CASES}
    for name, file in (("wet24", "replay.json"), ("ir48", "replay_ir48.json")):
        continuation = read(file, folder)
        expected = read(name+"/run.json", folder)["files"]
        if (continuation["restart_sha256"] != expected["100.npz"]
                or continuation["files"]["300.npz"] != expected["300.npz"]):
            raise ValueError("Restart digest mismatch")
    checks = read("checks.json", folder)
    return dict(runs=runs, labels=LABELS, kinds=list(KINDS),
                cell_steps=sum(r["cell_steps"] for r in runs.values()),
                worst_energy=max(r["energy_W_m2"] for r in runs.values()),
                worst_drift=max(r["drift"] for r in runs.values()),
                old_feedback_K={str(i): checks["old_feedback_K"][i-1] for i in (100, 300)})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=ROOT)
    parser.add_argument("--replay", type=Path)
    parser.add_argument("--case", choices=("wet24", "ir48"), default="wet24")
    opt = parser.parse_args()
    if opt.replay:
        replay(opt.folder, opt.replay, opt.case)
    else:
        save(opt.folder/"report.json", report(opt.folder))
