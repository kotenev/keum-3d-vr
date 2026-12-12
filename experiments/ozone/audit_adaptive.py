"""Recompute diagnostics from profiles and verify their bindings before reporting."""
import argparse
import json
from pathlib import Path
import numpy as np

from . import adaptive, analyze, feedback, grazing, holdout, instant, nested
from .adaptive import DEFAULT, model
from .analyze import columns, independent, require, sequence

STEPS = (20, 10, 5, 2.5, 1.25)


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    return model.sha(Path(path).read_bytes())


def checked(name, module):
    entry = read(DEFAULT/f"{name}.json")
    require(entry["code"] == digest(module.__file__), f"Wrong source for {name}")
    if "fields" not in entry:
        return entry
    data = entry["fields"]
    require(entry["sha256"] == model.canonical(data), f"Invalid payload for {name}")
    return data


def rate_gates(levels, rows):
    # Reuse the same relative and ULP rules. These values have units m^-2 s^-1.
    result = {}
    for channel, values in zip([*instant.CHANNELS, "sum"], [*zip(*rows), list(map(sum, rows))]):
        gate = sequence(list(levels), [independent.number(x) for x in values])
        result[channel] = {k.replace("_m2", "_m2_s"): v for k, v in gate.items()}
    return result


def rates():
    a, b = checked("instant", instant), checked("grazing", grazing)
    require(a["channels"] == b["channels"] == list(instant.CHANNELS), "Wrong channels")
    w = instant.native(instant.initial(2)[2])
    require(model.canonical(w.tolist()) == a["native_grid_sha256"] and a["nodes"] ==
            [len(nested.refine(w, i)) for i in instant.LEVELS], "Unexpected spectral knots")
    tests = {"spectral": rate_gates(instant.LEVELS, a["spectral"])}
    for scheme in ("gauss", "composite"):
        levels = [4, 8, 16, 32]
        tests[scheme] = rate_gates(levels, [a["angular"][f"{scheme}_{n}"] for n in levels])
        for n in (16, 32):
            other = b["results"]["uniform" if scheme == "composite" else scheme][str(n)]
            require(np.allclose(other, a["angular"][f"{scheme}_{n}"], rtol=1e-12, atol=0),
                    "Inconsistent overlapping rates")
    for scheme, levels in grazing.DESIGN.items():
        tests[scheme+"_followup"] = rate_gates(
            levels, [b["results"][scheme][str(n)] for n in levels])
    return tests


def check_feedback(d):
    p = d["parameters"]
    require(len(d["residuals"]) == round(p["duration_s"]/p["coupling_step_s"]) and
            d["tolerance"] == feedback.TOL, "Bad iteration count or tolerance")
    for r in d["residuals"]:
        require(0 < len(r) <= 8 and 0 <= r[-1] <= feedback.TOL and
                all(x > feedback.TOL for x in r[:-1]), "Invalid stopping rule")


