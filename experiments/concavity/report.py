"""Audit the original sequences and the separately disclosed exploratory refinement."""
import json
from pathlib import Path
import numpy as np
from experiments.ozone.analyze import columns, sequence
from experiments.ozone.adaptive import model
from . import angular, graded, cosine, hybrid, energy, broadband, extension
from .acquire import ROOT, sha, save

RULES = dict(split=angular, cubic=graded, cosine=cosine, hybrid=hybrid)


def read(path, module):
    entry = json.loads(path.read_bytes())
    data = entry["fields"]
    model.require(model.canonical(data) == entry["sha256"], str(path))
    model.require(entry["code"] == sha(Path(module.__file__).read_bytes()), "Runner changed")
    if "table" in entry:
        model.require(entry["table"] == sha(energy.TABLE.read_bytes()), "Chemical reference changed")
    if "upstream" in entry:
        model.require(entry["upstream"] == sha(Path(energy.__file__).read_bytes()), "Energy code changed")
    return data


def angles(name, levels=None):
    rule = RULES[name]
    levels = levels or list(rule.LEVELS)
    rows = [read(ROOT/"angles"/f"{name}_{k}.json", rule) for k in levels]
    base = angular.midpoint.plan()["tasks"]["mid_n4"]
    for row, k in zip(rows, levels):
        p = row["parameters"]
        model.require(p["n_streams"] == len(rule.nodes(k)[0]), "Angle count")
        model.require(all(v == p[key] for key, v in base.items() if key != "n_streams"), "Setup")
        model.require(all(row[key] == rows[0][key] for key in
            ("edges","wavelengths_sha256","sources","initial")), "Input drift")
    values = list(map(columns, rows))
    result = {key: sequence(levels, [v[key] for v in values]) for key in values[0]}
    result.update(streams=[r["parameters"]["n_streams"] for r in rows],
                  retries=sum(r["chemistry_retries"] for r in rows),
                  max_drift=max(abs(x) for r in rows for x in r["element_drift"].values()))
    return result


def heat(name, module):
    data = read(ROOT/module.__name__.split(".")[-1]/f"{name}.json", module)
    steps = data["history"]
    dt = data["dt_s"]
    external = sum(v*dt for step in steps for key, v in step["flux_W_m2"].items()
                   if key.startswith("net_") or key == "unresolved")
    error = sum(data["stores_J_m2"].values())-external
    model.require(abs(external-data["external_J_m2"]) < 1e-8, "Flux accounting")
    model.require(abs(error) < .001 and steps[-1]["time_s"] == 20., "Energy mismatch")
    j, t = np.max([s["residuals"][-1] for s in steps], axis=0)
    model.require(j <= 1e-8 and t <= 1e-7 and data["max_element_drift"] <= 1e-8, "Coupling")
    loss = np.diff(data["edges"])@(np.array(data["initial"])-data["final"])
    return dict(loss_m2=loss, stores_J_m2=data["stores_J_m2"], external_J_m2=external,
                residual_J_m2=error, max_relative_J=j, max_temperature_residual_K=t,
                max_element_drift=data["max_element_drift"], ground_change_K=data["delta_ground_K"])


def report():
    rules = {name: angles(name) for name in RULES}
    last = [r["loss"]["values_m2"][-1] for r in rules.values()]
    thermal = {name: heat(name, module) for module in (energy, broadband) for name in module.CASES}
    plan = json.loads(extension.PLAN.read_bytes())
    model.require(plan == extension.plan(), "Extension design mismatch")
    extra = angles("hybrid", plan["levels"])
    exploratory = angles("hybrid", plan["levels"][:-1])
    complete = angles("hybrid", [3]+plan["levels"])
    return dict(rules=rules, exploratory_hybrid=exploratory, extended_hybrid=extra,
                full_hybrid=complete, finest_span_relative=(max(last)-min(last))/min(last),
                thermal=thermal, max_absolute_residual_J_m2=max(abs(r["residual_J_m2"]) for r in thermal.values()))


if __name__ == "__main__":
    save(ROOT/"numerics.json", report())
