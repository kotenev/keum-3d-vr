"""Recompute every grid diagnostic and independently integrate 3D budgets."""
import argparse
from decimal import localcontext
from pathlib import Path
import numpy as np
from experiments.continuum import joint, globe
from experiments.ozone.analyze import independent, sequence, linear_combination_norm
from research_tools.atmosphere_convergence import analyze_sequence
from . import (ROOT, read, save, sha, column, aligned, substeps, horizon, mesh, mixed, limited,
               planet, tiles, upper)


def diagnostic(levels, values):
    result = analyze_sequence(levels, list(map(float, values)))
    passed = result["conditional_convergence_gate_passed"]
    return dict(levels=levels, values=result["values"], passed=passed, reason=result["reason"],
                orders=[r["observed_order"] for r in result["triplets"]],
                gci_percent=result["finest_estimate"]["gci_percent"] if passed else None)


def ozone(levels, rows):
    with localcontext() as ctx:
        ctx.prec = 80
        pairs = [(independent.column(x["edges"], x["initial"]),
                  independent.column(x["edges"], x["final"])) for x in rows]
        totals = [end for _, end in pairs]
        losses = [start-end for start, end in pairs]
        np.testing.assert_allclose(list(map(float, totals)), [x["history"][-1]["ozone_m2"] for x in rows],
                                   rtol=2e-14)
        result = dict(loss=sequence(levels, losses), column=sequence(levels, totals))
    result["olr"] = diagnostic(levels, [x["history"][-1]["olr"] for x in rows])
    result["surface_change"] = diagnostic(levels, [x["delta_ground_K"] for x in rows])
    result["all_passed"] = all(x["passed"] for x in result.values())
    result["evolution_l1"] = []
    for a, b in zip(rows, rows[1:]):
        p = [dict(edges=r["edges"], values=r[key]) for r in (a, b) for key in ("initial", "final")]
        top = linear_combination_norm(p, [1, -1, -1, 1])["L1_m2"]
        bottom = linear_combination_norm(p[2:], [1, -1])["L1_m2"]
        result["evolution_l1"].append(top/bottom)
    return result


def thermal(module):
    plan = module.design()
    key = module.__name__.split(".")[-1]
    if read(key+".json") != plan:
        raise ValueError(f"{key} plan changed")
    levels = plan["levels"]
    rows = [read(f"{key}/level_{i}.json") for i in levels]
    for i, x in zip(levels, rows, strict=True):
        steps = (2 if module is substeps else 1)*i
        if not (x["level"] == i and x["design"] == joint.model.canonical(plan)
                and len(x["history"]) == steps and x["dt"] == 20./steps
                and x["angles"] == 2*(i+(6 if module is horizon else 2))
                and x.get("lw_angles", x["angles"]) == 2*(i+2)
                and len(x["final"]) == 156*i and x["max_element_drift"] < 1.e-8
                and x["history"][-1]["time_s"] == 20.):
            raise ValueError(f"Invalid grid {key} {i}")
        for step in x["history"]:
            if not (abs(step["stored_J_m2"]-step["external_J_m2"]) < .001
                    and step["residuals"][-1][0] <= 1.e-8 and step["residuals"][-1][1] <= 1.e-7):
                raise ValueError("Inconsistent heat or midpoint")
    return dict(full=ozone(levels, rows),
                primary=ozone(plan["primary"], [rows[levels.index(i)] for i in plan["primary"]]),
                worst_energy_J_m2=max(abs(s["residual_J_m2"]) for x in rows for s in x["history"]),
                max_element_drift=max(x["max_element_drift"] for x in rows))


