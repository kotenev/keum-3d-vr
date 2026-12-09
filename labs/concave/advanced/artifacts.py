"""Validate stored atmospheric evidence without rerunning or relabelling it.

Internal integrity is distinct from agreement with the current checkout. Callers
which publish, export, or resume a current run must supply ``expected_binding``.
An absent components/refinement block is allowed in a partial gallery; a present
block must be complete for its declared schema. These checks are not a claim of
observational accuracy or of numerical convergence.
"""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
import re
from statistics import median

from .settings import Experiment, PRESETS, SCHEMA

GALLERY_SCHEMA = "keum.atmosphere-gallery.v2"
DISORT_PATH = Path(__file__).with_name("validation") / "disort-comparison.json"
# This is the archived PythonicDISORT 1.9 comparison, not a result rerun for
# whichever checkout is currently importing it. A new reference needs versioning.
DISORT_SHA256 = "aee73921a194b3e508e279fa28b4d62500a58cfe525125d8e80fb2bb981a0eb7"
_SHA = re.compile(r"[a-f0-9]{64}\Z")
_METRICS = {"surface_direct_W_m2", "surface_diffuse_W_m2", "O3_column_m2", "O1D_column_m2", "red_6300_R"}


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _object(value, path, *, nonempty=False):
    _require(isinstance(value, dict) and (bool(value) or not nonempty), f"{path} must be a JSON object" + (" with data" if nonempty else ""))
    return value


def _number(value, path, *, nonnegative=False):
    _require(not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value), f"{path} must be finite")
    _require(not nonnegative or value >= 0, f"{path} must be nonnegative")
    return value


def _finite_tree(value, path="artifact"):
    if isinstance(value, float):
        _number(value, path)
    elif isinstance(value, dict):
        for key, item in value.items():
            _finite_tree(item, f"{path}.{key}")
    elif isinstance(value, list):
        for item in value:
            _finite_tree(item, path + "[]")


def _vector(value, size, path, *, nonnegative=False):
    _require(isinstance(value, list) and len(value) == size, f"{path} has an inconsistent shape")
    for item in value:
        _number(item, path, nonnegative=nonnegative)
    return value


def _grid(value, path, *, minimum=2, maximum=6000):
    _require(isinstance(value, list) and minimum <= len(value) <= maximum, f"{path} has an invalid size")
    _vector(value, len(value), path)
    _require(all(a < b for a, b in zip(value, value[1:])), f"{path} must be strictly increasing")
    return value


def _matrix(value, rows, columns, path, *, nonnegative=True):
    _require(isinstance(value, list) and len(value) == rows, f"{path} has an inconsistent shape")
    for row in value:
        _vector(row, columns, path, nonnegative=nonnegative)
    return value


def _close(actual, expected, path):
    _number(actual, path)
    _require(math.isclose(actual, expected, rel_tol=1e-10, abs_tol=1e-12), f"{path} is inconsistent with its underlying data")


