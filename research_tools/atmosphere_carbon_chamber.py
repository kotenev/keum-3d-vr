"""Guarded 298 K / 1 bar carbon–radiation–diffusion chamber experiment.

This opt-in experiment closes the carbon mechanism's coupling to the scalar
multiple-scattering solver and conservative vertical diffusion. It is an
isothermal, isobaric synthetic column, not AFGL, a hydrostatic atmosphere, or
an observationally validated Earth model. All original source modules remain
unchanged. HCHO's air-wavelength tables are explicitly mapped to vacuum before
joint spectral integration, without applying the former slab shielding twice.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import gzip
import hashlib
import json
import math
from pathlib import Path
import platform

import numpy as np
import scipy
from numpy.polynomial.legendre import leggauss

from labs.concave.advanced import chemistry, dynamics, photodata, radiation, spectral
from labs.concave.advanced.settings import json_ready
from . import atmosphere_batched_radiation as batched
from . import atmosphere_carbon_followup as carbon


ROOT = Path(__file__).resolve().parents[1]
SCHEMA = "keum.carbon-chamber-coupling.v1"
AIR_INDEX_SOURCE = "https://pml.nist.gov/PhysRefData/ASD/Html/lineshelp.html#AirWavelength"
AIR_INDEX_IMPLEMENTATION_REFERENCE = "https://data.nublado.org/doxygen/c17.03/lines__service_8cpp_source.html"
COMMON = {"temperature_K": 298., "pressure_Pa": 100000., "height_m": 100.,
          "duration_s": 60., "cells": 4, "coupling_step_s": 5.,
          "eddy_diffusivity_m2_s": 10., "chemistry_rtol": 1e-8,
          "n_streams": 4, "spectral_max_segment_nm": 2., "illumination_scale": 1.,
          "surface_albedo": .1, "solar_zenith_deg": 30.}
CRITERIA = {"maximum_element_column_relative_drift": 1e-8,
            "maximum_transport_relative_budget_residual": 1e-10,
            "maximum_radiation_closure_relative_residual": 1e-8,
            "maximum_HCHO_photolysis_absorption_overshoot": 1e-12}
TRACE_MIXTURE = {"CH4": 4e19, "CO": 1e20, "HCHO": 2e20, "O3": 1e18,
                 "H2O": 1e20, "NO": 1e16, "NO2": 2e16, "OH": 1e12, "HO2": 1e13}


def encoded(value):
    return (json.dumps(json_ready(value), sort_keys=True, indent=2, allow_nan=False) + "\n").encode()


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def write_new(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = encoded(value)
    if path.suffix == ".gz":
        raw = gzip.compress(raw, mtime=0)
    with path.open("xb") as stream:
        stream.write(raw)


def air_refractive_index(vacuum_nm):
    """Peck–Reeder standard-air wavelength convention, not chamber refraction.

    (n-1)*1e8 = 8060.51 + 2480990/(132.274-sigma²)
                          +17455.7/(39.32957-sigma²), sigma in micrometres^-1.
    NIST reports the fitted range 185–1700 nm. Do not extrapolate into the EUV.
    """
    wave = np.asarray(vacuum_nm, dtype=float)
    if np.any(~np.isfinite(wave)) or np.any((wave < 185) | (wave > 1700)):
        raise ValueError("Standard-air wavelength conversion requires 185–1700 nm")
    sigma2 = (1000. / wave) ** 2
    return 1 + 1e-8 * (8060.51 + 2480990. / (132.274 - sigma2) + 17455.7 / (39.32957 - sigma2))


def air_to_vacuum(air_nm):
    air = np.asarray(air_nm, dtype=float)
    if np.any(~np.isfinite(air)) or np.any((air < 185) | (air > 1699)):
        raise ValueError("Air wavelength conversion requires 185–1699 nm")
    vacuum = air.copy()
    for _ in range(6):
        vacuum = air * air_refractive_index(vacuum)
    if np.max(np.abs(vacuum / air_refractive_index(vacuum) - air)) > 2e-12:
        raise ArithmeticError("Air/vacuum inverse did not converge")
    return vacuum


def hcho_tables_on_vacuum(vacuum_nm):
    """Point cross section/yields in their pinned domain, with explicit zeros.

    sigma is a cross section (not a spectral density), so its ordinate needs no
    Jacobian. Every integration below is in vacuum nm with matching photon
    density. Air bin boundaries, including 240 and 360 nm, are transformed too.
    """
    vacuum = np.asarray(vacuum_nm, dtype=float)
    air = np.full(vacuum.shape, np.nan)
    convertible = (vacuum >= 185) & (vacuum <= 1700)
    air[convertible] = vacuum[convertible] / air_refractive_index(vacuum[convertible])
    inside = convertible & (air >= 240) & (air <= 360)
    table = carbon.load_tables()
    rows = table["cross_sections"]["rows"]
    by_bin = {row["wavelength_center_nm_air"]: row["sigma_1e21_cm2"] * 1e-25 for row in rows}
    sigma = np.zeros_like(vacuum)
    sigma[inside] = [by_bin[int(math.floor(x + .5))] for x in air[inside]]
    yield_rows = table["quantum_yields"]["rows"]
    knots = [row["wavelength_nm_air"] for row in yield_rows]
    branches = {}
    for name, key in zip(carbon.HCHO_CHANNELS, ("radical_yield", "molecular_yield")):
        values = np.zeros_like(vacuum)
        values[inside] = np.interp(air[inside], knots, [row[key] for row in yield_rows])
        branches[name] = values
    return sigma, branches


def quadrature(maximum_segment_nm):
    table = carbon.load_tables()
    air_knots = np.unique(np.r_[240., 360., np.arange(240.5, 360., 1.),
                                [row["wavelength_nm_air"] for row in table["quantum_yields"]["rows"]]])
    protected = np.r_[121., 780., 280., 450., spectral.BREAKPOINTS_NM, air_to_vacuum(air_knots)]
    knots = np.unique(np.r_[np.arange(121., 780., maximum_segment_nm), protected])
    knots = knots[(knots >= 121) & (knots <= 780)]
    nodes, gauss = leggauss(2)
    middle, half = (knots[:-1] + knots[1:]) / 2, np.diff(knots) / 2
    waves = (middle[:, None] + half[:, None] * nodes).ravel()
    weights = (half[:, None] * gauss).ravel()
    return waves, weights


def illumination(waves):
    """Declared synthetic chamber lamp, photons/(m² s vacuum-nm)."""
    flux = 1e18 * np.exp(-.5 * ((waves - 320) / 30) ** 2)
    flux += 1e17 * np.exp(-.5 * ((waves - 400) / 20) ** 2)
    return np.where((waves >= 280) & (waves <= 450), flux, 0.)


def validate_parameters(supplied):
    unknown = set(supplied) - set(COMMON)
    if unknown:
        raise ValueError("Unknown chamber parameters: " + ", ".join(sorted(unknown)))
    p = {**COMMON, **supplied}
    for name, value in p.items():
        carbon.real(value, name)
    if p["temperature_K"] != 298. or p["pressure_Pa"] != 100000.:
        raise ValueError("Pinned carbon/HCHO sources require exactly 298 K and 1 bar; AFGL extrapolation is prohibited")
    for name, bounds in {"height_m": (1., 1000.), "duration_s": (0., 600.),
                         "coupling_step_s": (.25, 60.), "eddy_diffusivity_m2_s": (0., 100.),
                         "chemistry_rtol": (1e-10, 1e-4), "spectral_max_segment_nm": (.1, 5.),
                         "illumination_scale": (0., 3.), "surface_albedo": (0., .9),
                         "solar_zenith_deg": (0., 80.)}.items():
        if not bounds[0] <= p[name] <= bounds[1]:
            raise ValueError(name + " exceeds chamber bounds")
    if type(p["cells"]) is not int or not 1 <= p["cells"] <= 32:
        raise ValueError("cells must be an integer in [1,32]")
    if type(p["n_streams"]) is not int or p["n_streams"] not in (2, 4, 8, 16):
        raise ValueError("n_streams must be 2,4,8 or16")
    if math.ceil(p["duration_s"] / p["coupling_step_s"]) > 240:
        raise ValueError("Too many chamber time steps")
    return p


def initial_state(parameters, mechanism):
    p = parameters
    edges = np.linspace(0, p["height_m"], p["cells"] + 1)
    air = np.full(p["cells"], p["pressure_Pa"] / (carbon.K_B * p["temperature_K"]))
    state = {name: np.full(p["cells"], TRACE_MIXTURE.get(name, 0.)) for name in mechanism.species}
    # Exact cell averages preserve the same HCHO column under layer refinement.
    k = 2 * np.pi / p["height_m"]
    mode = (np.cos(k * edges[:-1]) - np.cos(k * edges[1:])) / (k * np.diff(edges))
    state["HCHO"] *= 1 + .5 * mode
    if np.any(sum(state.values()) > .001 * air):
        raise ValueError("Trace inventory exceeds the fixed-bath approximation")
    state["N2"], state["O2"] = .79 * air, .21 * air
    return edges, air, state


def prepare_optics(parameters, waves):
    p = parameters
    temperatures = np.full(p["cells"], p["temperature_K"])
    # The inherited neutral spectra have narrower T domains. Their endpoint
    # use is explicit and retained in diagnostics; carbon/HCHO never clips.
    sigma, cross_diagnostics = photodata.cross_sections(waves, temperatures,
        temperature_policy="clip", return_diagnostics=True)
    yields, yield_diagnostics = photodata.quantum_yields(waves, temperatures,
        temperature_policy="clip", return_diagnostics=True)
    hcho_sigma, hcho_yields = hcho_tables_on_vacuum(waves)
    sigma["HCHO"] = np.broadcast_to(hcho_sigma, (p["cells"], len(waves))).copy()
    yields.update({name: np.broadcast_to(value, (p["cells"], len(waves))).copy()
                   for name, value in hcho_yields.items()})
    channels = {**photodata.PHOTOLYSIS_CHANNELS, **{name: "HCHO" for name in carbon.HCHO_CHANNELS}}
    return sigma, yields, channels, {"neutral_cross_sections": cross_diagnostics,
        "neutral_quantum_yields": yield_diagnostics,
        "carbon_temperature_clipping": [], "HCHO_temperature_K": 298., "HCHO_pressure_Pa": 100000.,
        "HCHO_table_domain_air_nm": [240, 360],
        "HCHO_table_domain_vacuum_nm": air_to_vacuum([240., 360.]).tolist(),
        "wavelength_conversion": "Peck–Reeder standard-air label to vacuum; this is not local chamber refraction",
        "HCHO_outside_domain": "Excluded/unrepresented; no claim of physical transparency",
        "spectral_density_units": "photons m-2 s-1 per vacuum nm; integrate with vacuum-nm weights"}


def emission_field(state, temperature, mechanism, waves, weights):
    lines = chemistry.emission_from_concentrations(state, temperature, mechanism=mechanism)
    output = np.zeros((len(temperature), len(waves)))
    missing = []
    for line in lines:
        wavelength = line["wavelength_nm"]
        if not waves[0] < wavelength < waves[-1]:
            missing.append(line["name"])
            continue
        upper = int(np.searchsorted(waves, wavelength))
        lower = upper - 1
        fraction = (1 / wavelength - 1 / waves[upper]) / (1 / waves[lower] - 1 / waves[upper])
        photons = np.asarray(line["photons_m3_s"])
        output[:, lower] += photons * fraction / weights[lower]
        output[:, upper] += photons * (1 - fraction) / weights[upper]
    return output, missing


def radiation_state(parameters, edges, air, state, mechanism, waves, weights, prepared):
    p = parameters
    sigma, yields, channels, _ = prepared
    absorption = sum(state[gas][:, None] * cross for gas, cross in sigma.items())
    scattering = air[:, None] * radiation.rayleigh_cross_section(waves, uv_policy="lambda4")[None, :]
    photons = illumination(waves) * p["illumination_scale"]
    energy = photons * radiation.PLANCK * radiation.LIGHT_SPEED / (waves * 1e-9)
    emission, missing = emission_field(state, np.full(p["cells"], 298.), mechanism, waves, weights)
    solved = batched.solve_column(z_edges_m=edges, wavelengths_nm=waves,
        solar_irradiance_W_m2_nm=energy, absorption_m_inv=absorption, scattering_m_inv=scattering,
        solar_zenith_deg=p["solar_zenith_deg"], phase="rayleigh", surface_albedo=p["surface_albedo"],
        emission_photons_m3_s_nm=emission, n_streams=p["n_streams"], direct_geometry="plane_parallel",
        max_layer_optical_depth=.2, max_subdivisions=64)
    actinic = solved["actinic_photon_flux_m2_s_nm"]
    rates = {name: np.sum(sigma[gas] * yields[name] * actinic * weights[None, :], axis=1)
             for name, gas in channels.items()}
    hcho_absorbed = np.sum(state["HCHO"][:, None] * sigma["HCHO"] * actinic * weights, axis=1)
    branches = {name: state["HCHO"] * rates[name] for name in carbon.HCHO_CHANNELS}
    incident = float(np.sum(energy * weights) * math.cos(math.radians(p["solar_zenith_deg"])))
    volume_input = float(np.sum(solved["budget"]["diffuse_volume_source_input"] * weights))
    closure = float(np.sum(solved["budget"]["plane_parallel_closure_error"] * weights))
    details = {
        "surface_direct_W_m2": float(solved["direct_down_flux_W_m2_nm"][0] @ weights),
        "surface_diffuse_W_m2": float(solved["diffuse_down_flux_W_m2_nm"][0] @ weights),
        "top_upward_W_m2": float(solved["up_flux_W_m2_nm"][-1] @ weights),
        "incident_horizontal_W_m2": incident,
        "radiation_closure_W_m2": closure,
        "radiation_closure_relative_residual": abs(closure) / max(incident, volume_input, 1e-30),
        "HCHO_absorbed_photons_m3_s": hcho_absorbed,
        "HCHO_branch_photons_m3_s": branches,
        "HCHO_branch_budget_overshoot": float(np.max(np.maximum(0., sum(branches.values()) - hcho_absorbed)
                                                      / np.maximum(hcho_absorbed, 1.))),
        "maximum_HCHO_vertical_optical_depth": float(np.max(np.sum(state["HCHO"][:, None] * sigma["HCHO"] * np.diff(edges)[:, None], axis=0))),
        "emission_lines_outside_spectral_domain": missing,
        "photolysis_rates_s1": rates,
    }
    return rates, details, solved


def run_chamber(supplied=None):
    p = validate_parameters({} if supplied is None else supplied)
    raw = carbon.build_mechanism()
    mechanism = chemistry.compile_mechanism(raw)
    edges, air, state = initial_state(p, mechanism)
    initial = {name: value.copy() for name, value in state.items()}
    initial_totals = chemistry.element_totals(state, mechanism)
    waves, weights = quadrature(p["spectral_max_segment_nm"])
    prepared = prepare_optics(p, waves)
    expected_channels = {r["photolysis_id"] for r in raw["reactions"] if r["kind"] == "photolysis"}
    if set(prepared[2]) != expected_channels:
        raise ValueError("A mechanism photolysis channel is missing or unbound")
    history, chemistry_diagnostics, transport_diagnostics = [], [], []
    photolysis_events = {name: np.zeros(p["cells"]) for name in expected_channels}
    elapsed = 0.
    while True:
        rates, detail, _ = radiation_state(p, edges, air, state, mechanism, waves, weights, prepared)
        history.append({"time_s": elapsed, "concentrations_m3": {name: value.copy() for name, value in state.items()},
                        "radiation": detail})
        if elapsed >= p["duration_s"] - 1e-12:
            break
        dt = min(p["coupling_step_s"], p["duration_s"] - elapsed)
        if p["eddy_diffusivity_m2_s"]:
            moved = dynamics.diffuse_column(state, edges, air, p["eddy_diffusivity_m2_s"], dt / 2)
            state = moved["concentrations_m3"]
            transport_diagnostics.append(moved["budgets"])
            rates, _, _ = radiation_state(p, edges, air, state, mechanism, waves, weights, prepared)
        advanced = chemistry.integrate_chemistry(state, np.full(p["cells"], 298.), rates, dt,
            mechanism=mechanism, temperature_policy="raise", rtol=p["chemistry_rtol"], air_number_density_m3=air)
        chemistry_diagnostics.append(advanced["diagnostics"])
        for name in expected_channels:
            photolysis_events[name] += advanced["integrated_photolysis_events_m3"][name]
        state = advanced["concentrations_m3"]
        if p["eddy_diffusivity_m2_s"]:
            moved = dynamics.diffuse_column(state, edges, air, p["eddy_diffusivity_m2_s"], dt / 2)
            state = moved["concentrations_m3"]
            transport_diagnostics.append(moved["budgets"])
        elapsed = min(elapsed + dt, p["duration_s"])
    final_totals = chemistry.element_totals(state, mechanism)
    widths = np.diff(edges)
    drift = {name: float((np.asarray(final_totals[name]) @ widths - np.asarray(value) @ widths)
                         / max(abs(np.asarray(value) @ widths), 1.)) for name, value in initial_totals.items()}
    return json_ready({"schema": SCHEMA, "parameters": p,
        "grid": {"z_edges_m": edges, "wavelengths_vacuum_nm": waves, "quadrature_weights_vacuum_nm": weights},
        "background_number_density_m3": air, "initial_concentrations_m3": initial, "concentrations_m3": state,
        "history": history, "relative_element_column_drift": drift,
        "chemistry_diagnostics": chemistry_diagnostics, "transport_diagnostics": transport_diagnostics,
        "integrated_photolysis_events_m3": photolysis_events,
        "optical_data_diagnostics": prepared[3], "species_count": len(mechanism.species),
        "reaction_count": len(mechanism.reactions), "evaluated_photolysis_channels": sorted(expected_channels),
        "mechanism_sha256": sha(encoded(raw)),
        "scope": "Prescribed 298 K / 1 bar chamber column; 31 species, 89 reactions, scalar scattering and closed diffusion",
        "time_integrator": "Two backward-Euler diffusion half steps; frozen-radiation BDF chemistry; first-order accuracy requires macro-step refinement",
        "standard_atmospheric_profile_used": False, "full_atmosphere_photochemistry_complete": False,
        "observational_validation": False})


def cases():
    return {**{f"time_dt{str(dt).replace('.', 'p')}": {"coupling_step_s": dt} for dt in (20., 10., 5., 2.5)},
            "dark": {"coupling_step_s": 5., "illumination_scale": 0.},
            "vertical_eight": {"cells": 8, "coupling_step_s": 2.5},
            "spectral_half": {"spectral_max_segment_nm": 1., "coupling_step_s": 2.5}}


def source_files():
    modules = [Path(__file__), Path(carbon.__file__), Path(carbon.predecessor.__file__), carbon.TABLE,
               Path(chemistry.__file__), Path(dynamics.__file__), Path(radiation.__file__),
               Path(photodata.__file__), Path(spectral.__file__), Path(batched.__file__)]
    modules += sorted(photodata.DATA.glob("*.json"))
    return {p.relative_to(ROOT).as_posix(): sha(p.read_bytes()) for p in modules}


def summary(plan, runs):
    if set(runs) != set(cases()):
        raise ValueError("All declared chamber cases are required")
    records = {}
    for name, run in runs.items():
        p = validate_parameters({**COMMON, **cases()[name]})
        if run["parameters"] != p or run["mechanism_sha256"] != plan["mechanism_sha256"]:
            raise ValueError("Chamber case identity differs")
        widths = np.diff(run["grid"]["z_edges_m"])
        columns = {gas: float(np.asarray(value) @ widths) for gas, value in run["concentrations_m3"].items()}
        fields = [v for values in run["concentrations_m3"].values() for v in values]
        if any(not math.isfinite(v) or v < 0 for v in fields):
            raise ValueError("Nonphysical chamber field")
        totals0 = chemistry.element_totals(run["initial_concentrations_m3"], carbon.build_mechanism())
        totals1 = chemistry.element_totals(run["concentrations_m3"], carbon.build_mechanism())
        drift = {element: float((np.asarray(totals1[element]) @ widths - np.asarray(values) @ widths)
                                / max(abs(np.asarray(values) @ widths), 1.)) for element, values in totals0.items()}
        if drift != run["relative_element_column_drift"]:
            raise ValueError("Stored element drift differs from the fields")
        records[name] = {"final_columns_m2": columns,
            "maximum_element_column_relative_drift": max(abs(v) for v in drift.values()),
            "maximum_transport_relative_budget_residual": max((abs(d["relative_residual"]) for step in run["transport_diagnostics"] for d in step.values()), default=0.),
            "maximum_radiation_closure_relative_residual": max(row["radiation"]["radiation_closure_relative_residual"] for row in run["history"]),
            "maximum_HCHO_photolysis_absorption_overshoot": max(row["radiation"]["HCHO_branch_budget_overshoot"] for row in run["history"]),
            "HCHO_optical_depth_initial": run["history"][0]["radiation"]["maximum_HCHO_vertical_optical_depth"],
            "HCHO_optical_depth_final": run["history"][-1]["radiation"]["maximum_HCHO_vertical_optical_depth"],
            "initial_HCHO_J_s1": {channel: run["history"][0]["radiation"]["photolysis_rates_s1"][channel] for channel in carbon.HCHO_CHANNELS},
            "final_HCHO_J_s1": {channel: run["history"][-1]["radiation"]["photolysis_rates_s1"][channel] for channel in carbon.HCHO_CHANNELS},
            "final_surface_direct_W_m2": run["history"][-1]["radiation"]["surface_direct_W_m2"],
            "final_surface_diffuse_W_m2": run["history"][-1]["radiation"]["surface_diffuse_W_m2"],
        }
    tracked = ("O3", "HCHO", "CO", "CH4", "CH3OH", "CH3OOH")
    names = [f"time_dt{str(dt).replace('.', 'p')}" for dt in (20., 10., 5., 2.5)]
    time_changes = {gas: [abs(records[a]["final_columns_m2"][gas] - records[b]["final_columns_m2"][gas])
                          / max(abs(records[b]["final_columns_m2"][gas]), 1.)
                          for a, b in zip(names, names[1:])] for gas in tracked}
    finest = records[names[-1]]["final_columns_m2"]
    controls = {name: {gas: (records[name]["final_columns_m2"][gas] - finest[gas]) / max(abs(finest[gas]), 1.)
                       for gas in tracked} for name in ("dark", "vertical_eight", "spectral_half")}
    checks = {key: all(row[key] <= bound for row in records.values()) for key, bound in CRITERIA.items()}
    checks["all_19_photolysis_channels_bound"] = all(len(run["evaluated_photolysis_channels"]) == 19
        and all(not step["photolysis_missing_assumed_zero"] for step in run["chemistry_diagnostics"]) for run in runs.values())
    checks["carbon_rates_never_temperature_clipped"] = all(not step["temperature_clipping"]
        for run in runs.values() for step in run["chemistry_diagnostics"])
    checks["HCHO_absorption_feedback_changes_during_illumination"] = abs(records[names[-1]]["HCHO_optical_depth_final"]
                                                                                 - records[names[-1]]["HCHO_optical_depth_initial"]) > 1e-8
    report = {"schema": SCHEMA, "plan_sha256": plan["plan_sha256"], "cases": records,
        "coupling_checks": checks, "coupling_checks_passed": all(checks.values()),
        "time_step_relative_changes": time_changes, "control_relative_changes_vs_dt2p5": controls,
        "species_count": 31, "reaction_count": 89, "photolysis_channels": 19,
        "laboratory_carbon_radiation_diffusion_coupling_implemented": True,
        "full_atmosphere_photochemistry_complete": False, "convergence_established": False,
        "observational_validation": False, "limitations": plan["limitations"]}
    report["report_sha256"] = sha(encoded(report))
    return report


def execute(directory):
    directory = Path(directory)
    if directory.exists() and any(directory.iterdir()):
        raise ValueError("Preserve evidence: use an empty chamber directory")
    mechanism = carbon.build_mechanism()
    plan = {"schema": SCHEMA, "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "source_files_sha256": source_files(), "common_parameters": COMMON, "cases": cases(), "criteria": CRITERIA,
        "initial_trace_concentrations_m3": TRACE_MIXTURE, "mechanism_sha256": sha(encoded(mechanism)),
        "runtime": {"python": platform.python_version(), "numpy": np.__version__, "scipy": scipy.__version__},
        "wavelength_sources": [AIR_INDEX_SOURCE, AIR_INDEX_IMPLEMENTATION_REFERENCE],
        "limitations": [
            "Exactly 298 K and 1 bar; a synthetic prescribed chamber. AFGL atmospheric profiles and hydrostatic/dynamical energy balance are not used.",
            "Pinned neutral spectra retain explicit endpoint-temperature approximations; every affected dataset is recorded. Carbon/HCHO sources never extrapolate.",
            "HCHO absorption/yields only 240–360 nm in standard-air coordinates; conversion does not supply missing outside-band data.",
            "CH3OH and CH3OOH remain terminal reservoirs; nitrate, general VOC, sulfur, halogen, aqueous and heterogeneous chemistry remain absent.",
            "Scalar plane-parallel Rayleigh scattering and prescribed albedo; no polarized/vector 3D transfer or MYSTIC benchmark.",
            "Frozen-radiation macro stepping requires refinement; four time levels plus single height/spectral controls are reported without claiming joint convergence.",
            "Synthetic initial composition and lamp spectrum are not observations and do not support a physical concave-Earth interpretation.",
        ]}
    plan["plan_sha256"] = sha(encoded(plan))
    write_new(directory / "plan.json", plan)
    write_new(directory / "mechanism.json", mechanism)
    runs = {}
    for name, parameters in cases().items():
        runs[name] = run_chamber(parameters)
        if source_files() != plan["source_files_sha256"]:
            raise ValueError("Sources changed during chamber campaign")
        write_new(directory / (name + ".json.gz"), runs[name])
    report = summary(plan, runs)
    write_new(directory / "report.json", report)
    write_new(directory / "manifest.json", {"files_sha256": {p.name: sha(p.read_bytes()) for p in sorted(directory.iterdir()) if p.is_file()}})
    return report


def verify(directory):
    from .independent_time_height_audit import strict_json, safe_path
    directory = Path(directory)
    def read(name):
        raw = safe_path(directory, name).read_bytes()
        return strict_json(gzip.decompress(raw) if name.endswith(".gz") else raw)
    manifest = read("manifest.json")
    expected = {"plan.json", "mechanism.json", "report.json", *(name + ".json.gz" for name in cases())}
    if set(manifest["files_sha256"]) != expected:
        raise ValueError("Chamber evidence inventory differs")
    for name, digest in manifest["files_sha256"].items():
        if sha(safe_path(directory, name).read_bytes()) != digest:
            raise ValueError("Chamber evidence bytes changed")
    plan = read("plan.json")
    if (plan["source_files_sha256"] != source_files() or plan["cases"] != cases()
            or plan["common_parameters"] != COMMON or plan["criteria"] != CRITERIA
            or plan["initial_trace_concentrations_m3"] != TRACE_MIXTURE
            or plan["plan_sha256"] != sha(encoded({k: v for k, v in plan.items() if k != "plan_sha256"}))
            or sha(encoded(read("mechanism.json"))) != plan["mechanism_sha256"]):
        raise ValueError("Frozen chamber plan or sources differ")
    report = summary(plan, {name: read(name + ".json.gz") for name in cases()})
    if report != read("report.json"):
        raise ValueError("Chamber report differs from archived fields")
    return {"schema": SCHEMA, "verification_passed": True, "new_production_solver_calls": 0,
            "coupling_checks_passed": report["coupling_checks_passed"], "report_sha256": report["report_sha256"]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("run", "verify"))
    parser.add_argument("--directory", required=True, type=Path)
    args = parser.parse_args(argv)
    result = execute(args.directory) if args.command == "run" else verify(args.directory)
    print(json.dumps(result, indent=2))
    return 0 if result["coupling_checks_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
