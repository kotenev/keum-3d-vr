"""Recompute field budgets, projected spatial differences and transport verification."""
from pathlib import Path
from types import SimpleNamespace
import argparse
import numpy as np
from experiments.continuum.joint import bind
from experiments.coupled import planet, upper, tiles, audit, pairs, ROOT as PREVIOUS
from . import ROOT, sha, save, read, sphere, rings
from .sphere import Shell, R, DAY, advance, fluxes, LEVELS, KINDS

METRICS = ("loss_m2", "olr", "rainout", "electrons_m2", "net_sw_top", "j_ground", "glow_photons")
INITIAL = float(tiles.DZ @ tiles.REF["O3"])


def overlap(a, b):
    left = np.maximum(a[:-1, None], b[None, :-1])
    right = np.minimum(a[1:, None], b[None, 1:])
    return np.maximum(0., right-left)/np.diff(a)[:, None]


def restrict(field, n):
    m = field.shape[-2]
    def lat(k):
        return np.sin(np.linspace(-np.pi/2, np.pi/2, k+1))

    def lon(k):
        return np.linspace(-np.pi, np.pi, 2*k+1)
    return overlap(lat(n), lat(m)) @ field @ overlap(lon(n), lon(m)).T


def difference(grid, a, b):
    return float(grid.mean(abs(a-b))/grid.mean(abs(a)))


def circulation(n):
    """One exact solid rotation, return error measured against initial cell averages."""
    grid = Shell(n)
    v = 100.
    flows = fluxes(grid, 0., v, 0.)
    dt = 2*np.pi*R/v/(8*n)
    initial = 1.+.8*np.cos(grid.lat)*np.cos(grid.lon)
    field = initial.copy()
    for _ in range(8*n):
        field, diag = advance(grid, field, flows, dt, 0.)
    return difference(grid, initial, field)


def day(n, dt):
    """Pure transport from a 60 s plasma field, chemistry deliberately off."""
    grid = Shell(n)
    with np.load(ROOT/f"planet/inverse_{n}_20.npz") as data:
        initial = np.stack([data["upper_"+k][-1] for k in upper.ion.IONS])
    x = initial.copy()
    scale = (upper.REF["z_m"]/500000.)[:, None, None]
    for i in range(round(DAY/dt)):
        flows = fluxes(grid, (i+.5)*dt, 100*scale, 50*scale)
        x, diag = advance(grid, x, flows, dt, 1.e4)
    if round(DAY/dt)*dt != DAY:
        raise ValueError("Day not resolved")
    drift = np.max(abs(grid.mean(x)-grid.mean(initial))/np.maximum(grid.mean(initial), 1.e-100))
    if drift > 1.e-11:
        raise ArithmeticError("Daily budget")
    return x.sum(0), float(drift)


def columns(key):
    with np.load(ROOT/f"planet/{key}.npz") as data:
        fields = {k: data[k][-1] for k in ("olr", "rainout", "electrons_m2")}
        fields["loss_m2"] = np.einsum("z,zij->ij", tiles.DZ, tiles.REF["O3"][:, None, None]-data["n_O3"][-1])
        return fields


def check(kind, n, dt):
    key = f"{kind}_{n}_{dt}"
    r = read(f"planet/{key}.json")
    if (r["transport"] != sha(Path(sphere.__file__).read_bytes()) or
            len(r["horizontal"]) != 2*len(r["history"])):
        raise ValueError("Different transport driver")
    module = SimpleNamespace(**dict(vars(planet), CASES={key: (kind, n, dt, True)}))
    result = bind(audit.globe_case, planet=module, ROOT=ROOT, read=read)(key)
    fields = columns(key)
    grid = Shell(n)
    for k, x in fields.items():
        np.testing.assert_allclose(grid.mean(x), result[k], rtol=2.e-11)
    row = {k: result[k] for k in (*METRICS, "worst_heat", "worst_drift")}
    row.update(n=n, dt=dt, ion_drift=max(x["drift"] for x in r["horizontal"]),
               ion_cfl=max(x["cfl"] for x in r["horizontal"]))
    for base, args in pairs.CASES.items():
        if args == module.CASES[key]:
            with np.load(PREVIOUS/f"planet/{base}.npz") as old:
                tec = old["electrons_m2"][-1]
                row["transport_effect_L1"] = difference(grid, tec, fields["electrons_m2"])
                row["transport_effect_mean"] = float(grid.mean(fields["electrons_m2"])/grid.mean(tec)-1)
    return row, fields


def report():
    rows, spatial, diagnostics = {}, {}, {}
    for kind in KINDS:
        group = []
        previous = None
        for n in LEVELS:
            row, fields = check(kind, n, 20)
            group.append(row)
            if previous:
                m = group[-2]["n"]
                grid = Shell(m)
                spatial[f"{kind}_{m}_{n}"] = {k: difference(grid, a, restrict(fields[k], m))
                                              for k, a in previous.items()}
            previous = fields
        rows[kind] = group
        rows[kind+"_half"] = check(kind, LEVELS[0], 10)[0]
        diagnostics[kind] = {k: audit.diagnostic(LEVELS, [r[k] for r in group]) for k in METRICS}
    effect = [a["loss_m2"]/b["loss_m2"]-1 for a, b in zip(rows["inverse"], rows["outside"])]
    diagnostics["relative_loss"] = audit.diagnostic(LEVELS, effect)
    tests = [8, 16, 32, 64]
    rotation = audit.diagnostic(tests, [circulation(n) for n in tests])
    n = LEVELS[-1]
    grid = Shell(n)
    with np.load(ROOT/f"planet/inverse_{n}_20.npz") as data:
        initial = data["electrons_m2"][-1]
    daily = []
    for dt in (600, 300, 150):
        x, drift = day(n, dt)
        column = np.einsum("z,zij->ij", upper.DZ, x)
        row = dict(dt=dt, drift=drift, relative_L1=difference(grid, initial, column))
        if daily:
            row["previous_L1"] = difference(grid, column, last)
        daily.append(row)
        last = column
    controls = {}
    for kind in KINDS:
        data = read(kind+"_rings.json")
        if (data["code"] != sha(Path(rings.__file__).read_bytes()) or
                data["scores"] != rings.integrate(kind, np.array(data["values"]))):
            raise ValueError("Inconsistent control")
        controls[kind] = data["scores"]["loss_m2"]["values"][-1]
    return dict(rows=rows, spatial=spatial, diagnostics=diagnostics, rotation=rotation,
                daily=daily, rings=controls, ring_effect=controls["inverse"]/controls["outside"]-1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=ROOT)
    save(parser.parse_args().folder/"report.json", report())
