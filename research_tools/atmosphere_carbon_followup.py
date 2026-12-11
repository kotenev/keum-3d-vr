"""Sourced carbon photochemistry in an explicit 298 K, 1 bar research box.

Adds CO oxidation, methyl-peroxy termination, and both HCHO photolysis
channels to the retained six-reaction methane mechanism. HCHO absorption is
coupled to a uniform single-pass slab, with no scattering. This opt-in model
does not replace the atmospheric solver or imply a complete VOC mechanism.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import platform

import numpy as np
import scipy

from labs.concave.advanced import chemistry, coupled
from labs.concave.advanced.settings import json_ready
from . import atmosphere_v22_carbon as predecessor
from .atmosphere_spectral_diagnostics import strict_json

ROOT = Path(__file__).resolve().parents[1]
TABLE = Path(__file__).with_name("data") / "hcho_atkinson_2006.json"
SOURCE = "https://doi.org/10.5194/acp-6-3625-2006"
AIR_COLLIDER_SOURCE = "https://doi.org/10.5194/acp-25-3481-2025"
TEMPERATURE_K = 298.
PRESSURE_PA = 100000.
K_B = 1.380649e-23
SCHEMA = "keum.carbon-photochemistry-followup.v1"
HCHO_CHANNELS = ("J_HCHO_H_HCO", "J_HCHO_H2_CO")
NEW_SPECIES = {"CH3OOH": {"C": 1, "H": 4, "O": 2},
               "CH3OH": {"C": 1, "H": 4, "O": 1}}


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def encoded(value):
    return (json.dumps(json_ready(value), ensure_ascii=False, sort_keys=True,
                       indent=2, allow_nan=False) + "\n").encode()


def write_new(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as stream:
        stream.write(encoded(value))


def real(value, name, minimum=0.):
    if isinstance(value, (bool, complex, np.complexfloating)) or not isinstance(value, (int, float, np.number)):
        raise ValueError(name + " must be a finite real number")
    value = float(value)
    if not math.isfinite(value) or value < minimum:
        raise ValueError(name + " is outside its finite nonnegative domain")
    return value


def load_tables():
    value = strict_json(TABLE.read_bytes())
    if value.get("schema") != "keum.hcho-photochemical-tables.v1":
        raise ValueError("Unknown HCHO table schema")
    cross = value["cross_sections"]
    yields = value["quantum_yields"]
    if (cross["temperature_K"] != TEMPERATURE_K or cross["bin_width_nm"] != 1
            or cross["units"] != "1e-21 cm2 molecule-1"
            or yields["temperature_K"] != TEMPERATURE_K or yields["pressure_Pa"] != PRESSURE_PA
            or value["implemented_domain_nm"] != [240, 360]
            or value["wavelength_convention"] != "air"):
        raise ValueError("HCHO table units or physical domain changed")
    if [row["wavelength_center_nm_air"] for row in cross["rows"]] != list(range(226, 376)):
        raise ValueError("HCHO cross-section bins are incomplete or duplicated")
    for row in cross["rows"]:
        real(row["sigma_1e21_cm2"], "cross section")
    knots = [real(row["wavelength_nm_air"], "yield wavelength") for row in yields["rows"]]
    if (len(knots) != 26 or knots[0] != 240 or knots[-1] != 360
            or any(a >= b for a, b in zip(knots, knots[1:]))):
        raise ValueError("Invalid HCHO quantum-yield grid")
    for row in yields["rows"]:
        r, m = (real(row[key], key) for key in ("radical_yield", "molecular_yield"))
        if r + m > 1 + 1e-12:
            raise ValueError("HCHO total yield exceeds one")
    return value


def spectrum(wavelengths_nm_air, photons_m2_s_nm):
    # Validate raw scalar types before NumPy can silently coerce True to 1.
    wavelengths = [real(value, "wavelength") for value in wavelengths_nm_air]
    photons = [real(value, "photon flux") for value in photons_m2_s_nm]
    if len(wavelengths) < 2 or len(wavelengths) != len(photons):
        raise ValueError("Matching wavelength and photon-flux vectors required")
    if any(a >= b for a, b in zip(wavelengths, wavelengths[1:])):
        raise ValueError("Wavelengths must strictly ascend")
    if wavelengths[0] > 240 or wavelengths[-1] < 360:
        raise ValueError("Spectrum must cover the whole declared 240-360 nm band")
    return np.asarray(wavelengths), np.asarray(photons)


def hcho_photolysis(wavelengths_nm_air, photons_m2_s_nm, *, column_m2=0.,
                    temperature_K=TEMPERATURE_K, pressure_Pa=PRESSURE_PA):
    """Both band-limited J values with conservative uniform-slab absorption.

    Source sigma is constant within each 1 nm bin. Flux and quantum yields are
    piecewise linear. Integration splits at every input/yield/bin knot, then a
    two-point Gaussian rule exactly integrates that polynomial representation.
    No scientific accuracy is inferred from exact quadrature of the table.
    """
    if real(temperature_K, "temperature") != TEMPERATURE_K or real(pressure_Pa, "pressure") != PRESSURE_PA:
        raise ValueError("HCHO quantum-yield data require exactly 298 K and 1 bar; no extrapolation")
    column = real(column_m2, "HCHO column")
    waves, flux = spectrum(wavelengths_nm_air, photons_m2_s_nm)
    table = load_tables()
    y = table["quantum_yields"]["rows"]
    yw = np.array([row["wavelength_nm_air"] for row in y])
    yr = np.array([row["radical_yield"] for row in y])
    ym = np.array([row["molecular_yield"] for row in y])
    cross = {row["wavelength_center_nm_air"]: row["sigma_1e21_cm2"] * 1e-25
             for row in table["cross_sections"]["rows"]}
    knots = np.unique(np.r_[240., 360., waves[(waves > 240) & (waves < 360)],
                            yw, np.arange(240.5, 360., 1.)])
    left, right = knots[:-1], knots[1:]
    half, midpoint = (right - left) / 2, (right + left) / 2
    nodes = np.r_[midpoint - half / math.sqrt(3), midpoint + half / math.sqrt(3)]
    weights = np.r_[half, half]
    sigma = np.array([cross[int(math.floor(w + .5))] for w in nodes])
    tau = sigma * column
    if not np.isfinite(tau).all():
        raise ValueError("HCHO optical depth overflows")
    absorbed = -np.expm1(-tau)
    mean_transmission = np.divide(absorbed, tau, out=np.ones_like(tau), where=tau != 0)
    f = np.interp(nodes, waves, flux)
    q = (np.interp(nodes, yw, yr), np.interp(nodes, yw, ym))
    j = {name: float(np.sum(weights * sigma * f * mean_transmission * branch))
         for name, branch in zip(HCHO_CHANNELS, q)}
    incident = float(np.sum(weights * f))
    transmitted = float(np.sum(weights * f * np.exp(-tau)))
    absorption = float(np.sum(weights * f * absorbed))
    branch_absorption = {name: float(np.sum(weights * f * absorbed * branch))
                         for name, branch in zip(HCHO_CHANNELS, q)}
    out = {"photolysis_s1": j, "domain_nm_air": [240, 360],
           "temperature_K": TEMPERATURE_K, "pressure_Pa": PRESSURE_PA,
           "column_m2": column, "max_optical_depth": float(tau.max()),
           "incident_band_photons_m2_s": incident,
           "transmitted_band_photons_m2_s": transmitted,
           "absorbed_band_photons_m2_s": absorption,
           "branch_absorbed_photons_m2_s": branch_absorption,
           "photon_balance_relative_residual": abs(incident - transmitted - absorption) / max(incident, 1.),
           "branch_budget_relative_residual": {
               name: abs(column * j[name] - branch_absorption[name]) / max(branch_absorption[name], 1.)
               for name in HCHO_CHANNELS},
           "quadrature_segments": len(left), "table_sha256": sha(TABLE.read_bytes()),
           "outside_band_policy": "Excluded from this band-limited calculation, not asserted to have zero absorption or yield.",
           "representation": "1 nm bin-mean sigma; linear photon flux and yields; uniform-slab mean transmission",
           "rigorous_error_bound": False}
    # Refuse nonfinite physical outputs even when all individual inputs are finite.
    encoded(out)
    return out


def build_mechanism():
    raw = deepcopy(predecessor.build_mechanism())
    for name, elements in NEW_SPECIES.items():
        if name in raw["species"]:
            raise ValueError("Carbon extension would overwrite species " + name)
        raw["species"][name] = {"elements": elements, "charge": 0}

    def reaction(name, left, right, coefficient_SI, locator, expression, *, kind="arrhenius", collider=None):
        row = {"id": name, "kind": kind, "reactants": left, "products": right,
               "rate": {"A_SI": coefficient_SI, "B_K": 0., "n": 0., "Tref_K": TEMPERATURE_K},
               "valid_T_K": [TEMPERATURE_K, TEMPERATURE_K], "source": SOURCE,
               "source_locator": locator, "source_expression": expression,
               "implementation_scope": "Published expression evaluated at fixed 298 K; no temperature extrapolation"}
        if collider:
            row["collider"] = collider
        return row

    co = {"OH": 1, "CO": 1}
    cop = {"H": 1, "CO2": 1}
    new = [reaction("C_OH_CO_ZERO_PRESSURE", co, cop, 1.44e-19, "II.A2.12, pp.3693-3694",
                    "k=1.44e-13*(1+[N2]/4.2e19) cm3 molecule-1 s-1; zero-pressure term"),
           reaction("C_OH_CO_AIR_INCREMENT", co, cop, 1.44e-19 / 4.2e25, "II.A2.12, pp.3693-3694",
                    "N2-equivalent dry-air increment; M=N2+O2 under the explicit equal-efficiency approximation",
                    kind="third_body", collider="M")]
    new[1]["bath_mapping"] = {"source": AIR_COLLIDER_SOURCE,
        "locator": "Section 3.1, discussion of Hynes1986/McCabe2001 and Table2",
        "interpretation": "N2 and O2 collisional stabilization efficiencies agree within experimental uncertainty. The dry-air box uses its prescribed total bath density; no fitted coefficient is introduced."}
    for row in new:
        row["uncertainty"] = {"delta_log10_k_at_298_K": .05,
                              "correlation": "Two terms of one published effective coefficient; not independent uncertainties"}
    rate = 3.8e-19 * math.exp(780 / TEMPERATURE_K)
    fraction = 1 / (1 + 498 * math.exp(-1160 / TEMPERATURE_K))
    new.extend([
        reaction("C_CH3O2_HO2_PEROXIDE", {"CH3O2": 1, "HO2": 1}, {"CH3OOH": 1, "O2": 1},
                 rate * (1 - fraction), "II.A2a.53, p.3770",
                 "k=3.8e-13 exp(780/T); formaldehyde fraction=1/(1+498 exp(-1160/T)); peroxide is complement"),
        reaction("C_CH3O2_HO2_FORMALDEHYDE", {"CH3O2": 1, "HO2": 1}, {"HCHO": 1, "H2O": 1, "O2": 1},
                 rate * fraction, "II.A2a.53, p.3770", "Total rate times formaldehyde branching fraction")])
    total = 1.03e-19 * math.exp(365 / TEMPERATURE_K)
    radicals = 7.4e-19 * math.exp(-520 / TEMPERATURE_K)
    new.extend([
        reaction("C_CH3O2_SELF_METHANOL", {"CH3O2": 2}, {"CH3OH": 1, "HCHO": 1, "O2": 1},
                 total - radicals, "II.A6.139, pp.3914-3916",
                 "k1=k-k2; k=1.03e-13 exp(365/T); k2=7.4e-13 exp(-520/T); event rate k*[CH3O2]^2"),
        reaction("C_CH3O2_SELF_RADICALS", {"CH3O2": 2}, {"CH3O": 2, "O2": 1},
                 radicals, "II.A6.139, pp.3914-3916", "k2=7.4e-13 exp(-520/T); species loss has factor 2")])
    for name, products in zip(HCHO_CHANNELS, ({"H": 1, "HCO": 1}, {"H2": 1, "CO": 1})):
        new.append({"id": name, "kind": "photolysis", "reactants": {"HCHO": 1},
                    "products": products, "photolysis_id": name, "source": SOURCE,
                    "source_locator": "II.A8.197, pp.3994-3998", "input_units": "s-1"})
    raw["reactions"].extend(new)
    raw["name"] = "KEUM opt-in carbon/HCHO slab box at 298 K and 1 bar"
    raw["carbon_followup"] = {"new_reactions": 8, "new_species": list(NEW_SPECIES),
                              "temperature_K": TEMPERATURE_K, "pressure_Pa": PRESSURE_PA,
                              "CO_policy": "Effective CO+OH route under excess O2; HOCO is not explicitly resolved.",
                              "source": SOURCE, "limitations": limitations()}
    # The predecessor record remains as provenance; its old limitation list is
    # explicitly historical and cannot describe this new mechanism's scope.
    raw["carbon_extension"]["historical_predecessor_scope"] = True
    chemistry.compile_mechanism(raw)
    return raw


def limitations():
    return ["Fixed 298 K and 1 bar; 2006 evaluated rates are a versioned choice, not a claim of latest consensus.",
            "Photochemistry and attenuation cover only HCHO within 240-360 nm; other neutral photolysis channels are explicitly disabled in this controlled box.",
            "A uniform single-pass absorbing slab has no multiple scattering, vertical transport or thermal balance.",
            "CH3OH and CH3OOH are terminal reservoirs here; their oxidation and photolysis are not implemented.",
            "No nitrate branch, general VOC, sulfur, halogen, aqueous or heterogeneous mechanism.",
            "The effective CO route assumes excess oxygen and equal N2/O2 stabilization in dry air; HOCO and general wet-bath corrections are unresolved.",
            "Synthetic initial conditions and illumination are not measurements; no observational validation follows."]


def run_box(initial_trace_m3, wavelengths_nm_air, photons_m2_s_nm, *, duration_s=600.,
            coupling_step_s=20., path_length_m=1000., rtol=1e-8):
    duration = real(duration_s, "duration")
    step = real(coupling_step_s, "coupling step", minimum=1e-6)
    length = real(path_length_m, "path length", minimum=1e-12)
    tolerance = real(rtol, "rtol", minimum=1e-12)
    if duration > 3600 or tolerance > .001:
        raise ValueError("Research box limits: duration <=3600 s and rtol <=0.001")
    waves, flux = spectrum(wavelengths_nm_air, photons_m2_s_nm)
    mechanism = build_mechanism()
    compiled = chemistry.compile_mechanism(mechanism)
    if not isinstance(initial_trace_m3, dict) or set(initial_trace_m3) - set(compiled.species):
        raise ValueError("Trace concentrations must name mechanism species")
    if set(initial_trace_m3) & {"N2", "O2"}:
        raise ValueError("The prescribed 1 bar dry-air N2/O2 bath must not be overridden")
    air = PRESSURE_PA / (K_B * TEMPERATURE_K)
    state = {name: [real(value, "initial " + name)] for name, value in initial_trace_m3.items()}
    if math.fsum(value[0] for value in state.values()) > .001 * air:
        raise ValueError("Trace inventory exceeds the declared 0.1% fixed-bath approximation")
    state.update(N2=[.79 * air], O2=[.21 * air])
    for name in compiled.species:
        state.setdefault(name, [0.])
    start = deepcopy(state)
    initial_totals = chemistry.element_totals(state, compiled)
    suppressed = [r["photolysis_id"] for r in mechanism["reactions"]
                  if r["kind"] == "photolysis" and r["photolysis_id"] not in HCHO_CHANNELS]
    history, diagnostics = [], []
    counts = {name: 0. for name in HCHO_CHANNELS}
    elapsed = 0.
    while True:
        radiation = hcho_photolysis(waves, flux, column_m2=state["HCHO"][0] * length)
        history.append({"time_s": elapsed, "concentrations_m3": deepcopy(state), "radiation": radiation})
        if elapsed >= duration:
            break
        dt = min(step, duration - elapsed)
        j = {name: [0.] for name in suppressed}
        j.update({name: [value] for name, value in radiation["photolysis_s1"].items()})
        advanced = chemistry.integrate_chemistry(state, [TEMPERATURE_K], j, dt,
            mechanism=compiled, temperature_policy="raise", rtol=tolerance, air_number_density_m3=[air])
        diagnostics.append(json_ready(advanced["diagnostics"]))
        for name in HCHO_CHANNELS:
            counts[name] += float(advanced["integrated_photolysis_events_m3"][name][0])
        state = json_ready(advanced["concentrations_m3"])
        elapsed = min(elapsed + dt, duration)
    final_totals = chemistry.element_totals(state, compiled)
    element_drift = {name: float((final_totals[name][0] - value[0]) / max(abs(value[0]), 1.))
                     for name, value in initial_totals.items()}
    return {"schema": SCHEMA, "parameters": {"duration_s": duration, "coupling_step_s": step,
            "path_length_m": length, "rtol": tolerance, "temperature_K": TEMPERATURE_K,
            "pressure_Pa": PRESSURE_PA, "initial_trace_m3": dict(initial_trace_m3)},
            "initial_concentrations_m3": start, "concentrations_m3": state,
            "history": history, "chemistry_diagnostics": diagnostics,
            "integrated_HCHO_photolysis_events_m3": counts,
            "relative_element_drift": element_drift,
            "suppressed_other_photolysis_channels": suppressed,
            "species_count": len(compiled.species), "reaction_count": len(compiled.reactions),
            "runtime": {"python": platform.python_version(), "numpy": np.__version__, "scipy": scipy.__version__},
            "mechanism_sha256": sha(encoded(mechanism)), "table_sha256": sha(TABLE.read_bytes()),
            "observational_validation": False, "full_atmosphere_coupling": False, "limitations": limitations()}


def source_files():
    paths = [Path(__file__), TABLE, Path(predecessor.__file__),
             Path(chemistry.__file__), ROOT / "research_tools/atmosphere_spectral_diagnostics.py"]
    return {path.relative_to(ROOT).as_posix(): sha(path.read_bytes()) for path in paths}


def roundoff_bound(operations):
    epsilon = np.finfo(float).eps
    return operations * epsilon / (1 - operations * epsilon)


def check_radiation_replay(actual, expected):
    """Allow bounded floating-point replay noise, preserving exact metadata.

    Interpolation/exp evaluation and ordered positive sums can differ by ULPs
    across builds. The budget counts 64 operations per Gaussian node, with a
    2048-operation floor. It is an engineering replay allowance, not a physical
    spectral error bound. Dimensionless residuals need an absolute allowance
    because their exact value is zero and their stored value is roundoff.
    """
    relative = roundoff_bound(max(2048, 128 * expected["quadrature_segments"]))

    def compare(a, b, path):
        if isinstance(b, dict):
            if not isinstance(a, dict) or set(a) != set(b):
                raise ValueError("Saved photon metadata differs: " + path)
            for key in b:
                compare(a[key], b[key], path + "/" + key)
        elif isinstance(b, list):
            if not isinstance(a, list) or len(a) != len(b):
                raise ValueError("Saved photon metadata differs: " + path)
            for i, (x, y) in enumerate(zip(a, b)):
                compare(x, y, path + "/" + str(i))
        elif isinstance(b, float):
            x = real(a, "saved photon quantity")
            allowance = relative if "residual" in path else 0.
            if not math.isclose(x, b, rel_tol=relative, abs_tol=allowance):
                raise ValueError("Saved photon quantity differs beyond floating-point replay budget: " + path)
        elif type(a) is not type(b) or a != b:
            raise ValueError("Saved photon metadata differs: " + path)

    compare(actual, expected, "radiation")


def summarize_runs(plan, runs):
    required = {"dark", "light_coarse_rtol", "light_tight_rtol", "light_half_step"}
    if set(runs) != required:
        raise ValueError("All predeclared dark/tolerance/step cases are required")
    for name, result in runs.items():
        expected = {**plan["common_parameters"], **plan["cases"][name]["parameters"]}
        if result["parameters"] != expected or result["mechanism_sha256"] != plan["mechanism_sha256"]:
            raise ValueError("Saved run identity or parameters differ: " + name)
        if result["table_sha256"] != plan["table_sha256"]:
            raise ValueError("Saved run spectral table differs")
        mechanism = build_mechanism()
        if result["species_count"] != len(mechanism["species"]) or result["reaction_count"] != len(mechanism["reactions"]):
            raise ValueError("Saved mechanism counts differ")
        for species, values in result["concentrations_m3"].items():
            if len(values) != 1:
                raise ValueError("Saved box must have one layer")
            real(values[0], "saved " + species)
        history = result["history"]
        count = math.ceil(expected["duration_s"] / expected["coupling_step_s"])
        times = [min(i * expected["coupling_step_s"], expected["duration_s"]) for i in range(count + 1)]
        if ([row["time_s"] for row in history] != times
                or history[0]["concentrations_m3"] != result["initial_concentrations_m3"]
                or history[-1]["concentrations_m3"] != result["concentrations_m3"]
                or len(result["chemistry_diagnostics"]) != count):
            raise ValueError("Saved box temporal history differs")
        before = chemistry.element_totals(result["initial_concentrations_m3"], mechanism)
        after = chemistry.element_totals(result["concentrations_m3"], mechanism)
        drift = {element: float((after[element][0] - value[0]) / max(abs(value[0]), 1.))
                 for element, value in before.items()}
        saved = result["relative_element_drift"]
        bound = roundoff_bound(4 * len(mechanism["species"]))
        if (set(drift) != set(saved)
                or any(not isinstance(saved[element], (int, float)) or isinstance(saved[element], bool)
                       or not math.isfinite(saved[element])
                       or abs(drift[element] - saved[element]) > bound for element in drift)):
            raise ValueError("Saved element budget differs beyond floating-point replay allowance")
        incident = plan["synthetic_incident_photons_m2_s_nm"]
        if plan["cases"][name]["illumination"] == "dark":
            incident = [0.] * len(incident)
        for row in history:
            recomputed = hcho_photolysis(plan["wavelengths_nm_air"], incident,
                column_m2=row["concentrations_m3"]["HCHO"][0] * expected["path_length_m"])
            check_radiation_replay(row["radiation"], recomputed)
    carbon = list(predecessor.CARBON_SPECIES) + ["CO2", *NEW_SPECIES]
    pairs = (("rtol", "light_coarse_rtol", "light_tight_rtol"),
             ("coupling_step", "light_tight_rtol", "light_half_step"))
    sensitivities = {label: {name: abs(runs[a]["concentrations_m3"][name][0] - runs[b]["concentrations_m3"][name][0])
                    / max(runs[a]["concentrations_m3"][name][0], runs[b]["concentrations_m3"][name][0], 1.)
                    for name in carbon} for label, a, b in pairs}
    summary = {"schema": SCHEMA, "plan_sha256": plan["plan_sha256"],
               "new_box_runs": len(runs), "species_count": 31, "reaction_count": 89,
               "final_carbon_concentrations_m3": {name: {species: result["concentrations_m3"][species][0]
                    for species in carbon} for name, result in runs.items()},
               "sensitivity_by_carbon_species": sensitivities,
               "maximum_relative_element_drift": {name: max(abs(value) for value in result["relative_element_drift"].values())
                    for name, result in runs.items()},
               "maximum_photon_balance_residual": {name: max(row["radiation"]["photon_balance_relative_residual"]
                    for row in result["history"]) for name, result in runs.items()},
               "retry_count": {name: sum(row["retry_count"] for row in result["chemistry_diagnostics"])
                    for name, result in runs.items()},
               "historical_results_replaced": False, "observational_validation": False,
               "full_atmosphere_coupling": False, "rigorous_error_bound": False,
               "replay_roundoff_policy": "Element drift: gamma(4*species_count) absolute; photon positives: gamma(max(2048,128*segments)) relative; photon residuals also absolute. Exact metadata and original file hashes retained.",
               "limitations": limitations()}
    summary["report_sha256"] = sha(encoded(summary))
    return summary


def execute(directory):
    directory = Path(directory)
    if directory.exists() and any(directory.iterdir()):
        raise ValueError("Preserve evidence: use an empty output directory")
    traces = {"CH4": 4e19, "CO": 4e19, "HCHO": 1e20, "OH": 1e12, "HO2": 1e12,
              "CH3O2": 1e12, "NO": 2e16}
    waves = np.arange(240., 360.001, .5).tolist()
    flux = [1e17] * len(waves)
    cases = {"dark": {"illumination": "dark", "parameters": {"coupling_step_s": 20., "rtol": 1e-8}},
             "light_coarse_rtol": {"illumination": "synthetic", "parameters": {"coupling_step_s": 20., "rtol": 1e-6}},
             "light_tight_rtol": {"illumination": "synthetic", "parameters": {"coupling_step_s": 20., "rtol": 1e-8}},
             "light_half_step": {"illumination": "synthetic", "parameters": {"coupling_step_s": 10., "rtol": 1e-8}}}
    mechanism = build_mechanism()
    plan = {"schema": SCHEMA, "created_at_utc": datetime.now(timezone.utc).isoformat(),
            "source_files_sha256": source_files(), "physical_source_binding": coupled.source_binding(),
            "mechanism_sha256": sha(encoded(mechanism)), "table_sha256": sha(TABLE.read_bytes()),
            "wavelengths_nm_air": waves, "synthetic_incident_photons_m2_s_nm": flux,
            "common_parameters": {"duration_s": 600., "path_length_m": 1000., "temperature_K": TEMPERATURE_K,
                                  "pressure_Pa": PRESSURE_PA, "initial_trace_m3": traces},
            "cases": cases, "new_acceptance_threshold": None,
            "purpose": "Prespecified synthetic dark/light, tolerance and coupling-step controls; no observational fit",
            "limitations": limitations()}
    plan["plan_sha256"] = sha(encoded(plan))
    write_new(directory / "plan.json", plan)
    write_new(directory / "mechanism.json", mechanism)
    runs = {}
    for name, case in cases.items():
        result = run_box(traces, waves, flux if case["illumination"] == "synthetic" else [0.] * len(waves),
                         duration_s=600., path_length_m=1000., **case["parameters"])
        if source_files() != plan["source_files_sha256"] or coupled.source_binding() != plan["physical_source_binding"]:
            raise ValueError("Sources changed during carbon calculation")
        write_new(directory / (name + ".json"), result)
        runs[name] = result
    summary = summarize_runs(plan, runs)
    write_new(directory / "report.json", summary)
    manifest = {path.name: sha(path.read_bytes()) for path in directory.iterdir() if path.is_file()}
    write_new(directory / "manifest.json", {"schema": SCHEMA, "files_sha256": manifest})
    return summary


def verify(directory):
    directory = Path(directory)
    manifest = strict_json((directory / "manifest.json").read_bytes())
    expected = {"plan.json", "mechanism.json", "report.json", "dark.json", "light_coarse_rtol.json",
                "light_tight_rtol.json", "light_half_step.json"}
    if manifest.get("schema") != SCHEMA or set(manifest.get("files_sha256", {})) != expected:
        raise ValueError("Evidence manifest inventory differs")
    for name, digest in manifest["files_sha256"].items():
        if sha((directory / name).read_bytes()) != digest:
            raise ValueError("Evidence bytes changed: " + name)
    plan = strict_json((directory / "plan.json").read_bytes())
    if (plan.get("schema") != SCHEMA or plan.get("plan_sha256") != sha(encoded({k: v for k, v in plan.items() if k != "plan_sha256"}))
            or plan["source_files_sha256"] != source_files() or plan["physical_source_binding"] != coupled.source_binding()):
        raise ValueError("Frozen plan or source identity differs")
    runs = {name: strict_json((directory / (name + ".json")).read_bytes()) for name in plan["cases"]}
    report = summarize_runs(plan, runs)
    if strict_json((directory / "report.json").read_bytes()) != report:
        raise ValueError("Saved report differs from archived runs")
    return {"schema": SCHEMA, "verification_passed": True, "new_solver_calls": 0,
            "plan_sha256": plan["plan_sha256"], "report_sha256": report["report_sha256"]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("run", "verify"))
    parser.add_argument("--directory", required=True, type=Path)
    args = parser.parse_args(argv)
    result = execute(args.directory) if args.command == "run" else verify(args.directory)
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
