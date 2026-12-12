"""Integrate online photochemistry and record the actual state passed to every step."""
import argparse
import hashlib
from pathlib import Path
import numpy as np
from experiments.persistent import save, sha
from experiments.persistent.run import Planet, LABELS, KINDS, NAMES
from .optics import flux

FIELDS = list(LABELS)
FIELDS[3] = "composition_feedback_K"


def digest(state):
    return hashlib.sha256(memoryview(state).cast("B")).digest()


class Recorder:
    """Adapt the chemistry stage while retaining the verified Planet time integrator."""
    def __init__(self, planet, mode):
        if mode not in ("mixture", "ozone"):
            raise ValueError("Invalid radiative coupling")
        self.base, self.planet, self.mode = planet.chem, planet, mode
        self.start = planet.step
        self.hashes, self.columns, self.signals = [], [], []

    def __getattr__(self, name):
        return getattr(self.base, name)

    def sample(self):
        if self.planet.step != self.start+len(self.hashes):
            raise ArithmeticError("Discontinuous chemical clock")
        self.hashes.append(digest(self.state))
        self.columns.append(self.planet.inventory())

    def update(self, ground, albedo, mu, scale, detailed):
        if not detailed:
            raise ValueError("Online thermal transfer required")
        self.sample()
        outgoing = flux(self.base, ground, albedo, mu, scale)
        delta = outgoing[::2]-outgoing[1::2]
        stats = self.base.update(ground, albedo, mu, scale, detailed=True)
        ozone = stats[1::2, :, :2]
        self.signals.append(np.einsum("i,lcij->lcj", self.planet.weights, np.stack((delta, ozone))))
        if self.mode == "mixture":
            ozone[:] = delta
        return stats


def archive(folder, name, **arrays):
    path = folder/(name+".npz")
    with path.open("xb") as f:
        np.savez_compressed(f, **arrays)
    return sha(path.read_bytes())


def simulate(folder, years=300, steps=48, workers=8, mode="mixture", restart=None,
             n=4, layers=20, stride=12):
    planet = Planet(n, steps, layers, stride, workers, rain=True, detailed=True)
    if restart is None:
        planet.spinup()
    else:
        with np.load(restart, allow_pickle=False) as data:
            if "mode" not in data or data["mode"].item() != mode:
                raise ValueError("Incompatible feedback mode")
            planet.restore(data)
    first = planet.step//steps
    if years <= first:
        raise ValueError("Empty trajectory")
    folder.mkdir(parents=True, exist_ok=False)
    rec = Recorder(planet, mode)
    planet.chem = rec
    records, files = [], {}
    for year in range(first+1, years+1):
        before = digest(rec.state)
        records.append(planet.year())
        if before != rec.hashes[(year-first-1)*steps]:
            raise ArithmeticError("Unexpected change at year boundary")
        if year in (1, 10, 50, 100, 101, 200, 300, years):
            print(year, records[-1][0][0].round(6), planet.drift, flush=True)
        if year in (100, 200, years):
            files[str(year)] = archive(folder, str(year), mode=mode, **planet.snapshot())
    rec.sample()
    keys = ("history", "profile", "inventory", "drift", "work", "net", "store")
    files["annual"] = archive(folder, "annual", **dict(zip(keys, map(np.array, zip(*records)))),
                              z=rec.z, initial=planet.initial)
    files["steps"] = archive(folder, "steps", hashes=np.frombuffer(b"".join(rec.hashes), np.uint8).reshape(-1, 32),
                             columns=np.asarray(rec.columns), signals=np.asarray(rec.signals),
                             clock=np.arange(rec.start, planet.step+1))
    save(folder/"run.json", dict(**planet.config, mode=mode, start=first, end=years, worst_W_m2=planet.worst,
                                drift=planet.drift, species=NAMES, kinds=KINDS, labels=FIELDS, files=files,
                                signals=["mixture", "ozone"], channels=["shortwave", "longwave"],
                                restart=sha(restart.read_bytes()) if restart else None))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--restart", type=Path)
    parser.add_argument("--mode", choices=["mixture", "ozone"], default="mixture")
    for option, value in dict(years=300, steps=48, workers=8, n=4, layers=20, stride=12).items():
        parser.add_argument("--"+option, type=int, default=value)
    simulate(**vars(parser.parse_args()))
