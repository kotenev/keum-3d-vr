"""Measure ozone transport and neutral chemistry separately on two matching days."""

from pathlib import Path

import numpy as np

from experiments.discrimination.ozone import history
from experiments.diurnal.ions import SHARED
from experiments.diurnal.run import DU
from experiments.persistent import read, save, sha
from experiments.seasonal.direct import restore
from experiments.seasonal.model import CloudModel
from experiments.trajectory.run import archive

from . import ROOT
from .sondes import KINDS, PREVIOUS

DAYS = (256, 621)
FOLDER = ROOT / "budget"


class Probe(CloudModel):
    def ozone(self):
        return self.gas[:, :, 5] * self.dz / DU

    def transfer(self, mu, cloudy):
        # Moist processes alter H2O only. Ion exchange does not include ozone.
        if 5 in SHARED:
            raise ValueError("Check the plasma coupling")
        self.before_chemistry = self.ozone()
        return super().transfer(mu, cloudy)


def run(day, kind):
    d = (PREVIOUS if day == 256 else ROOT) / f"day{day}" / kind
    info = read("latest.json", d)
    path = d / info["state"]
    if info["days"] != day or sha(path.read_bytes()) != info["sha256"]:
        raise ValueError(d)
    p = Probe(kind, workers=2)
    with np.load(path) as a:
        restore(p, a)
    ref = history(Path("build/centuries") / kind)[day]
    stages, rows = [p.ozone()], []
    for _ in range(96):
        row, _ = p.step(900)
        rows.append(row + [p.t.min(), p.t.max()])
        stages.extend((p.before_chemistry, p.ozone()))
    h = np.array(rows)
    np.testing.assert_array_equal(
        np.stack((h[-1], np.average(h, axis=0, weights=np.full(96, 900.0)), h.min(0), h.max(0))), ref
    )
    digest = archive(FOLDER, f"{day}-{kind}", stages=stages, weights=p.weights, reference=ref, history=h)
    print(day, kind, digest, flush=True)


def report():
    result = {}
    for day in DAYS:
        for kind in KINDS:
            key = f"{day}-{kind}"
            with np.load(FOLDER / (key + ".npz")) as f:
                stages, w, h, ref = [f[k] for k in ("stages", "weights", "history", "reference")]
            if (
                stages.shape != (193, 32, 20)
                or not np.isfinite(stages).all()
                or stages.min() < 0
                or (abs(h[:, 17:20]).max(0) >= [1e-8, 1e-6, 1e-8]).any()
            ):
                raise ValueError(key)
            np.testing.assert_array_equal(
                np.stack((h[-1], np.average(h, axis=0, weights=np.full(96, 900.0)), h.min(0), h.max(0))),
                ref,
            )
            field = w @ stages
            np.testing.assert_allclose(field[2::2].sum(1), h[:, 0], rtol=1.0e-13)
            diff = np.diff(field, axis=0)
            np.testing.assert_allclose(diff[::2].sum(1), 0.0, atol=1.0e-10)
            transport, chem = diff[::2].sum(0), diff[1::2].sum(0)
            np.testing.assert_allclose(transport + chem, field[-1] - field[0], atol=1e-12)

            def bands(x):
                return [x[:2].sum(), x[2:10].sum(), x[10:].sum()]

            result[key] = {
                "transport": bands(transport),
                "chemistry": bands(chem),
                "change": bands(field[-1] - field[0]),
                "net": chem.sum(),
            }
    return result


if __name__ == "__main__":
    FOLDER.mkdir(exist_ok=False)
    for day in DAYS:
        for kind in KINDS:
            run(day, kind)
    save(ROOT / "budget.json", report())
