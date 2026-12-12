"""Recompute paired, altitude-resolved and factorial contrasts from saved fields."""
import csv
import io
from pathlib import Path
import numpy as np
from experiments.persistent import read, sha, save
from experiments.seasonal.direct import resume, DAY
from . import ROOT, factors
from .switch import KINDS, CASES, PREVIOUS, LABELS, source, branch_day

CSV = Path("mkdocs/assets/discrimination-2026-12-12.csv")
BANDS = ((0, 15000), (15000, 40000), (40000, 100000))


def history(folder):
    cfg = read("config.json", folder)
    if cfg["kind"] != folder.name or cfg["model"] != "cloud" or cfg["dt"] != 900:
        raise ValueError(folder)
    p, count, h = resume(folder, cfg)
    if count != len(h)*96 or p.time != len(h)*DAY:
        raise ValueError("Inconsistent trajectory clock")
    return np.asarray(h)


def split(a, b, c, d):
    """Average of both orders of intervention. Interaction is reported separately."""
    inherited = .5*((a-c)+(b-d))
    light = .5*((a-b)+(c-d))
    np.testing.assert_allclose(inherited+light, a-d, atol=1.e-11)
    return dict(total=a-d, state=inherited, light=light, interaction=(a-b)-(c-d),
                light_given_inverse=a-b, light_given_outside=c-d)


def load(case, state, kind):
    folder = ROOT/"switch"/case/state/kind
    meta = read("run.json", folder)
    path = folder/"fields.npz"
    dt, days = CASES[case]
    if (meta["state"] != state or meta["illumination"] != kind or meta["case"] != case
            or meta["labels"] != LABELS or (meta["dt"], meta["days"]) != (dt, days)
            or meta["start"] != read("latest.json", source(state, case))["sha256"]
            or meta["sha256"] != sha(path.read_bytes())):
        raise ValueError(folder)
    with np.load(path) as a:
        o, h, w, z = [a[k] for k in ("ozone", "history", "weights", "edges")]
    steps = int(days*DAY/dt)
    if (o.shape != (steps+1, 32, 20) or h.shape != (steps, len(LABELS))
            or not np.isfinite(h).all() or not np.isfinite(o).all() or o.min() < 0
            or (abs(h[:, 17:20]).max(0) >= [1.e-8, 1.e-6, 1.e-8]).any()):
        raise ArithmeticError(folder)
    profiles = w @ o
    np.testing.assert_allclose(w.sum(), 1.)
    np.testing.assert_allclose(profiles[1:].sum(1), h[:, 0], rtol=2.e-12)
    return profiles, h, z


def switches(trajectories):
    out = {}
    for case, (dt, days) in CASES.items():
        step = int(DAY/dt)
        first = branch_day(case)
        y = []
        for state in KINDS:
            for kind in KINDS:
                profile, h, z = load(case, state, kind)
                np.testing.assert_allclose(profile[0].sum(), trajectories[state][first-1,0,0], rtol=1.e-13)
                if state == kind and case in ("base", "late"):
                    full = trajectories[state][first:first+days]
                    np.testing.assert_array_equal(h[step-1::step], full[:, 0, :len(LABELS)])
                if kind == "outside":
                    np.testing.assert_array_equal(y[-1][0], profile[0])
                y.append(profile)
        y = np.array(y)
        values = y.sum(-1)
        contrasts = split(*values)
        bands = []
        for lo, hi in BANDS:
            subset = (z[:-1] >= lo) & (z[1:] <= hi)
            bands.append(split(*y[:, step, subset].sum(-1)))
        np.testing.assert_allclose(sum(r["total"] for r in bands), contrasts["total"][step], atol=1.e-11)
        out[case] = dict(start=values[:, 0].tolist(), day_end=values[:, step::step].T.tolist(),
                         daily={key: x[step::step].tolist() for key, x in contrasts.items()},
                         bands_day_one=bands, hourly_light=contrasts["light"][::int(3600/dt)].tolist())
    return out


