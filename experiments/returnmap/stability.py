"""Audit seasonal returns, energy-neutral paired perturbations and nonlinear amplification."""

import numpy as np

from experiments.bench import fifth, years
from experiments.closure.balance import check
from experiments.closure.continuation import load
from experiments.closure.surface import DU
from experiments.discrimination.solar import as_csv
from experiments.equilibrium import annual
from experiments.persistent import save

from . import ASSETS, ROOT, perturb

YEARLY = ASSETS / "returnmap-years.csv"
PULSES = ASSETS / "returnmap-thermal.csv"
DAYS = 9 * 365
COLUMNS = ["ground", "ozone", "vapor", "condensate"]


def history(kind):
    _, steps, rows = load(ROOT / "unmodified", kind)
    if len(rows) < DAYS or steps != len(rows) * 96:
        raise ValueError("Incomplete history")
    h = np.asarray(rows)
    _, _, old = load(fifth.ROOT / "unmodified", kind)
    np.testing.assert_array_equal(h[: len(old)], old)
    return h


def thermal(kind, amp):
    p = perturb.initial(kind, amp)
    out = perturb.folder(kind, amp)
    previous = p.weights @ p.ozone()
    values = [np.stack((p.ground, p.ozone().sum(1), p.vapor(), p.water[:2].sum((0, 2))))]
    start = 0
    for end in perturb.DAYS:
        old = p.bound.copy()
        annual.restart(p, out, str(end), fifth.START + end)
        with np.load(out / f"{end}.npz") as f:
            h, terms, sink, profiles, t, m = [
                f[k] for k in ("summary", "terms", "loss", "profile", "surface", "maps")
            ]
        n = end - start
        if (
            h.shape != (n, 4, 23)
            or t.shape != (n, 32)
            or m.shape != (n, 3, 32)
            or profiles.shape != (n, 20)
            or terms.shape != (n, 2, 20)
            or sink.shape != (n,)
            or not np.isfinite(m).all()
            or m.min() < 0
            or sink.min() < 0
            or (p.bound < old).any()
            or profiles.min() < 0
        ):
            raise ValueError("Invalid thermal archive")
        check(h.reshape(-1, 23))
        np.testing.assert_allclose(sink.sum(), p.weights @ (p.bound - old) / DU, rtol=1.0e-10)
        np.testing.assert_allclose(profiles[-1], p.weights @ p.ozone(), rtol=1.0e-13)
        np.testing.assert_allclose(profiles.sum(1), h[:, 0, 0], rtol=1.0e-13)
        np.testing.assert_allclose(terms[:, 0].sum(1), 0.0, atol=1.0e-10)
        delta = terms.sum(1)
        delta[:, 0] -= sink
        np.testing.assert_allclose(
            np.diff(np.vstack([previous, profiles]), axis=0), delta, rtol=0.0, atol=1.0e-10
        )
        np.testing.assert_allclose(
            m @ p.weights,
            np.stack([h[:, 0, 0], h[:, 0, 1], h[:, 0, 2] + h[:, 0, 3]], axis=1),
            rtol=1.0e-12,
            atol=1.0e-12,
        )
        np.testing.assert_allclose(t @ p.weights, h[:, 0, 8], rtol=1.0e-13)
        np.testing.assert_array_equal(t[-1], p.ground)
        np.testing.assert_allclose(
            m[-1], np.stack((p.ozone().sum(1), p.vapor(), p.water[:2].sum((0, 2))))
        )
        values.extend(np.concatenate([t[:, None, :], m], axis=1))
        previous = profiles[-1]
        start = end
    return np.array(values)


def report():
    windows, pulses = [], []
    summary = {}
    for k in fifth.KINDS:
        h = history(k)
        a = h[:DAYS, 1].reshape(9, 365, 23)
        b = a.mean(axis=1)
        for j, r in enumerate(b):
            gap = a[j] - a[j - 1] if j else None
            windows.append(
                {
                    "kind": k,
                    "year": j + 1,
                    "ozone_DU": r[0],
                    "ground_K": r[8],
                    "toa": r[9],
                    "sink": r[20],
                    "net": r[9] - r[20],
                    "vapor": r[1],
                    "cloud": r[2] + r[3],
                    "rain": r[4],
                    "end_DU": h[(j + 1) * 365 - 1, 0, 0],
                    "return_mae_DU": abs(gap[:, 0]).mean() if j else None,
                    "return_mae_K": abs(gap[:, 8]).mean() if j else None,
                    "return_mae_cloud": abs(gap[:, 2] + gap[:, 3]).mean() if j else None,
                }
            )
        info = summary[k] = {
            "archive_days": len(h),
            "days": DAYS,
            "heat_residual": abs(h[:DAYS, :, 18]).max(),
            "water_residual": abs(h[:DAYS, :, 17]).max(),
            "atom_residual": abs(h[:DAYS, :, 19]).max(),
            "min_K": h[:DAYS, :, 21].min(),
            "max_K": h[:DAYS, :, 22].max(),
            "consecutive_passes": 0,
        }
        # Necessary tests only. A single failure resets the consecutive streak.
        for j in range(1, len(a)):
            pass_window = (
                abs(b[j, 8] - b[j - 1, 8]) < years.LIMITS["change_K"]
                and abs(b[j, 9] - b[j, 20]) < years.LIMITS["net_W_m2"]
                and abs(a[j, :, 0] - a[j - 1, :, 0]).mean() / b[j - 1, 0]
                < years.LIMITS["relative_daily"]
            )
            info["consecutive_passes"] = info["consecutive_passes"] + 1 if pass_window else 0
        w = fifth.initial(k).weights
        directions = []
        for amp in perturb.LEVELS:
            plus, minus = [thermal(k, sign * amp) for sign in (1, -1)]
            d = (plus - minus) / (2 * amp)
            directions.append(d)
            gains = np.sqrt(d**2 @ w)
            np.testing.assert_allclose(gains[0], [1.0, 0.0, 0.0, 0.0], atol=2.0e-11)
            for i, g in enumerate(gains):
                pulses.append(dict(kind=k, amp_K=amp, day=i, **dict(zip(COLUMNS, g, strict=True))))
            info[str(amp)] = {
                "last": gains[-1].tolist(),
                "max_ground": gains[:, 0].max(),
                "peak_day": int(gains[:, 0].argmax()),
            }
        info["response_change_rms"] = np.sqrt((directions[0][-1] - directions[1][-1]) ** 2 @ w).tolist()
    return summary, as_csv(windows), as_csv(pulses)


if __name__ == "__main__":
    data, annual_csv, thermal_csv = report()
    save(ROOT / "stability.json", data)
    for path, text in ((YEARLY, annual_csv), (PULSES, thermal_csv)):
        with path.open("x") as f:
            f.write(text)
    print(data)
