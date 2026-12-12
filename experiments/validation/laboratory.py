"""Interpolate measured NIST dry-air isotherms, without extrapolating in pressure."""

from io import BytesIO
from zipfile import ZipFile

import numpy as np
from scipy.interpolate import PchipInterpolator
from scipy.optimize import brentq

from experiments.concavity.refraction import index
from experiments.continuum.medium import R
from experiments.discrimination.solar import as_csv
from experiments.persistent import save, sha

from . import ROOT

FILE = ROOT / "nist-2colorAir.zip"
URL = "https://data.nist.gov/od/ds/mds2-4155/data-2colorAir.zip"
P0 = 101.325


def isotherm(rows):
    # Five successive measurements are recorded at each pressure.
    repeats = rows.reshape(20, 5, 4)
    if np.ptp(repeats[:, :, 2], axis=1).max() > 5.0:
        raise ValueError("Check pressure grouping")
    groups = repeats.mean(1)
    groups = groups[groups[:, 2].argsort()]
    ir, red, p, _t = groups.T
    if not (np.diff(groups[:, :3], axis=0) > 0).all():
        raise ValueError("Non-monotone measurement")
    return p / 1000.0, 1.0 + red * 1.0e-8, 1.0 + ir * 1.0e-8


def curves(p, red, ir):
    if not p[0] <= P0 <= p[-1]:
        raise ValueError("Reference pressure outside measured range")
    return [PchipInterpolator(p, x, extrapolate=False) for x in (red, ir)]


def solve(p, red, ir, heights):
    a, b = curves(p, red, ir)
    out = []
    for h in heights:
        factor = (1 - h / R) ** -2
        if factor * a(P0) > a(p[-1]) or factor * b(P0) > b(p[-1]):
            raise ValueError("Target outside measured pressure range")
        q = brentq(lambda x, factor=factor: a(x) - factor * a(P0), P0, p[-1])
        q_ir = brentq(lambda x, factor=factor: b(x) - factor * b(P0), P0, p[-1])
        j = np.searchsorted(p, q)
        linear = np.interp(factor * a(P0), red, p)
        out.append(
            {
                "height_m": float(h),
                "required_ppm": 1.0e6 * (factor - 1),
                "red_kPa": q,
                "lower_measured_kPa": p[j - 1],
                "upper_measured_kPa": p[j],
                "linear_kPa": linear,
                "ir_kPa": q_ir,
                "ir_mismatch_ppm": 1.0e6 * (b(q) / b(P0) - factor),
            }
        )
    return out


def report():
    with ZipFile(FILE) as f:
        raw = f.read("data-dryAir-2color.csv")
    if not all(
        token in raw[:340] for token in (b"194.368893", b"473.611873", b"/10^-8", b"/Pa", b"/degC")
    ):
        raise ValueError("Unexpected units")
    a = np.loadtxt(BytesIO(raw), delimiter=",", skiprows=8)
    if a.shape != (900, 4) or not np.isfinite(a).all():
        raise ValueError("Incomplete laboratory data")
    target = a[abs(a[:, 3] - 20) < 0.1]
    p, red, ir = isotherm(target)
    values = solve(p, red, ir, [1, 10, 100, 500, 1000, 2000, 3000])
    residuals = []
    for j in range(1, len(red) - 1):
        keep = np.arange(len(red)) != j
        f = PchipInterpolator(p[keep], red[keep], extrapolate=False)
        residuals.append(abs(f(p[j]) - red[j]) * 1e6)
    diffs = [
        abs(index(p / 1000, t, 0.0) - 1.0 - r * 1e-8) * 1e6
        for _, r, p, t in a
        if index(p / 1000, t, 0.0) is not None
    ]
    summary = {
        "source": URL,
        "archive": sha(FILE.read_bytes()),
        "measurement": sha(raw),
        "rows": len(a),
        "dry_reference_kPa": P0,
        "temperature_range_C": [target[:, 3].min(), target[:, 3].max()],
        "minimum_kPa": p[0],
        "maximum_kPa": p[-1],
        "isotherm_points": len(p),
        "leave_pressure_out_max_ppm": max(residuals),
        "b1_count": len(diffs),
        "b1_max_ppm": max(diffs),
        "b1_mean_ppm": np.mean(diffs),
        "targets": values,
    }
    return summary, as_csv(values)


if __name__ == "__main__":
    summary, text = report()
    save(ROOT / "laboratory.json", summary)
    with (ROOT / "laboratory.csv").open("x") as f:
        f.write(text)