def factorial(day):
    folder, case = ("factors", "base") if day == 129 else ("factors257", "late")
    design = read("design.json", ROOT/folder)
    if design != dict(bits=list(factors.FACTORS), dt_seconds=900, day=day, interventions=factors.COUNT):
        raise ValueError("Changed interventions")
    values = []
    matches = {0:("outside", "outside"), 15:("inverse", "outside"),
               16:("outside", "inverse"), 31:("inverse", "inverse")}
    for mask in range(factors.COUNT):
        with np.load(ROOT/folder/f"{mask}.npz") as f:
            field = f["ozone"]
            if (field.shape != (97,32,20) or not np.isfinite(field).all() or field.min() < 0
                    or not np.isfinite(f["errors"]).all()
                    or (abs(f["errors"]).max(0) >= [1.e-8, 1.e-6, 1.e-8]).any()):
                raise ArithmeticError(mask)
            profile = f["weights"] @ field
        if mask in matches:
            np.testing.assert_array_equal(profile, load(case, *matches[mask])[0][:97])
        values.append(profile)
    y = np.asarray(values)
    attribution = factors.allocation(y)
    np.testing.assert_allclose(attribution[1:, 0], 0., atol=1.e-12)
    effects = {}
    for j, key in enumerate(factors.FACTORS):
        marginal = np.array([(y[k | 1<<j, -1]-y[k, -1]).sum()
                             for k in range(len(y)) if not k & (1<<j)])
        effects[key] = dict(hourly=attribution[j].sum(-1)[::4].tolist(),
                            final_layers=attribution[j, -1].tolist(),
                            minimum=marginal.min(), maximum=marginal.max())
    return effects


def describe(delta):
    return dict(days=len(delta), mean=delta.mean(), last=delta[-1], minimum=delta.min(), maximum=delta.max(),
                positive=int((delta > 0).sum()), negative=int((delta < 0).sum()),
                changes=(np.flatnonzero(delta[1:]*delta[:-1] < 0)+2).tolist())


def report():
    histories = {}
    for kind in KINDS:
        stored = [history(d/kind) for d in (PREVIOUS/"cloud", ROOT/"day256", ROOT/"day365", ROOT/"day456")]
        for n, h in zip((128,256,365,456), stored, strict=True):
            if len(h) != n:
                raise ValueError("Invalid snapshot length")
            np.testing.assert_array_equal(h, stored[-1][:n])
        histories[kind] = stored[-1]
    a, b = [histories[k] for k in KINDS]
    last, mean = (a-b)[:, :2, 0].T
    previous = last[:91]
    following = last[365:]
    repeat = dict(sign_differences=int((previous*following < 0).sum()),
                  first_mean=previous.mean(), second_mean=following.mean(),
                  mean_abs_difference=abs(following-previous).mean())
    stream = io.StringIO()
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(["day", "inverse_DU", "outside_DU", "end_delta_DU", "mean_delta_DU",
                     "inverse_mean_TOA_W_m2", "outside_mean_TOA_W_m2", "inverse_vapor_kg_m2", "outside_vapor_kg_m2"])
    for i, (x, y) in enumerate(zip(a, b)):
        writer.writerow([i+1, x[0, 0], y[0, 0], last[i], mean[i], x[1, 9], y[1, 9], x[0, 1], y[0, 1]])
    return dict(end=describe(last[:365]), daily_mean=describe(mean[:365]),
                sign_disagreements=int((last[:365]*mean[:365]<0).sum()),
                extended=dict(repeat=repeat, end=describe(last), daily_mean=describe(mean),
                              sign_disagreements=int((last*mean<0).sum())),
                periods=[describe(last[i:j]) for i,j in ((0,90),(90,181),(181,273),(273,365))],
                switches=switches(histories), factorial={str(d):factorial(d) for d in (129,257)}), stream.getvalue()


if __name__ == "__main__":
    summary, text = report()
    save(ROOT/"ozone.json", summary)
    with CSV.open("x") as f:
        f.write(text)
