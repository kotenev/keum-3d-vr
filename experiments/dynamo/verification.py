"""Smooth manufactured potential, Hall sensitivity, initial insolation and field differences."""
from pathlib import Path
import numpy as np
from experiments.horizons.sphere import Shell, R
from experiments.horizons.audit import restrict, difference
from experiments.coupled import tiles, upper, audit as prior
from . import ROOT, electric, atmosphere, read, sha

GRIDS = (4, 6, 8, 10, 12)


def manufactured(n):
    g = Shell(n)
    target = 1000*np.cos(g.lat)*np.cos(g.lon)
    p = 1+.2*target/1000
    h = .4*np.sin(g.lat)+0*g.lon
    mx = -1000*np.sin(g.lon)/R
    my = -1000*np.sin(g.lat)*np.cos(g.lon)/R
    maps, residual, power = electric.solve(g, electric.gradients(g), p, h, mx, my)
    err = maps["potential"]-target
    error = float(np.sqrt(g.mean((err-g.mean(err))**2)/g.mean(target**2)))
    return dict(n=n, relative_L2=error, current=residual, work=power)


def stability(folder):
    g = Shell(8)
    grad = electric.gradients(g)
    with np.load(folder/"windows/inverse_8_3_0_1_20.npz") as data:
        density = np.array([data["upper_"+k][-1] for k in upper.ion.IONS])
        neutral = sum(data["upper_"+k][-1] for k in ("O", "N2", "O2"))
        wind = [data["electric_wind_"+k][-1] for k in ("u", "v")]
    return {key: electric.step(g, grad, density, neutral, wind, 10., **kwargs)[2]
            for key, kwargs in (("primary", {}), ("low", dict(collision_scale=.5)),
                                ("high", dict(collision_scale=2.)), ("no_hall", dict(hall=False)))}


def check(path):
    row = read(path.name, path.parent)
    npz = path.with_suffix(".npz")
    if row["sha256"] != sha(npz.read_bytes()) or row["climate"] != sha(atmosphere.SOURCE.read_bytes()):
        raise ValueError(path)
    grid = Shell(row["n"])
    grad = electric.gradients(grid)
    with np.load(npz) as data:
        fields = {k: data[k] for k in data.files}
    if not all(np.isfinite(v).all() for v in fields.values()):
        raise ValueError("Nonfinite map")
    if len(row["history"])*row["dt"] != 60 or len(row["electric"]) != 2*len(row["history"]):
        raise ValueError("Incomplete trajectory")
    for j, state in enumerate(row["history"]):
        np.testing.assert_allclose(fields["upper_e"][j], sum(fields["upper_"+k][j] for k in upper.ion.IONS),
                                   rtol=1e-12)
        np.testing.assert_allclose(grid.mean(fields["electrons_m2"][j]),
                                   upper.DZ @ grid.mean(fields["upper_e"][j]), rtol=1e-12)
        np.testing.assert_allclose(tiles.DZ @ grid.mean(fields["n_O3"][j]), state["ozone_m2"], rtol=1.e-12)
        np.testing.assert_allclose(state["mean_incident"], 340.25, rtol=1.e-12)
        if max(map(abs, state["drift"].values())) > 1e-8 or state["max_heat_error"] > .001:
            raise ArithmeticError("Inventory or heat residual")
    max_delta = 0.
    for i, step in enumerate(row["electric"]):
        def get(name):
            return fields["electric_"+name][i]
        bz = -5.e-5*np.sin(grid.lat)
        maps, _, _ = electric.solve(grid, grad, get("pedersen"), get("hall"),
                                    bz*get("wind_v"), -bz*get("wind_u"))
        max_delta = max(max_delta, float(np.max(np.hypot(maps["Ex"]-get("Ex"), maps["Ey"]-get("Ey")))))
        np.testing.assert_allclose(grid.mean(maps["joule"]), step["joule_W_m2"], atol=1e-15, rtol=1e-9)
        np.testing.assert_allclose(grid.mean(get("mechanical")), grid.mean(get("joule")), atol=1.e-15)
    values = {k: fields[k][-1] for k in ("olr", "rainout", "electrons_m2", "net_sw_top",
                                         "j_ground", "glow_photons")}
    values["loss_m2"] = np.einsum("z,zij->ij", tiles.DZ, tiles.REF["O3"][:, None, None]-fields["n_O3"][-1])
    values["joule"] = fields["electric_joule"][-1]
    result = {k: float(grid.mean(v)) for k, v in values.items()}
    for key in ("current_residual", "work_residual", "max_velocity", "drift", "cfl", "potential_span_V"):
        result[key] = max(s[key] for s in row["electric"])
    result.update(max_field_delta_V_m=max_delta, ozone_W_m2=float(grid.mean(fields["ozone_forcing"].sum(-1))))
    return result, values


def report(folder=ROOT):
    results, grids, regional, controls = {}, {}, {}, {}
    samples = [manufactured(n) for n in (8, 16, 24, 32, 48, 64)]
    for a, b in zip(samples, samples[1:]):
        b["order"] = float(np.log(a["relative_L2"]/b["relative_L2"])/np.log(b["n"]/a["n"]))
    for directory in ("windows", "return", "conditioned"):
        for path in sorted((folder/directory).glob("*.json")):
            results[directory+"/"+path.stem] = check(path)[0]
    conditioned = {}
    for k in atmosphere.KINDS:
        group = []
        last = None
        for n in GRIDS:
            path = folder/f"windows/{k}_{n}_3_0_1_20.json"
            row, maps = check(path)
            group.append(row)
            if last:
                g = Shell(n-2)
                regional[f"{k}_{n-2}_{n}"] = {name: difference(g, old, restrict(maps[name], n-2))
                                              for name, old in last.items()}
            if n == 4:
                _, reference = check(folder/"conditioned"/path.name)
                conditioned[k] = {name: difference(Shell(n), maps[name], reference[name]) for name in maps}
                _, off = check(folder/f"windows/{k}_4_3_0_0_20.json")
                controls[k] = difference(Shell(n), off["electrons_m2"], maps["electrons_m2"])
            last = maps
        grids[k] = {name: prior.diagnostic(GRIDS, [r[name] for r in group]) for name in last}
    forecast = read("forecast.json", folder)
    train = prior.diagnostic(GRIDS[:-1], grids["inverse"]["loss_m2"]["values"][:-1])
    if (list(train["levels"]) != forecast["train"]["levels"] or train["values"] != forecast["train"]["values"]):
        raise ValueError("Forecast inputs changed")
    actual = grids["inverse"]["loss_m2"]["values"][-1]
    return dict(forecast_relative_error=forecast["forecast"]/actual-1, conditioned=conditioned,
                manufactured=samples, sensitivity=stability(folder), windows=results, grids=grids,
                regional=regional, without_transport_L1=controls)
