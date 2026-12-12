"""Recompute held-out scores, projected profile errors and transfer gates."""
from pathlib import Path
import argparse
import json
import zipfile

import numpy as np

from experiments.ozone import analyze
from experiments.ozone.adaptive import DEFAULT, model
from experiments.transfer import angles, dense, thermal
from .collect import FOLDER, ROOT, PLAN, SOURCE, save, sha
from .features import holdout, parse, read_years

MODELS = ROOT/"models"
LABELS = ["previous", "calendar", "weather"]
require = model.require


def load(path):
    return json.loads(path.read_bytes())


def tables():
    with (MODELS/"predictions.txt").open() as f:
        for header in f:
            name, n = header.split()
            rows = np.array([list(map(int, next(f).split())) for _ in range(int(n))], dtype=np.int64)
            require(rows.shape == (int(n), 4) and rows.min() >= 0 and rows.max() < 10**14,
                    "Invalid observations or predictions")
            yield name, rows


def summary(scores, names):
    a = np.array([scores[n]["l1"] for n in names])
    months = np.array([int(n.split("_")[2]) for n in names])
    # Resample whole months, so dates in a campaign are not treated as independent.
    counts = np.bincount(months)[1:]
    require(len(counts) == 12 and counts.min() > 0, "Year incomplete")
    blocks = np.array([a[months == m].sum(0) for m in range(1, 13)])
    draws = np.random.default_rng(20261212).integers(0, 12, size=(10000, 12))
    gain = (blocks[:, 0]-blocks[:, 2])[draws].sum(1)/counts[draws].sum(1)
    return dict(n=len(names), bins=sum(scores[n]["bins"] for n in names),
                l1=dict(zip(LABELS, a.mean(0).tolist())),
                wins=dict(zip(LABELS[1:], (a[:, 1:] < a[:, :1]).sum(0).tolist())),
                month_balanced=dict(zip(LABELS, (blocks/counts[:, None]).mean(0).tolist())),
                weather_gain_bootstrap_025_975=np.quantile(gain, [.025, .975]).tolist(),
                worst_weather=names[int(a[:, 2].argmax())],
                weather_setbacks=[n for n, row in zip(names, a) if row[2] >= row[0]])