def report():
    runs, _, _ = analyze.load(analyze.OUTPUT)
    base = runs["mid_n4"]
    p = adaptive.plan()
    require(p == read(DEFAULT/"design.json"), "Changed design")
    repeat = read(DEFAULT/"repeat.json")
    require(repeat["fields"] == runs["mid_n8"] and
            repeat["sha256"] == model.canonical(repeat["fields"]), "Repeat mismatch")
    for name in p["tasks"]:
        runs[name] = analyze.read_run(DEFAULT/f"{name}.json", p, name,
                                      model.read_plan(analyze.BASE), True)
    cfg = model.AlignedExperiment.from_dict(base["parameters"])
    w = cfg.grids()[1]
    for i in (2, 4, 8):
        d = checked(f"nested_{i}", nested)
        grid = nested.refine(w, i)
        require(d["nodes"] == len(grid) and d["refinement"] == i and
                model.canonical(grid.tolist()) == d["wavelengths_sha256"] and
                d["parameters"] == base["parameters"], "Bad nested solver inputs")
        runs[f"nested_{i}"] = d

    reactor = {}
    archived = read(Path("data/atmosphere_carbon_chamber_2026-12-11/campaign/report.json"))
    for step in STEPS:
        d = checked(f"column_{step}", feedback)
        require(d["parameters"] == dict(base["parameters"], coupling_step_s=step) and
                d["wavelengths_sha256"] == base["wavelengths_sha256"], "Wrong feedback case")
        check_feedback(d)
        runs[f"column_{step}"] = d
        if step == 1.25:
            continue
        r = checked(f"reactor_{step}", feedback)
        check_feedback(r)
        require((r["species"], r["reactions"], len(r["channels"])) == (31, 89, 19)
                and r["parameters"]["coupling_step_s"] == step, "Wrong chamber")
        for key, bound in feedback.chamber.CRITERIA.items():
            require(0 <= r["budgets"][key] <= bound, key)
        old = archived["cases"]["time_dt"+str(float(step)).replace(".", "p")]["final_columns_m2"]
        reactor[str(step)] = dict(final_o3=r["final_columns_m2"]["O3"],
                relative_shift={k: r["final_columns_m2"][k]/old[k]-1 for k in ("O3", "HCHO", "CH4")},
                iterations=max(map(len, r["residuals"])), budgets=r["budgets"])

    keys = ["mid_n4", "streams4", "streams8", "streams16", "angle32", "check8",
            "spectrum", "spectrum005", "spectrum0025", "spectral1", "spectral2",
            "spectral3", "spectral4", "joint8", "joint16", "nested_2", "nested_4", "nested_8",
            *[f"column_{t}" for t in STEPS]]
    for k in keys:
        d = runs[k]
        require(d["edges"] == base["edges"] and d["initial"] == base["initial"] and
                d["sources"] == base["sources"] and min(d["final"]) >= 0 and
                max(map(abs, d["element_drift"].values())) <= 1e-8, f"Bad state {k}")

    values = {k: columns(runs[k]) for k in keys}
    loss = {k: float(v["loss"]) for k, v in values.items()}
    require(abs(loss["check8"]/loss["streams8"]-1) < 1e-10, "Basis mismatch")
    times = [f"column_{t}" for t in STEPS]
    gates = {k: sequence([1, 2, 4, 8, 16], [values[n][k] for n in times])
             for k in ("loss", "column")}
    gates["angular_loss"] = sequence([2, 4, 8, 16, 32],
        [values[n]["loss"] for n in keys[:5]])
    gates["nested_loss"] = sequence([1, 2, 4, 8],
        [values[n]["loss"] for n in ("mid_n4", "nested_2", "nested_4", "nested_8")])
    stats = read(holdout.FOLDER/"holdout.json")
    require(stats["sources"] == {p.name: digest(p) for p in holdout.FOLDER.glob("*.l100")}
            and stats["fields_sha256"] == model.canonical(runs["column_2.5"]), "Wrong holdout")
    inputs = [p for p in DEFAULT.rglob("*") if p.is_file() and p.name != "audit.json"]
    inputs.extend(Path(__file__).parent.glob("*.py"))
    return dict(inputs={str(p.relative_to(model.ROOT) if p.is_absolute() else p): digest(p)
                        for p in sorted(inputs)}, repeat_sha256=repeat["sha256"], loss_m2=loss,
                gates=gates, instantaneous=rates(), reactor=reactor,
                max_element_drift=max(abs(x) for k in keys for x in runs[k]["element_drift"].values()),
                max_iterations=max(len(r) for n in times for r in runs[n]["residuals"]),
                worst_final_residual=max(r[-1] for n in times for r in runs[n]["residuals"]),
                holdout_mean_l1=stats["mean_relative_l1"], production_changed=False,
                full_physical_validation=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()
    audit = report()
    path = DEFAULT/"audit.json"
    if args.save:
        model.write_new(path, audit)
    require(audit == read(path), "Stored diagnostics differ")
    print("Verified", len(audit["inputs"]), "inputs")
