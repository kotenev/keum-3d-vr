"""Recompute area means and contrasts from grid fields and direct restart checkpoints."""
import csv
import io
from pathlib import Path
import numpy as np
from experiments.continuum import infrared
from experiments.diurnal.run import LABELS, DU, ions, DAY
from experiments.persistent import save, read, sha
from experiments.persistent.model import atmosphere
from . import ROOT, cloud, mesh, direct

CSV = Path("mkdocs/assets/seasonal-2026-12-12.csv")


def grid(name, kind):
    folder = ROOT/"mesh"/name/kind
    cfg = read("run.json", folder)
    opt = dict(n=4, dt=900, case="humid", width=.2, number_scale=1.)
    opt.update(mesh.CASES[name])
    file = folder/"fields.npz"
    if (cfg["kind"] != kind or any(cfg[k] != v for k, v in opt.items())
            or cfg["labels"] != LABELS+mesh.EXTRA or cfg["file"] != sha(file.read_bytes())):
        raise ValueError(folder)
    with np.load(file) as s:
        w, h, m = s["weights"], s["history"], s["maps"]
        n = cfg["n"]
        if (m.shape != (DAY//cfg["dt"], 10, 2*n*n) or h.shape != (len(m), len(cfg["labels"]))
                or not all(np.isfinite(s[k]).all() for k in s.files)
                or min(s[k].min() for k in ("gas", "water", "store", "plasma")) < 0):
            raise ValueError(folder)
        np.testing.assert_allclose(w.sum(), 1.)
        np.testing.assert_allclose(m[:, 2] @ w, .25, rtol=2.e-12)
        np.testing.assert_allclose(m[:, [0,1,3,4,5,6,7,8,9]] @ w, h[:, [0,12,16,1,2,3,4,9,-2]],
                                   rtol=2.e-12, atol=1.e-11)
        dz = np.diff(atmosphere(20)[0])
        np.testing.assert_allclose(s["gas"][:, :, 5] @ dz/DU, m[-1, 0])
        np.testing.assert_allclose(s["gas"][:, :, 12] @ dz*cloud.WATER, m[-1, 4])
        np.testing.assert_allclose(s["water"].sum(-1), m[-1, 5:8])
        np.testing.assert_allclose(s["plasma"][..., 11] @ ions.u.DZ, m[-1, 1])
        np.testing.assert_allclose(s["store"] @ w, h[-1, 5])
        np.testing.assert_allclose(h[-1, 1:6].sum(), cfg["initial_water"]+cfg["chemical_water"],
                                   atol=1.e-8, rtol=0.)
        if (np.max(abs(h[:, 17:20]), axis=0) > [1.e-8, 1.e-6, 1.e-8]).any() or h[:, 11].max() >= .9:
            raise ArithmeticError(folder)
    # Exact area restriction of nested cells to the common 4 x 8 grid.
    def pool(a):
        return a.reshape(-1, 4, n//4, 8, n//4).sum((2, 4)).reshape(-1, 32)
    return h, pool(m[-1]*w)/pool(w), pool(w).ravel()


def grid_summary():
    summary, fields = {}, {}
    for name in mesh.CASES:
        (a, x, w), (b, y, v) = [grid(name, k) for k in mesh.KINDS]
        np.testing.assert_allclose(w, v)
        fields[name] = np.stack((x[0]-y[0], x[5]+x[6], x[9]))
        summary[name] = dict(end_DU=[a[-1, 0], b[-1, 0]], delta_DU=a[-1, 0]-b[-1, 0],
                             mean_delta_DU=(a[:, 0]-b[:, 0]).mean(), inverse_precip=a[-1, 7],
                             inverse_cover=a[-1, -2], inverse_radius=a[-1, -3],
                             inverse_condensate=a[-1, 2:4].sum(), inverse_toa=a[:, 9].mean(),
                             ion_splits=int(a[:, -1].sum()+b[:, -1].sum()),
                             max_water_error=max(abs(a[:, 17]).max(), abs(b[:, 17]).max()))
    for case in ("humid", "full"):
        for n in (8, 12, 16):
            name = case+str(n)
            prev = case+str(n-4)
            summary[name]["L1_change"] = (abs(fields[name]-fields[prev]) @ w).tolist()
    return summary


def optical_error():
    radius = np.linspace(2.5, 21.5, 23)
    a = np.ones_like(radius)*.025
    full = cloud.absorption(a, 2*a, radius, np.ones_like(a))
    ref = np.stack([infrared.particles(25., 50., radius=x)[0] for x in radius])
    return dict(max_relative=float(abs(full/ref-1).max()), max_abs=float(abs(full-ref).max()))


def allsky():
    """Evaluate every supplied all-sky reference profile at the reference boundary."""
    groups = {"cloudy": [], "clear": []}
    for i in range(infrared.load("compare")["lwp"].shape[1]):
        d, tau, frac, _, _ = infrared.reference(i)
        if not np.all(d["rei"][d["iwp"]>0] == 95.):
            raise ValueError("Reference ice size changed")
        radius = np.where(d["lwp"] > 0, d["rel"], 12.)
        cloud_tau = cloud.absorption(d["lwp"]*.001, d["iwp"]*.001, radius, np.ones_like(radius))
        up, down, _ = infrared.solve(tau+cloud_tau, frac, d["t_lay"], 300., emissivity=.98, order=3)
        residual = np.r_[up.sum(1)-d["lw_flux_up"], down.sum(1)-d["lw_flux_dn"]]
        groups["cloudy" if cloud_tau.max() else "clear"].append(residual)
    return {k: dict(columns=len(v), mae_W_m2=np.mean(np.abs(v)), max_W_m2=np.max(np.abs(v)))
            for k, v in groups.items()}


def trajectory(variant, writer):
    rows = []
    for kind in mesh.KINDS:
        folder = ROOT/variant/kind
        cfg = read("config.json", folder)
        model = "diurnal.static.v1" if variant == "legacy" else variant
        if cfg != direct.configuration(kind, 900, cfg["workers"], model):
            raise ValueError(folder)
        p, count, h = direct.resume(folder, cfg)
        h = np.asarray(h)
        if variant == "exchange":
            parent = ROOT/"staggered"/kind
            if read("branch.json", folder) != read("latest.json", parent):
                raise ValueError("Unknown exchange parent")
            _, _, prefix = direct.resume(parent, read("config.json", parent))
            np.testing.assert_array_equal(prefix, h[:len(prefix)])
        if count != len(h)*96 or h.shape[1:] != (4, len(direct.FIELDS)) or not np.isfinite(h).all():
            raise ValueError(folder)
        np.testing.assert_allclose(p.weights @ (p.gas[:, :, 5] @ p.dz/DU), h[-1, 0, 0])
        np.testing.assert_allclose(p.weights @ p.ground, h[-1, 0, 8])
        if (np.max(abs(h[:, :, 17:20]), axis=(0, 1)) > [1.e-8, 1.e-6, 1.e-8]).any():
            raise ArithmeticError(folder)
        rows.append(h)
        for day, block in enumerate(h, 1):
            for stat, arr in zip(("last", "mean", "min", "max"), block):
                writer.writerow([variant, kind, day, stat, *arr])
    days = min(map(len, rows))
    a, b = [h[:days, 0] for h in rows]
    delta = a[:, 0]-b[:, 0]
    return dict(days=days, available=list(map(len, rows)), end_DU=[a[-1, 0], b[-1, 0]],
                delta_DU=delta[-1], range_DU=[delta.min(), delta.max()],
                positive_days=int((delta>0).sum()), mean_DU=delta.mean(),
                low_K=min(h[:days, 2, -2].min() for h in rows),
                max_water_error=max(abs(h[:, :, 17]).max() for h in rows),
                max_heat_error=max(abs(h[:, :, 18]).max() for h in rows))


def face_summary():
    pairs = {}
    for n in (4, 8, 12, 16, 20, 24):
        group = []
        for kind in mesh.KINDS:
            data = read(f"{n}-{kind}.json", ROOT/"faces")
            h = np.asarray(data["rows"])
            if (data["kind"] != kind or data["n"] != n or len(h) != data["completed"]
                    or (len(h) == 96) != (data["failure"] is None)):
                raise ValueError((n, kind))
            if len(h) and (not np.isfinite(h).all() or h[:, 11].max() >= .9
                           or (np.max(abs(h[:, 17:20]), axis=0) > [1.e-8, 1.e-6, 1.e-8]).any()):
                raise ArithmeticError((n, kind))
            group.append(h)
        a, b = group
        result = dict(steps=list(map(len, group)))
        if len(a) == len(b) == 96:
            result.update(delta_DU=a[-1, 0]-b[-1, 0], precip=a[-1, 7],
                          condensate=a[-1, 2:4].sum(), min_K=min(x[:, -3].min() for x in group),
                          mean_toa=a[:, 9].mean())
        pairs[str(n)] = result
    return pairs


def report():
    stream = io.StringIO()
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(["model", "kind", "day", "stat", *direct.FIELDS])
    summary = dict(grid=grid_summary(), interpolation=optical_error(), allsky=allsky(), faces=face_summary(),
                   direct={m: trajectory(m, writer) for m in ("legacy", "staggered", "exchange", "cloud")})
    return summary, stream.getvalue()


if __name__ == "__main__":
    result, text = report()
    save(ROOT/"summary.json", result)
    with CSV.open("x") as f:
        f.write(text)