def profile_scores():
    old = load(FOLDER/"holdout.json")
    design = load(MODELS/"design.json")
    first = load(ROOT/"design.json")
    for mode in ("calendar", "weather"):
        a = design["models"][mode]["best"]
        b = first["models"][mode]["best"]
        require(a["left"] == b["left"] and a["right"] == b["right"]
                and abs(a["weight"]-b["weight"]) < 1e-12, "Model selection changed")
    for key, file in [("implementation", Path(__file__).with_name("fit.py")),
                      ("features", Path(__file__).with_name("features.py")),
                      ("source_index", ROOT/"sources.json"), ("selection", PLAN)]:
        require(design[key] == sha(file.read_bytes()), key)
    with zipfile.ZipFile(SOURCE) as f:
        expected = load(ROOT/"sources.json")
        require(all(sha(f.read(n)) == h for n,h in expected.items()), "Raw source mismatch")
        excluded = "bu1227_2026_10_16_15.l100"
        require(parse(f.read(excluded))[0]["metadata"]["Station"] == "Erker's Ranch, CO", excluded)
    target = read_years((2025, 2026))
    lean = (MODELS/"lean-scores.txt").read_text().splitlines()
    scores = {}
    for flight, (name, rows), line in zip(target, tables(), lean, strict=True):
        require(flight.name == name and name not in scores, "Flight mismatch")
        require(np.array_equal(np.rint(flight.measured*1e10), rows[:, 0]), "Changed observations")
        require(np.array_equal(np.rint(flight.old*1e10), rows[:, 1]), "Changed baseline")
        total = int(rows[:, 0].sum())
        residual = rows[:, 1:]-rows[:, :1]
        errors = [int(x) for x in abs(residual).sum(0)]
        expected_line = " ".join([name, str(len(rows)), *[str(x*10**12//total) for x in errors]])
        require(line == expected_line, "Lean score mismatch")
        scores[name] = dict(bins=len(rows), layout=flight.variant,
            l1=[x/total for x in errors], bias=(residual.sum(0)/total).tolist())
        if name in old["test"]:
            require(abs(scores[name]["l1"][0]-old["test"][name]["seasonal"]["relative_l1"]) < 1e-9,
                    "Original twelve-flight comparison changed")
    previous = load(PLAN)["previous_2025"]
    groups = {"previous_12": previous, "additional_43": [n for n in scores if
              "_2025_" in n and n not in previous]}
    groups.update({str(y): [n for n in scores if f"_{y}_" in n] for y in (2025, 2026)})
    return dict(labels=LABELS, excluded=excluded, scores=scores,
                summaries={k: summary(scores, v) for k,v in groups.items()})


def resolve_subcells(z, prior, ozone, before, after):
    """Multiply pre-step fine concentrations by each coarse cell's survival ratio."""
    src = np.asarray(prior["edges"])
    edges = np.unique(np.r_[src, z])
    mid = (edges[:-1]+edges[1:])/2
    cell = np.searchsorted(z, mid)-1
    region = (mid >= src[0]) & (mid < src[-1])
    start = ozone[cell].copy()
    start[region] = (np.asarray(prior["columns_m2"])/np.diff(src))[np.searchsorted(src, mid[region])-1]
    require(np.all(before > 0) and np.all(after >= 0), "Cannot scale cell")
    final = start*after[cell]/before[cell]
    for field, column in [(start, before), (final, after)]:
        mass = np.bincount(cell, weights=field*np.diff(edges))
        require(np.allclose(mass, column*np.diff(z), rtol=2e-13, atol=0), "Subcell conservation failed")
    return edges, start, final


def entry(path):
    r = load(path)
    data = r["fields"]
    require(model.canonical(data) == r["sha256"], str(path))
    require(min(data["final"]) >= 0, "Negative profile")
    return r, data


def heat_scores():
    priors = load(thermal.PRIOR)
    z = np.asarray(load(DEFAULT/"column_5.json")["fields"]["edges"])
    back = np.asarray(load(DEFAULT/"column_5.json")["fields"]["initial"])
    scores, control = {}, {}
    drift, residual, balance = [], [], []
    with zipfile.ZipFile(SOURCE) as archive:
        for name in [*priors, *thermal.CONTROL]:
            r, d = entry(ROOT/"thermal"/(name+".json"))
            require(r["prior_sha256"] == model.canonical(priors.get(name)) and
                    d["edges"] == z.tolist(), "Wrong projection input")
            require((d["heating_fraction"],d["dt_s"]) == thermal.CONTROL.get(name,(.5,5.)), name)
            drift.append(d["max_element_drift"])
            residual.extend(row[-1] for row in d["residuals"])
            balance.append(d["sensible_residual_J_m2"])
            if name in thermal.CONTROL:
                control[name] = dict(loss_m2=float(analyze.columns(d)["loss"]),
                    heating_J_m2=d["deposited_J_m2"], maximum_warming_K=max(d["delta_temperature_K"]))
                continue
            profile = parse(archive.read(name))[0]
            before, after = [np.asarray(d[k]) for k in ("initial", "final")]
            mesh, start, end = resolve_subcells(z, priors[name], back, before, after)

            def score(edges, field):
                bins = holdout.coords.compare_profile(profile, edges, field)["bins"]
                obs = np.array([b["observed_geometric_column_reconstruction_m2"] for b in bins])
                out = np.array([b["geometric_column_m2"] for b in bins])
                return float(abs(out-obs).sum()/obs.sum())

            scores[name] = dict(coarse_before=score(z, before), coarse_after=score(z, after),
                                subcell_before=score(mesh, start), subcell_after=score(mesh, end))
    require(max(drift) <= 1e-8 and max(residual) <= 1e-8, "Coupling failure")
    fixed = float(analyze.columns(load(DEFAULT/"column_5.json")["fields"])["loss"])
    require(abs(control["fixed"]["loss_m2"]/fixed-1) < 1e-10, "Zero heating control failed")
    time = analyze.sequence([1, 2, 4, 8], [analyze.columns(load(ROOT/"thermal"/(s+".json"))["fields"])["loss"]
        for s in ["half_heat_single","half_heat_coarse","half_heat","half_heat_fine"]])
    by_year = {}
    for year in ("2025","2026"):
        chosen = [r for k,r in scores.items() if f"_{year}_" in k]
        require(len(chosen) == 12, "Missing control month")
        by_year[year] = {k: float(np.mean([s[k] for s in chosen])) for k in chosen[0]}
    return dict(by_year=by_year, controls=control, time=time, flights=scores, max_drift=max(drift),
                max_residual=max(residual), max_thermal_accounting_error_J_m2=max(balance))


def transfer():
    tests = {}
    for tag, levels in [("dense", (1,2,4,8)), ("angle", angles.LEVELS)]:
        vals, counts = [], []
        for n in levels:
            r, d = entry(ROOT/"transfer"/f"{tag}_{n}.json")
            if tag == "dense":
                require(r["code"] == [sha(Path(f).read_bytes()) for f in (dense.__file__, dense.CPP)]
                        and r["level"] == n, tag)
                counts.append(r["nodes"])
            else:
                require(r["code"] == sha(Path(angles.__file__).read_bytes()) and
                        d["parameters"]["n_streams"] == n, tag)
            require(max(map(abs, d["element_drift"].values())) < 1e-8, "Element drift")
            vals.append(analyze.columns(d))
        tests[tag] = {k: analyze.sequence(list(levels), [v[k] for v in vals]) for k in ("loss","column")}
        if counts:
            tests[tag]["wavelengths"] = counts
    return tests


def report():
    return dict(profiles=profile_scores(), thermal=heat_scores(), transfer=transfer(),
                physical_validation=False, production_changed=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()
    output = report()
    if args.save:
        save(ROOT/"report.json", output)
    require(load(ROOT/"report.json") == output, "Audit mismatch")
    print(output["thermal"]["by_year"])
    for k, s in output["profiles"]["summaries"].items():
        print(k, s["l1"], s["wins"])
