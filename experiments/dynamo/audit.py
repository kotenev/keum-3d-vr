"""Recompute the evidence across the fast and slow solvers."""
from pathlib import Path
import argparse
import numpy as np
from experiments.horizons.sphere import Shell
from . import ROOT, verification, multiscale, convergence, measure, save, read, atmosphere


def feedback(folder):
    result = {}
    g = Shell(4)
    for n, s in ((12, 48), (24, 48), (12, 96)):
        key = f"climate_{n}_{s}"
        record = read(key+".json", folder)
        with np.load(folder/(key+".npz")) as data:
            h, peak = data["history"], data["peak"]
            if not (h.shape == (2, 300, 5, 2) and peak.shape == (s, n, 2*n, 2)
                    and np.isfinite(h).all() and record["worst_W_m2"] < 1e-8):
                raise ValueError(key)
            np.testing.assert_array_equal(h[:, 99], record["at100"])
            np.testing.assert_array_equal(h[:, -1], record["at300"])
            if n == 12 and s == 48:
                anomaly = peak
        result[key] = dict(warming=h[1, 99, 0].tolist(), response=(h[1, 99, 0]-h[0, 99, 0]).tolist(),
                           max_outside=h[1, :, 4].max(0).tolist(), forcing=h[1, 99, 2].tolist(),
                           remaining=h[1, -1, 0].tolist())
    for kind in atmosphere.KINDS:
        a, b = [multiscale.window(kind, 3, d, folder/"windows") for d in (0, 4)]
        warm = multiscale.checkpoint(anomaly, 12, kind)
        name = f"{kind}_4_3_0_1_20.npz"
        with np.load(folder/"return"/name) as r:
            np.testing.assert_allclose(r["initial_ground"], atmosphere.surface(4, kind, 3)+warm, atol=1e-9)
        for tag, obs, d in (("held", multiscale.window(kind, 3, 2, folder/"windows"), 2.),
                            ("return", multiscale.window(kind, 3, 0, folder/"return"), warm)):
            residual = a+(b-a)*np.clip(d/4, 0., 1.)-obs
            result[kind+"_"+tag] = dict(mean_response=g.mean(obs-a).tolist(),
                mae=g.mean(abs(residual)).tolist(), absolute_signal=g.mean(abs(obs-a)).tolist(),
                min_K=float(np.min(d)), max_K=float(np.max(d)))
    return result


def report(folder=ROOT):
    fast = verification.report(folder)
    alt = {}
    for n in (4, 6):
        stem = f"inverse_{n}_3_0_1_20"
        row, maps = verification.check(folder/"limited"/(stem+".json"))
        orig = fast["windows"]["windows/"+stem]
        alt[stem] = {k: row[k]/orig[k]-1 for k in maps}
    table = measure.targets(folder/"bench")
    measured = measure.compare(table, table)
    return dict(atmosphere=fast, limited_change=alt, manufactured3D=convergence.report(),
                climate=feedback(folder), predicted_delay_ps=measured["centre_delay_ps"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=ROOT)
    folder = parser.parse_args().folder
    save(folder/"report.json", report(folder))
