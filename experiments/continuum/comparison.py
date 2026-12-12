"""Audit the two additional four-level experiments against the same ozone policy."""
import argparse
from decimal import localcontext
import json

import numpy as np
from experiments.ozone.analyze import independent, sequence, columns
from . import ROOT, audit, inverted, thermal, save
from .joint import model


def curved():
    plan = inverted.design()
    if plan != json.loads(inverted.PLAN.read_bytes()):
        raise ValueError("Inversion plan changed")
    rows = []
    effects = []
    for level in plan["levels"]:
        x = audit.field(f"inverted/project_{level}", plan)
        other = audit.read(f"project_{level}.json")["fields"]
        for key in ("levels", "initial", "edges", "wavelengths_sha256", "sources", "parameters"):
            if x[key] != other[key]:
                raise ValueError(f"{key} mismatch")
        if x["levels"] != [level] * 4:
            raise ValueError("Wrong refinement")
        rows.append(x)
        effects.append(float(columns(x)["loss"] / columns(other)["loss"] - 1))
    return dict(audit.metrics(rows), path_effect_relative=effects)


def heated():
    plan = thermal.design()
    if plan != json.loads(thermal.PLAN.read_bytes()):
        raise ValueError("Thermal plan changed")
    loss, column, fluxes = [], [], []
    for level in plan["levels"]:
        row = audit.read(f"thermal/level_{level}.json")
        x = row["fields"]
        if row["sha256"] != model.canonical(x) or x["design"] != model.canonical(plan):
            raise ValueError(f"Stale thermal result {level}")
        if not (x["level"] == level and len(x["final"]) == 140*level
                and x["lw_order"] == 2*level and len(x["history"]) == level
                and x["history"][-1]["time_s"] == 20 and abs(x["residual_J_m2"]) < .001
                and x["max_element_drift"] < 1e-8 and x["n_streams"] == 2):
            raise ValueError(f"Invalid grid or budget {level}")
        with localcontext() as ctx:
            ctx.prec = 80
            start, end = [independent.column(x["edges"], x[k]) for k in ("initial", "final")]
            np.testing.assert_allclose(float(start-end), x["loss_m2"], rtol=2.e-12)
            np.testing.assert_allclose(float(end), x["history"][-1]["ozone_m2"], rtol=2.e-14)
            loss.append(start-end)
            column.append(end)
        fluxes.append(dict(level=level, residual_J_m2=x["residual_J_m2"],
                           delta_ground_K=x["delta_ground_K"], waves=x["wavelength_count"],
                           **x["diagnostics"][-1]))
    return dict(column=sequence(plan["levels"], column), loss=sequence(plan["levels"], loss),
                fluxes=fluxes)


def report():
    return dict(inverted=curved(), thermal=heated())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--record", action="store_true")
    args = parser.parse_args()
    result = report()
    if args.record:
        save(ROOT / "comparison.json", result)
    elif audit.read("comparison.json") != result:
        raise ValueError("Results changed")
    for name, row in result.items():
        print(name, row["loss"])