def validate_binding(value, *, expected_binding=None):
    """Check the complete file manifest and its digest, optionally against checkout."""
    _object(value, "source_binding")
    if expected_binding is not None:
        _require(value == expected_binding, "Artifact does not match the current implementation/data/viewer source binding")
    digest, files = value.get("sha256"), value.get("files_sha256")
    _require(isinstance(digest, str) and _SHA.fullmatch(digest), "source_binding.sha256 is invalid")
    _object(files, "source_binding.files_sha256", nonempty=True)
    for name, file_hash in files.items():
        _require(isinstance(name, str) and bool(name) and not name.startswith("/") and ".." not in name.split("/"), "source_binding contains an invalid relative path")
        _require(isinstance(file_hash, str) and _SHA.fullmatch(file_hash), "source_binding contains an invalid file hash")
    calculated = hashlib.sha256(json.dumps(files, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    _require(digest == calculated, "source_binding digest does not match files_sha256")
    return value


def _parameters(value):
    _object(value, "parameters")
    for name in ("case", "geometry", "solar_elevation_deg", "cloud_liquid_water_g_m3", "aerosol_optical_depth_550", "duration_s", "n_streams", "coupling_step_s", "uv_step_nm", "visible_step_nm"):
        _require(name in value, f"parameters.{name} is missing")
    _require(isinstance(value["case"], str) and value["case"] in PRESETS, "parameters.case is unknown")
    for name in ("geometry", "direct_geometry", "temperature_policy"):
        if name in value:
            _require(isinstance(value[name], str), f"parameters.{name} must be a string")
    return Experiment.from_dict(value).to_dict()


def validate_experiment(result, *, expected_binding=None, expected_case=None, expected_parameters=None):
    """Return the unchanged, validated completed v2 experiment (or raise ValueError)."""
    _object(result, "experiment")
    _require(result.get("schema") == SCHEMA and result.get("status") == "completed", "Only completed atmosphere-experiment.v2 results can be used")
    _finite_tree(result)
    parameters = _parameters(result.get("parameters"))
    if expected_case is not None:
        _require(parameters["case"] == expected_case, "Gallery/checkpoint case does not match parameters.case")
    if expected_parameters is not None:
        _require(parameters == Experiment.from_dict(expected_parameters).to_dict(), "Checkpoint parameters do not match the requested experiment")
    validate_binding(result.get("source_binding"), expected_binding=expected_binding)
    diagnostics = _object(result.get("diagnostics"), "diagnostics")
    _require(diagnostics.get("source_unchanged_during_run") is True, "Experiment sources changed during calculation")
    drift = _object(diagnostics.get("relative_element_column_drift"), "diagnostics.relative_element_column_drift", nonempty=True)
    for item in drift.values():
        _number(item, "relative_element_column_drift")
    _number(diagnostics.get("charge_column_change_m2"), "charge_column_change_m2")
    grid = _object(result.get("grid"), "grid")
    wavelengths = _grid(grid.get("wavelengths_nm"), "grid.wavelengths_nm")
    edges = _grid(grid.get("z_edges_m"), "grid.z_edges_m", maximum=1000)
    nz, nw = len(edges) - 1, len(wavelengths)
    adaptive = diagnostics.get("solar", {}).get("source_adaptive_grid")
    if parameters.get("spectral_grid_policy", "legacy") == "source_adaptive":
        _object(adaptive, "source_adaptive_grid", nonempty=True)
        _require(type(adaptive.get("point_count")) is int and adaptive["point_count"] == nw,
                 "Adaptive source point count differs from the used transport grid")
        _close(adaptive.get("relative_tolerance"), parameters["source_relative_tolerance"],
               "adaptive source tolerance")
        _require(isinstance(adaptive.get("source_file_sha256"), str)
                 and _SHA.fullmatch(adaptive["source_file_sha256"])
                 and adaptive.get("source_file_sha256") == result["source_binding"]["files_sha256"].get(
            "labs/concave/advanced/data/solar_reference.json"), "Adaptive solar source hash differs")
        _require(adaptive.get("all_source_band_bounds_passed") is True
                 and adaptive.get("atmospheric_convergence_established") is False
                 and adaptive.get("one_sided_physics_boundaries") is True,
                 "Adaptive source evidence cannot certify atmospheric convergence")
        boundaries = (120.5, 181., 200., 240., 280., 300., 340., 400.)
        bands = adaptive.get("bands")
        _require(isinstance(bands, list) and len(bands) == len(boundaries)-1,
                 "Adaptive source bands are incomplete")
        for i, band in enumerate(bands):
            _object(band, "adaptive source band")
            _require(band.get("interval_nm") == list(boundaries[i:i+2]), "Adaptive source band differs")
            energy = _number(band.get("reference_energy_W_m2"), "source energy", nonnegative=True)
            error = _number(band.get("error_upper_bound_W_m2"), "source error", nonnegative=True)
            relative = _number(band.get("relative_error_upper_bound"), "relative source error", nonnegative=True)
            _require(error <= parameters["source_relative_tolerance"]*energy
                     + 64*2.220446049250313e-16*max(energy, 1e-300), "Adaptive source bound was not met")
            _close(relative, error/energy if energy else 0., "relative source error")
    else:
        _require(adaptive is None, "Legacy parameters cannot carry adaptive source evidence")
    _close(edges[0], parameters["surface_altitude_m"], "grid surface altitude")
    centres = _vector(grid.get("z_centres_m"), nz, "grid.z_centres_m")
    _require(all(a < c < b for a, c, b in zip(edges, centres, edges[1:])), "Layer centres must lie inside their edges")
    radiation = _object(result.get("radiation"), "radiation")
    for key in ("direct_down_flux_W_m2_nm", "diffuse_down_flux_W_m2_nm"):
        _matrix(radiation.get(key), nz + 1, nw, "radiation." + key)
    for key in ("down_flux_W_m2_nm", "up_flux_W_m2_nm", "diffuse_up_flux_W_m2_nm", "direct_up_flux_W_m2_nm"):
        if key in radiation:
            _matrix(radiation[key], nz + 1, nw, "radiation." + key)
    for key in ("actinic_photon_flux_m2_s_nm", "direct_actinic_photon_flux_m2_s_nm", "absorbed_W_m2_nm", "direct_absorbed_W_m2_nm", "diffuse_absorbed_W_m2_nm"):
        if key in radiation:
            _matrix(radiation[key], nz, nw, "radiation." + key)
    for name, expected in (("wavelengths_nm", wavelengths), ("z_edges_m", edges)):
        if name in radiation:
            _require(radiation[name] == expected, "Radiation and experiment grids disagree")
    _object(radiation.get("budget"), "radiation.budget")
    convergence = _object(radiation.get("convergence"), "radiation.convergence")
    _require(convergence.get("n_streams") == parameters["n_streams"], "Angular diagnostics disagree with parameters")
    for key in ("quadrature_phase_normalization_correction", "maximum_sub_layer_optical_depth"):
        _vector(convergence.get(key), nw, "radiation.convergence." + key)
    for field in ("initial_concentrations_m3", "concentrations_m3", "photolysis_rates_s1"):
        for name, values in _object(result.get(field), field, nonempty=True).items():
            _vector(values, nz, field + "." + name, nonnegative=True)
    _require(set(result["initial_concentrations_m3"]) == set(result["concentrations_m3"]), "Initial and final chemical species disagree")
    history = result.get("history")
    _require(isinstance(history, list) and 1 <= len(history) <= 1000, "Experiment history is missing or too large")
    config = Experiment.from_dict(parameters)
    previous = -math.inf
    for frame in history:
        _object(frame, "history frame")
        for name in ("time_s", "solar_elevation_deg", "surface_direct_W_m2", "surface_diffuse_W_m2", "diffuse_balance_relative_error"):
            _number(frame.get(name), "history." + name)
        _require(0 <= frame["time_s"] <= config.duration_s, "Experiment history time is outside the declared duration")
        _require(frame["time_s"] > previous, "Experiment history times must be strictly increasing")
        _require(math.isclose(frame["solar_elevation_deg"], config.elevation_at(frame["time_s"]),
                              rel_tol=1e-10, abs_tol=1e-9), "History solar elevation disagrees with the declared trajectory")
        previous = frame["time_s"]
        for number in _object(frame.get("species_columns_m2"), "history.species_columns_m2", nonempty=True).values():
            _number(number, "history species column", nonnegative=True)
        for line in _object(frame.get("emission_lines"), "history.emission_lines").values():
            _object(line, "history emission line")
            _number(line.get("vertical_R"), "history emission vertical_R", nonnegative=True)
    _require(math.isclose(history[0]["time_s"], 0, abs_tol=1e-9), "Completed history must start at time zero")
    _require(math.isclose(history[-1]["time_s"], config.duration_s, rel_tol=1e-10, abs_tol=1e-9),
             "Completed history must reach the declared duration")
    mode = parameters["upper_boundary_screen"]
    if mode != "none" or "upper_boundary" in result or "external_direct_screen" in radiation:
        upper = _object(result.get("upper_boundary"), "upper_boundary")
        _require(upper.get("mode") == mode and upper.get("enabled") is (mode != "none"),
                 "Upper-boundary diagnostics disagree with parameters")
        used = _object(radiation.get("external_direct_screen"), "radiation.external_direct_screen")
        _require(used.get("enabled") is (mode != "none"), "Radiation external screen disagrees with parameters")
        used_transmission = _vector(used.get("top_boundary_transmittance"), nw,
                                    "used external transmission", nonnegative=True)
        _require(all(v <= 1 for v in used_transmission), "Used external transmission exceeds one")
        if mode != "none":
            _object(upper.get("diagnostics"), "upper_boundary.diagnostics", nonempty=True)
            boundary = _object(upper.get("final_boundary"), "upper_boundary.final_boundary")
            _require(boundary.get("wavelengths_nm") == wavelengths, "External screen wavelength grid differs")
            _close(boundary.get("boundary_altitude_m"), edges[-1], "external boundary altitude")
            _close(boundary.get("solar_zenith_deg"), 90-history[-1]["solar_elevation_deg"], "external solar zenith")
            _vector(boundary.get("optical_depth"), nw, "external optical depth", nonnegative=True)
            transmission = _vector(boundary.get("transmittance"), nw, "external transmittance", nonnegative=True)
            _require(all(v <= 1 for v in transmission) and type(boundary.get("shadowed")) is bool,
                     "External transmission or geometric shadow is invalid")
            for tau, transmitted in zip(boundary["optical_depth"], transmission):
                _close(transmitted, 0 if boundary["shadowed"] else math.exp(-tau), "external Beer-Lambert transmission")
            for observed, expected in zip(used_transmission, transmission):
                _close(observed, expected, "used external transmission")
        else:
            _require(upper.get("diagnostics") is None and upper.get("final_boundary") is None,
                     "Disabled external screen has active upper-boundary evidence")
            for observed in used_transmission:
                _close(observed, 1, "disabled external transmission")
    display = _object(result.get("display"), "display")
    _vector(display.get("srgb"), 3, "display.srgb", nonnegative=True)
    _require(all(v <= 1 for v in display["srgb"]), "display.srgb must be in [0, 1]")
    _require("warnings" not in result or (isinstance(result["warnings"], list) and all(isinstance(v, str) for v in result["warnings"])), "warnings must be a list of strings")
    return result


def validate_components(value, *, expected_binding=None):
    _object(value, "components")
    _require(value.get("schema") == "keum.atmosphere-components.v1", "Expected atmosphere-components.v1")
    _finite_tree(value, "components")
    validate_binding(value.get("source_binding"), expected_binding=expected_binding)
    # Legacy v1 packs record a binding but have no unchanged/status field. Do not
    # invent missing provenance, or allow an explicitly failed flag to pass.
    for key in ("source_unchanged_during_run", "source_unchanged_during_calculation"):
        if key in value:
            _require(value[key] is True, "Component sources changed during calculation")
    if "status" in value:
        _require(value["status"] == "completed", "Component calculation is not completed")
    cloud = _object(value.get("clouds"), "components.clouds")
    x = _grid(cloud.get("x_m"), "clouds.x_m", minimum=1)
    z = _grid(cloud.get("z_m"), "clouds.z_m", minimum=1)
    nx, nz = len(x), len(z)
    _require(nx * nz <= 100000 and cloud.get("array_order") == "[z][x]", "Invalid cloud grid or array order")
    frames = cloud.get("frames")
    _require(isinstance(frames, list) and 1 <= len(frames) <= 200, "Invalid cloud frames")
    previous = -math.inf
    for frame in frames:
        _object(frame, "cloud frame")
        time = _number(frame.get("time_s"), "cloud frame time", nonnegative=True)
        _require(time > previous, "Cloud frame times must increase")
        previous = time
        _matrix(frame.get("water_slice_kg_m3"), nz, nx, "cloud water")
        transmission = _matrix(frame.get("direct_transmission"), nz, nx, "cloud transmission")
        _require(all(v <= 1 for row in transmission for v in row), "Cloud transmission must be in [0, 1]")
    ray = _object(value.get("refraction"), "components.refraction")
    distance = ray.get("distance_m")
    _require(isinstance(distance, list) and 2 <= len(distance) <= 100000, "Invalid refraction path")
    for key in ("distance_m", "height_m", "straight_height_m"):
        _vector(ray.get(key), len(distance), "refraction." + key)
    ion = _object(value.get("ionosphere"), "components.ionosphere")
    heights = _grid(ion.get("z_m"), "ionosphere.z_m")
    _vector(_object(ion.get("concentrations_m3"), "ionosphere.concentrations_m3").get("e"), len(heights), "ionosphere electrons", nonnegative=True)
    mc = _object(value.get("monte_carlo"), "components.monte_carlo")
    mx = _grid(mc.get("x_m"), "monte_carlo.x_m", minimum=1)
    mz = _grid(mc.get("z_m"), "monte_carlo.z_m", minimum=1)
    nx, nz = len(mx), len(mz)
    _require(nx * nz <= 100000 and mc.get("array_order") == "[z][x]", "Invalid Monte Carlo grid or array order")
    flux = _matrix(mc.get("actinic_xz_photons_m2_s_nm"), nz, nx, "Monte Carlo actinic field")
    error = _matrix(mc.get("standard_error_xz"), nz, nx, "Monte Carlo standard error")
    relative = _matrix(mc.get("relative_standard_error_xz"), nz, nx, "Monte Carlo relative standard error")
    mask = mc.get("sampled_mask_xz")
    _require(isinstance(mask, list) and len(mask) == nz and all(isinstance(row, list) and len(row) == nx and all(isinstance(v, bool) for v in row) for row in mask), "Monte Carlo sampled mask has an inconsistent shape/type")
    sampled_errors = []
    for j in range(nz):
        for i in range(nx):
            _require(mask[j][i] == (flux[j][i] > 0), "Monte Carlo sampled mask disagrees with track-length estimates")
            if mask[j][i]:
                _close(relative[j][i], error[j][i] / flux[j][i], "Monte Carlo relative standard error")
                sampled_errors.append(relative[j][i])
            else:
                _require(error[j][i] == relative[j][i] == 0, "Unvisited cells must retain the recorded zero sample estimates")
    summary = _object(mc.get("summary"), "Monte Carlo summary")
    packets = summary.get("n_packets")
    _require(type(packets) is int and packets > 0, "Monte Carlo packet count must be a positive integer")
    _require(type(summary.get("unvisited_voxels")) is int and summary["unvisited_voxels"] == nx * nz - len(sampled_errors), "Monte Carlo unvisited count disagrees with sampled mask")
    _close(summary.get("sampled_voxel_fraction"), len(sampled_errors) / (nx * nz), "Monte Carlo sampled fraction")
    if sampled_errors:
        _close(summary.get("median_relative_standard_error_sampled"), median(sampled_errors), "Monte Carlo median relative standard error")
    else:
        _require(summary.get("median_relative_standard_error_sampled") is None, "No sampled cells: median relative error must be unavailable")
    return value


def validate_refinement(value, *, expected_binding=None):
    _object(value, "refinement")
    _require(value.get("schema") == "keum.atmosphere-refinement.v1", "Expected atmosphere-refinement.v1")
    _finite_tree(value, "refinement")
    validate_binding(value.get("source_binding"), expected_binding=expected_binding)
    _require(value.get("source_unchanged_during_study") is True, "Refinement sources changed during study")
    runs = _object(value.get("runs"), "refinement.runs")
    variants = {"baseline": {}, "time_step_half": {"coupling_step_s": .5}, "spectral_step_half": {"uv_step_nm": .5, "visible_step_nm": .5}, "angular_double": {"n_streams": 2}, "vertical_double": {"vertical_refinement": 2}}
    _require(set(runs) == set(variants), "Refinement v1 requires baseline and all four independent refinements")
    base = _parameters(_object(runs["baseline"], "baseline").get("parameters"))
    for name, run in runs.items():
        _object(run, "refinement run")
        parameters = _parameters(run.get("parameters"))
        expected = {**base, **{key: base[key] * factor for key, factor in variants[name].items()}}
        _require(parameters == expected, "Refinement label does not match its independently varied parameters: " + name)
        _require(run.get("source_unchanged_during_run") is True, "Refinement run sources changed")
        for key in ("wall_seconds", "maximum_atom_relative_drift"):
            _number(run.get(key), "refinement." + key, nonnegative=True)
        _number(run.get("diffuse_relative_balance_error"), "refinement diffuse balance")
        for key in ("metrics", "relative_change_from_baseline"):
            _require(set(_object(run.get(key), "refinement." + key)) == _METRICS, "Refinement metrics are incomplete")
            for item in run[key].values():
                _number(item, "refinement." + key, nonnegative=key == "metrics")
    reference = runs["baseline"]["metrics"]
    for run in runs.values():
        for name, metric in run["metrics"].items():
            expected = (metric - reference[name]) / max(abs(metric), abs(reference[name]), 1e-30)
            _close(run["relative_change_from_baseline"][name], expected, "Refinement relative change")
    return value


def validate_disort(value):
    """Accept only the specific archived comparison, not an arbitrary passed flag."""
    def equal(left, right):
        # JSON numbers may be reserialized as 1 instead of 1.0, but true must
        # never impersonate a numeric 1 (Python's ordinary dict equality does).
        if isinstance(left, bool) or isinstance(right, bool):
            return type(left) is type(right) and left == right
        if isinstance(left, dict) and isinstance(right, dict):
            return left.keys() == right.keys() and all(equal(left[k], right[k]) for k in left)
        if isinstance(left, list) and isinstance(right, list):
            return len(left) == len(right) and all(equal(a, b) for a, b in zip(left, right))
        return left == right
    raw = DISORT_PATH.read_bytes()
    _require(hashlib.sha256(raw).hexdigest() == DISORT_SHA256, "Archived DISORT evidence changed; version the replacement explicitly")
    _require(equal(value, json.loads(raw)), "DISORT report does not match the archived PythonicDISORT 1.9 evidence")
    return value


def validate_gallery(value, *, expected_binding=None):
    _object(value, "gallery")
    if value.get("schema") == SCHEMA:
        validate_experiment(value, expected_binding=expected_binding)
        return {"schema": GALLERY_SCHEMA, "results": {value["parameters"]["case"]: value}}
    _require(value.get("schema") == GALLERY_SCHEMA, "Expected atmosphere-gallery.v2")
    results = _object(value.get("results"), "gallery.results", nonempty=True)
    _require(len(results) <= 30, "A gallery can contain at most 30 experiments")
    binding = expected_binding
    for case, result in results.items():
        validate_experiment(result, expected_binding=binding, expected_case=case)
        if binding is None:
            binding = result["source_binding"]
    if "components" in value:
        validate_components(value["components"], expected_binding=binding)
    if "validation" in value:
        validation = _object(value["validation"], "gallery.validation")
        if "coupled" in validation:
            validate_refinement(validation["coupled"], expected_binding=binding)
        if "disort" in validation:
            validate_disort(validation["disort"])
    return value