def cloud(module):
    key = module.__name__.split(".")[-1]
    plan = module.design()
    if read(key+".json") != plan:
        raise ValueError("Cloud plan changed")
    rows, fields = [], []
    for level in plan["levels"]:
        tag = f"level_{level}" if module is mixed else mesh.stem(level, 1.)
        row = read(f"{key}/{tag}.json")
        path = ROOT/key/(tag+".npz")
        if sha(path.read_bytes()) != row["sha256"] or row["level"] != level:
            raise ValueError(path)
        with np.load(path) as data:
            field = data["mass_kg_m3"]
        if not np.isfinite(field).all() or field.min() < -1e-12 or abs(row["water_drift"]) > 1e-9:
            raise ValueError(tag)
        fields.append(field)
        if module is mixed:
            if abs(row["enthalpy_drift"]) > 1e-10:
                raise ValueError("Latent heat")
            record = row["kg_m2"]
        else:
            if not (row["design"] == plan and row["max_cfl"] < .85 and abs(row["ozone_drift"]) < 1.e-9
                    and row["max_divergence"] < 1e-10 and row["history"][-1]["time_s"] == 1200):
                raise ValueError("Broken budget")
            record = row["history"][-1]
        np.testing.assert_allclose(field[-1].mean((1, 2, 3))*plan["height_m"],
                                   [record[k] for k in plan["metrics"][:3]], rtol=2e-7)
        rows.append(record)
    series = {k: diagnostic(plan["levels"], [r[k] for r in rows]) for k in plan["metrics"]}
    differences = [(abs(a-b).sum((0, 2, 3, 4))/abs(b).sum((0, 2, 3, 4))).tolist()
                   for a, b in zip(fields, fields[1:])]
    return dict(metrics=series, relative_l1=differences,
                passed=bool(all(s["passed"] for s in series.values()) and max(differences[-1]) < .05))


def globe_case(key):
    kind, n, dt, connected = planet.CASES[key]
    r = read(f"planet/{key}.json")
    grid = globe.Shell(n)
    path = ROOT/"planet"/(key+".npz")
    if not (r["code"] == sha(Path(planet.__file__).read_bytes()) and r["sha256"] == sha(path.read_bytes())
            and (r["kind"], r["n"], r["dt"], r["connected"]) == planet.CASES[key]
            and len(r["history"])*dt == planet.DURATION):
        raise ValueError(key)
    start, ions, _, _, water, *_ = planet.initialize(grid)
    before = planet.inventory(grid, start, ions, water, np.zeros((n, 2*n)))
    with np.load(path) as data:
        rows = {k: data[k] for k in data.files}
    for i, x in enumerate(r["history"]):
        lower = {k: rows["n_"+k][i] for k in start}
        higher = {k: rows["upper_"+k][i] for k in ions}
        now = planet.inventory(grid, lower, higher, rows["water"][i], rows["rainout"][i])
        for atom in now:
            if abs(now[atom]/before[atom]-1) > 1e-8:
                raise ArithmeticError(atom)
        np.testing.assert_allclose(tiles.DZ @ grid.mean(lower["O3"]), x["ozone_m2"], rtol=1e-13)
        np.testing.assert_allclose(upper.DZ @ grid.mean(higher["e"]), x["electrons_m2"], rtol=1e-13)
        np.testing.assert_allclose(higher["e"], sum(higher[k] for k in upper.ion.IONS), rtol=1.e-12)
        for k in ("j_ground", "olr", "external_J_m2", "stored_J_m2"):
            np.testing.assert_allclose(grid.mean(rows[k][i]), x[k], rtol=1.e-12)
        if not (abs(x["mean_incident"]-340.25) < 1e-9 and x["max_heat_error"] < .001
                and x["max_cfl"] < .8 and x["lid"] < 1.e-10):
            raise ArithmeticError(key)
    end = r["history"][-1]
    initial_o3 = float(tiles.DZ @ grid.mean(start["O3"]))
    return dict(end, loss_m2=initial_o3-end["ozone_m2"],
                worst_drift=max(abs(v) for h in r["history"] for v in h["drift"].values()),
                worst_heat=max(h["max_heat_error"] for h in r["history"]))


def report():
    return dict(thermal={m.__name__.split(".")[-1]: thermal(m) for m in (column, aligned, substeps, horizon)},
                clouds={m.__name__.split(".")[-1]: cloud(m) for m in (mesh, mixed, limited)},
                planet={k: globe_case(k) for k in planet.CASES})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--record", action="store_true")
    args = parser.parse_args()
    summary = report()
    if args.record:
        save(ROOT/"report.json", summary)
    elif read("report.json") != summary:
        raise ValueError("Report changed")
    for group, result in summary["thermal"].items():
        print(group, result["primary"]["loss"]["reason"], result["primary"]["all_passed"])
