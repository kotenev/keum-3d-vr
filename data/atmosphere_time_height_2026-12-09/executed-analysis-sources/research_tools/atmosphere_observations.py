"""Validate observation metadata and describe spectral differences, without fitting.

This module deliberately never establishes empirical validation.  It has no
solver imports, makes no network requests and does not change model parameters.
See mkdocs/models/atmosphere-observations.md for the measurement protocol.
"""

from __future__ import annotations

import argparse
from bisect import bisect_left
from datetime import datetime
import hashlib
import json
import math
from pathlib import Path, PurePosixPath
import re
import sys
from typing import Any


OBSERVATION_SCHEMA = "keum.atmosphere-observation.v1"
COMPARISON_SCHEMA = "keum.atmosphere-observation-comparison.v1"
IRRADIANCE_UNITS = "W m-2 nm-1"
RADIANCE_UNITS = "W m-2 sr-1 nm-1"
FLUX_KEYS = {
    "total_down": "down_flux_W_m2_nm",
    "direct_down": "direct_down_flux_W_m2_nm",
    "diffuse_down": "diffuse_down_flux_W_m2_nm",
}
ANGULAR_RESPONSES = {
    "total_down": "hemisphere",
    "direct_down": "solar_beam",
    "diffuse_down": "hemisphere_without_solar_beam",
}
# All are required, but a missing measurement can be represented honestly by
# null plus an entry in conditions_unavailable.  No default model value is used.
CONDITION_BOUNDS = {
    "surface_altitude_m": (None, None),
    "solar_elevation_deg": (-90, 90),
    "aerosol_optical_depth_550": (0, None),
    "aerosol_angstrom": (None, None),
    "aerosol_single_scattering_albedo": (0, 1),
    "aerosol_asymmetry": (-1, 1),
    "cloud_liquid_water_g_m3": (0, None),
    "cloud_base_m": (None, None),
    "cloud_thickness_m": (0, None),
    "droplet_radius_um": (0, None),
    "surface_albedo": (0, 1),
    "solar_scale": (0, None),
}
SHA256 = re.compile(r"[0-9a-f]{64}\Z")


class ValidationError(ValueError):
    """The input is malformed or the requested comparison is incompatible."""


def _object(value: Any, path: str, keys: set[str] | None = None) -> dict:
    if not isinstance(value, dict):
        raise ValidationError(f"{path}: expected an object")
    if keys is not None and set(value) != keys:
        missing, extra = sorted(keys - set(value)), sorted(set(value) - keys)
        raise ValidationError(f"{path}: missing keys {missing}; unexpected keys {extra}")
    return value


def _text(value: Any, path: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValidationError(f"{path}: expected a nonempty string")
    return value


def _choice(value: Any, choices: set[str], path: str) -> str:
    if not isinstance(value, str) or value not in choices:
        raise ValidationError(f"{path}: expected one of {sorted(choices)}")
    return value


def _number(value: Any, path: str, low: float | None = None,
            high: float | None = None, positive: bool = False) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValidationError(f"{path}: expected a finite number, not a boolean")
    try:
        finite = math.isfinite(value)
    except OverflowError:
        finite = False
    if not finite:
        raise ValidationError(f"{path}: expected a finite number")
    if (low is not None and value < low) or (high is not None and value > high):
        raise ValidationError(f"{path}: outside [{low}, {high}]")
    if positive and value <= 0:
        raise ValidationError(f"{path}: must be positive")
    return float(value)


def _array(value: Any, path: str, *, length: int | None = None,
           positive: bool = False, low: float | None = None) -> list[float]:
    if not isinstance(value, list) or not value:
        raise ValidationError(f"{path}: expected a nonempty numeric array")
    if length is not None and len(value) != length:
        raise ValidationError(f"{path}: expected {length} values, got {len(value)}")
    return [_number(v, f"{path}[{i}]", low=low, positive=positive)
            for i, v in enumerate(value)]


def _grid(value: Any, path: str, *, positive: bool = True) -> list[float]:
    result = _array(value, path, positive=positive)
    if len(result) < 2 or any(b <= a for a, b in zip(result, result[1:])):
        raise ValidationError(f"{path}: at least two strictly increasing values required")
    return result


def _null_reason(value: Any, reason: Any, path: str) -> None:
    if value is None:
        _text(reason, f"{path}.unavailable_reason")
    elif reason is not None:
        raise ValidationError(f"{path}: unavailable reason must be null when value exists")


def _timestamp(value: Any, path: str) -> datetime:
    _text(value, path)
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValidationError(f"{path}: invalid ISO 8601 timestamp") from exc
    if parsed.utcoffset() is None:
        raise ValidationError(f"{path}: a timezone offset is required")
    return parsed


def canonical_sha256(value: Any) -> str:
    try:
        payload = json.dumps(value, sort_keys=True, separators=(",", ":"),
                             ensure_ascii=True, allow_nan=False).encode("utf-8")
    except (ValueError, TypeError, OverflowError) as exc:
        raise ValidationError("value cannot be represented as finite JSON") from exc
    return hashlib.sha256(payload).hexdigest()


def _no_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict:
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValidationError(f"duplicate JSON key: {key}")
        value[key] = item
    return value


def read_json(path: Path) -> tuple[dict, str]:
    raw = path.read_bytes()
    try:
        value = json.loads(raw, object_pairs_hook=_no_duplicate_keys,
                           parse_constant=lambda x: (_ for _ in ()).throw(
                               ValidationError(f"nonfinite JSON constant: {x}")))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValidationError(f"{path}: invalid JSON: {exc}") from exc
    return _object(value, str(path)), hashlib.sha256(raw).hexdigest()


def validate_observation(value: Any) -> dict:
    """Validate the documented closed schema; return a summary, not an endorsement."""
    obs = _object(value, "observation", {
        "schema", "id", "quantity", "spectrum", "geometry", "conditions",
        "conditions_unavailable", "time", "provenance", "uncertainty",
    })
    if obs["schema"] != OBSERVATION_SCHEMA:
        raise ValidationError(f"schema: expected {OBSERVATION_SCHEMA}")
    _text(obs["id"], "id")
    quantity = _object(obs["quantity"], "quantity", {"kind", "units", "component"})
    kind = _choice(quantity["kind"], {"spectral_irradiance", "spectral_radiance"},
                   "quantity.kind")
    units = IRRADIANCE_UNITS if kind == "spectral_irradiance" else RADIANCE_UNITS
    if quantity["units"] != units:
        raise ValidationError(f"quantity.units: {kind} requires exactly {units!r}")
    _choice(quantity["component"], set(FLUX_KEYS), "quantity.component")
    spectrum = _object(obs["spectrum"], "spectrum", {
        "wavelength_units", "wavelengths", "values", "sampling",
        "bandwidth_fwhm_nm", "instrument_line_shape", "resolution_note",
    })
    if spectrum["wavelength_units"] != "nm":
        raise ValidationError("spectrum.wavelength_units: only explicit nm is supported")
    x = _grid(spectrum["wavelengths"], "spectrum.wavelengths")
    y = _array(spectrum["values"], "spectrum.values", length=len(x))
    _choice(spectrum["sampling"], {"point", "band_average"}, "spectrum.sampling")
    if spectrum["bandwidth_fwhm_nm"] is not None:
        _number(spectrum["bandwidth_fwhm_nm"], "spectrum.bandwidth_fwhm_nm", positive=True)
    if spectrum["instrument_line_shape"] is not None:
        _text(spectrum["instrument_line_shape"], "spectrum.instrument_line_shape")
    _text(spectrum["resolution_note"], "spectrum.resolution_note")
    geometry = _object(obs["geometry"], "geometry", {
        "measurement_plane", "direction", "angular_response", "notes",
        "model_geometry", "model_geometry_unavailable_reason",
    })
    _choice(geometry["measurement_plane"], {"horizontal", "sun_normal", "view_direction"},
            "geometry.measurement_plane")
    _choice(geometry["direction"], {"downwelling", "upwelling"}, "geometry.direction")
    _choice(geometry["angular_response"], set(ANGULAR_RESPONSES.values()) |
            {"directional", "unknown"}, "geometry.angular_response")
    _text(geometry["notes"], "geometry.notes")
    _null_reason(geometry["model_geometry"], geometry["model_geometry_unavailable_reason"],
                 "geometry.model_geometry")
    if geometry["model_geometry"] is not None:
        _choice(geometry["model_geometry"], {"exterior", "inversion"}, "geometry.model_geometry")
    conditions = _object(obs["conditions"], "conditions", set(CONDITION_BOUNDS))
    missing = {key for key, val in conditions.items() if val is None}
    reasons = _object(obs["conditions_unavailable"], "conditions_unavailable", missing)
    for key, val in conditions.items():
        if val is None:
            _text(reasons[key], f"conditions_unavailable.{key}")
        else:
            _number(val, f"conditions.{key}", *CONDITION_BOUNDS[key])
    time = _object(obs["time"], "time", {"start_utc", "end_utc", "sampling", "unavailable_reason"})
    _choice(time["sampling"], {"instantaneous", "interval_average", "unknown"}, "time.sampling")
    if time["start_utc"] is None or time["end_utc"] is None:
        if time["start_utc"] is not None or time["end_utc"] is not None:
            raise ValidationError("time: both timestamps must be present or both null")
        _text(time["unavailable_reason"], "time.unavailable_reason")
    else:
        start = _timestamp(time["start_utc"], "time.start_utc")
        end = _timestamp(time["end_utc"], "time.end_utc")
        if end < start or (time["sampling"] == "instantaneous" and end != start):
            raise ValidationError("time: end precedes start or instantaneous timestamps differ")
        if time["sampling"] == "interval_average" and start == end:
            raise ValidationError("time: interval_average requires a positive time interval")
        if time["unavailable_reason"] is not None:
            raise ValidationError("time.unavailable_reason: must be null with timestamps")
    provenance = _object(obs["provenance"], "provenance", {
        "kind", "source_uri", "citation", "instrument", "calibration", "processing",
        "independent_of_model", "raw_data_sha256", "raw_data_unavailable_reason",
    })
    _choice(provenance["kind"], {"measurement", "synthetic"}, "provenance.kind")
    for key in ("source_uri", "citation", "instrument", "calibration", "processing"):
        _text(provenance[key], f"provenance.{key}")
    if not isinstance(provenance["independent_of_model"], bool):
        raise ValidationError("provenance.independent_of_model: expected a boolean")
    if provenance["kind"] == "synthetic" and provenance["independent_of_model"]:
        raise ValidationError("synthetic fixtures cannot declare independent_of_model=true")
    _null_reason(provenance["raw_data_sha256"], provenance["raw_data_unavailable_reason"],
                 "provenance.raw_data_sha256")
    raw_digest = provenance["raw_data_sha256"]
    if raw_digest is not None and (not isinstance(raw_digest, str) or not SHA256.fullmatch(raw_digest)):
        raise ValidationError("provenance.raw_data_sha256: expected lowercase SHA-256")
    uncertainty = _object(obs["uncertainty"], "uncertainty", {
        "kind", "units", "values", "coverage_factor", "spectral_correlation", "notes",
    })
    u_kind = _choice(uncertainty["kind"], {"standard", "expanded", "not_available"},
                     "uncertainty.kind")
    if uncertainty["units"] != units:
        raise ValidationError("uncertainty.units: must match quantity.units")
    _choice(uncertainty["spectral_correlation"], {"independent", "unknown"},
            "uncertainty.spectral_correlation")
    _text(uncertainty["notes"], "uncertainty.notes")
    if u_kind == "not_available":
        if (uncertainty["values"] is not None or uncertainty["coverage_factor"] is not None
                or uncertainty["spectral_correlation"] != "unknown"):
            raise ValidationError("unavailable uncertainty requires null values/factor and unknown correlation")
    else:
        _array(uncertainty["values"], "uncertainty.values", length=len(x), positive=True)
        factor = _number(uncertainty["coverage_factor"], "uncertainty.coverage_factor", positive=True)
        if u_kind == "standard" and factor != 1:
            raise ValidationError("standard uncertainty requires coverage_factor=1")
    # Also catches non-JSON types in fields not otherwise used in calculations.
    digest = canonical_sha256(obs)
    return {
        "schema": "keum.atmosphere-observation-validation.v1",
        "well_formed": True,
        "observation_id": obs["id"],
        "observation_canonical_sha256": digest,
        "sample_count": len(x),
        "negative_observation_count": sum(v < 0 for v in y),
        "provenance_kind": provenance["kind"],
        "provenance_independence_is_verified": False,
        "observational_validation": False,
        "empirical_status": "not_established",
    }


def select_experiment(value: Any, case: str | None = None) -> dict:
    obj = _object(value, "experiment file")
    if obj.get("schema") == "keum.atmosphere-gallery.v2":
        if not case:
            raise ValidationError("gallery input requires an explicit --case")
        results = _object(obj.get("results"), "gallery.results")
        if case not in results:
            raise ValidationError(f"gallery has no case {case!r}")
        selected = _object(results[case], f"gallery.results.{case}")
        parameters = _object(selected.get("parameters"), f"gallery.results.{case}.parameters")
        if parameters.get("case") != case:
            raise ValidationError("gallery case key does not match the selected experiment parameters.case")
        return selected
    if case is not None:
        raise ValidationError("--case is supported only with a gallery input")
    return obj


def _model(experiment: Any, component: str) -> dict:
    model = _object(experiment, "experiment")
    if model.get("schema") != "keum.atmosphere-experiment.v2" or model.get("status") != "completed":
        raise ValidationError("a completed keum.atmosphere-experiment.v2 is required")
    if _object(model.get("diagnostics"), "experiment.diagnostics").get("source_unchanged_during_run") is not True:
        raise ValidationError("experiment must declare source_unchanged_during_run=true")
    binding = _object(model.get("source_binding"), "source_binding", {"sha256", "files_sha256"})
    files = _object(binding["files_sha256"], "source_binding.files_sha256")
    if not files:
        raise ValidationError("source_binding.files_sha256 must not be empty")
    for name, digest in files.items():
        if (not isinstance(name, str) or not name or PurePosixPath(name).is_absolute()
                or ".." in PurePosixPath(name).parts or "\\" in name
                or not isinstance(digest, str) or not SHA256.fullmatch(digest)):
            raise ValidationError("source_binding: invalid relative path or SHA-256")
    if canonical_sha256(files) != binding["sha256"]:
        raise ValidationError("source_binding: digest does not match files_sha256")
    grid = _object(model.get("grid"), "experiment.grid")
    radiation = _object(model.get("radiation"), "experiment.radiation")
    x = _grid(grid.get("wavelengths_nm"), "experiment.grid.wavelengths_nm")
    z = _grid(grid.get("z_edges_m"), "experiment.grid.z_edges_m", positive=False)
    if (radiation.get("wavelengths_nm") != grid["wavelengths_nm"]
            or radiation.get("z_edges_m") != grid["z_edges_m"]):
        raise ValidationError("experiment grid and radiation coordinates differ")
    field = FLUX_KEYS[component]
    matrix = radiation.get(field)
    if not isinstance(matrix, list) or len(matrix) != len(z):
        raise ValidationError(f"radiation.{field}: expected one row per altitude edge")
    rows = [_array(row, f"radiation.{field}[{i}]", length=len(x), low=0)
            for i, row in enumerate(matrix)]
    parameters = _object(model.get("parameters"), "experiment.parameters")
    history = model.get("history")
    if not isinstance(history, list) or not history:
        raise ValidationError("experiment.history: final solar elevation is required")
    last = _object(history[-1], "experiment.history[-1]")
    conditions = {
        "surface_altitude_m": z[0],
        "solar_elevation_deg": _number(last.get("solar_elevation_deg"),
                                        "experiment.final_solar_elevation_deg", -90, 90),
    }
    for key, bounds in CONDITION_BOUNDS.items():
        if key not in conditions:
            conditions[key] = _number(parameters.get(key), f"experiment.parameters.{key}", *bounds)
    geometry = _choice(parameters.get("geometry"), {"exterior", "inversion"}, "experiment.parameters.geometry")
    return {"x": x, "y": rows[0], "conditions": conditions, "geometry": geometry,
            "field": field, "binding_sha256": binding["sha256"],
            "final_time_s": _number(last.get("time_s"), "experiment.history[-1].time_s", low=0)}


def _compatibility(obs: dict, model: dict) -> list[dict]:
    quantity, spectrum, geometry = obs["quantity"], obs["spectrum"], obs["geometry"]
    if quantity["kind"] != "spectral_irradiance":
        raise ValidationError("radiance has sr-1 units and cannot be compared to model irradiance")
    if geometry["measurement_plane"] != "horizontal" or geometry["direction"] != "downwelling":
        raise ValidationError("model surface down-flux requires horizontal downwelling irradiance; no angle conversion is applied")
    if spectrum["sampling"] != "point":
        raise ValidationError("band_average data require a response/band integration protocol, not point interpolation")
    expected_angular = ANGULAR_RESPONSES[quantity["component"]]
    if geometry["angular_response"] not in {expected_angular, "unknown"}:
        raise ValidationError("angular response does not match the requested spectral component")
    if obs["time"]["sampling"] == "interval_average":
        raise ValidationError("interval-averaged observations cannot be compared to a single final model spectrum")
    checks = []
    for key, observed in obs["conditions"].items():
        predicted = model["conditions"][key]
        status = "unchecked" if observed is None else (
            "exact_metadata_match" if observed == predicted else "mismatch")
        checks.append({"field": key, "observation": observed, "model": predicted,
                       "status": status, "comparison_tolerance": None,
                       "note": obs["conditions_unavailable"].get(key)})
    claimed_geometry = geometry["model_geometry"]
    checks.append({"field": "model_geometry", "observation": claimed_geometry,
                   "model": model["geometry"],
                   "status": "unchecked" if claimed_geometry is None else (
                       "exact_metadata_match" if claimed_geometry == model["geometry"] else "mismatch"),
                   "note": geometry["model_geometry_unavailable_reason"]})
    mismatches = [check["field"] for check in checks if check["status"] == "mismatch"]
    if mismatches:
        raise ValidationError("known condition mismatch; prepare a matching experiment or correct metadata: "
                              + ", ".join(mismatches))
    checks.extend([
        {"field": "angular_response", "status": "unchecked" if geometry["angular_response"] == "unknown"
         else "exact_metadata_match", "observation": geometry["angular_response"], "model": expected_angular},
        {"field": "temporal_sampling", "status": "exact_metadata_match" if obs["time"]["sampling"] == "instantaneous"
         else "unchecked", "observation": obs["time"]["sampling"], "model": "instantaneous_final_state"},
        {"field": "instrument_spectral_response", "status": "unchecked",
         "note": "No line-shape convolution, finite-bandwidth correction or resolution-matching proof is performed."},
        {"field": "atmospheric_profiles_and_time_alignment", "status": "unchecked",
         "note": "Matching scalar metadata does not verify gas/temperature profiles, spatial representativeness or absolute observation time."},
        {"field": "provenance_and_calibration", "status": "unchecked",
         "note": "Source, independence and calibration declarations are recorded, not independently authenticated."},
    ])
    return checks


def _interpolate(x: list[float], y: list[float], query: float) -> float:
    if query < x[0] or query > x[-1]:
        raise ValidationError("internal error: extrapolation is forbidden")
    index = bisect_left(x, query)
    if x[index] == query:
        return y[index]
    weight = (query - x[index - 1]) / (x[index] - x[index - 1])
    return (1 - weight) * y[index - 1] + weight * y[index]


def _weights(x: list[float]) -> list[float]:
    result = [0.0] * len(x)
    for i, (left, right) in enumerate(zip(x, x[1:])):
        result[i] += (right - left) / 2
        result[i + 1] += (right - left) / 2
    return result


def compare_observation(observation: dict, experiment: dict, *,
                        minimum_nm: float | None = None,
                        maximum_nm: float | None = None) -> dict:
    """Compute descriptive metrics with no fit, conversion or extrapolation."""
    validation = validate_observation(observation)
    model = _model(experiment, observation["quantity"]["component"])
    checks = _compatibility(observation, model)
    if minimum_nm is not None:
        _number(minimum_nm, "minimum_nm", positive=True)
    if maximum_nm is not None:
        _number(maximum_nm, "maximum_nm", positive=True)
    if minimum_nm is not None and maximum_nm is not None and minimum_nm >= maximum_nm:
        raise ValidationError("minimum_nm must be below maximum_nm")
    observed_x, observed_y = observation["spectrum"]["wavelengths"], observation["spectrum"]["values"]
    lower = max(observed_x[0], model["x"][0], minimum_nm if minimum_nm is not None else -math.inf)
    upper = min(observed_x[-1], model["x"][-1], maximum_nm if maximum_nm is not None else math.inf)
    included = [i for i, wave in enumerate(observed_x) if lower <= wave <= upper]
    if len(included) < 2:
        raise ValidationError("common range contains fewer than two observation points; extrapolation is forbidden")
    x = [float(observed_x[i]) for i in included]
    observed = [float(observed_y[i]) for i in included]
    predicted = [_interpolate(model["x"], model["y"], wave) for wave in x]
    residuals = [p - o for p, o in zip(predicted, observed)]
    n = len(x)
    included_set = set(included)
    weights = _weights(x)
    try:
        observed_integral = math.fsum(w * y for w, y in zip(weights, observed))
        model_integral = math.fsum(w * y for w, y in zip(weights, predicted))
        integral_difference = model_integral - observed_integral
        metrics = {
            "mean_bias_W_m2_nm": math.fsum(residuals) / n,
            "mean_absolute_error_W_m2_nm": math.fsum(abs(r) for r in residuals) / n,
            "rmse_W_m2_nm": math.hypot(*residuals) / math.sqrt(n),
            "max_absolute_error_W_m2_nm": max(abs(r) for r in residuals),
            "observation_integral_W_m2": observed_integral,
            "model_integral_W_m2": model_integral,
            "integral_difference_W_m2": integral_difference,
            "relative_integral_bias": integral_difference / observed_integral if observed_integral != 0 else None,
        }
        uncertainty = observation["uncertainty"]
        u_result = {
            "available": uncertainty["kind"] != "not_available",
            "scope": "observation_uncertainty_only",
            "spectral_correlation_declaration": uncertainty["spectral_correlation"],
            "standard_uncertainty_W_m2_nm": None,
            "standardized_residuals": None,
            "rms_standardized_residual": None,
            "observation_integral_standard_uncertainty_W_m2": None,
            "model_and_interpolation_uncertainty": "not_quantified",
            "statistical_acceptance_test": None,
        }
        if u_result["available"]:
            u = [uncertainty["values"][i] / uncertainty["coverage_factor"] for i in included]
            if any(not math.isfinite(v) or v <= 0 for v in u):
                raise ValidationError("standard uncertainty is outside representable positive range")
            standardized = [r / sigma for r, sigma in zip(residuals, u)]
            u_result.update({
                "standard_uncertainty_W_m2_nm": u,
                "standardized_residuals": standardized,
                "rms_standardized_residual": math.hypot(*standardized) / math.sqrt(n),
            })
            if uncertainty["spectral_correlation"] == "independent":
                u_result["observation_integral_standard_uncertainty_W_m2"] = math.hypot(
                    *(w * sigma for w, sigma in zip(weights, u)))
    except (OverflowError, ZeroDivisionError) as exc:
        raise ValidationError("numerical metric overflow; no result was accepted") from exc
    evaluated_span = x[-1] - x[0]
    model_gaps = [b - a for a, b in zip(model["x"], model["x"][1:])
                  if a < x[-1] and b > x[0]]
    report = {
        "schema": COMPARISON_SCHEMA,
        "observation_id": observation["id"],
        "observation_canonical_sha256": validation["observation_canonical_sha256"],
        "experiment_canonical_sha256": canonical_sha256(experiment),
        "experiment_source_binding_sha256": model["binding_sha256"],
        "source_binding_scope": "internal_manifest_digest_only; current checkout not authenticated",
        "observational_validation": False,
        "empirical_status": "not_established",
        "empirical_reason": "Synthetic tool fixture; no observational evidence." if observation["provenance"]["kind"] == "synthetic"
        else "Descriptive comparison only; independence, calibration, representativeness and model adequacy require separate scientific review.",
        "provenance": observation["provenance"],
        "observation_metadata": {
            "geometry": observation["geometry"],
            "time": observation["time"],
            "spectral_resolution": {key: observation["spectrum"][key] for key in (
                "sampling", "bandwidth_fwhm_nm", "instrument_line_shape", "resolution_note")},
            "uncertainty_description": {key: observation["uncertainty"][key] for key in (
                "kind", "coverage_factor", "spectral_correlation", "notes")},
        },
        "numerical_status": "computed_descriptive_metrics",
        "compatibility_status": "partly_unchecked",
        "compatibility_checks": checks,
        "quantity": observation["quantity"],
        "model_field": model["field"],
        "model_surface_index": 0,
        "model_final_time_s": model["final_time_s"],
        "method": {
            "grid": "observed wavelengths within common range",
            "model_interpolation": "piecewise_linear_in_wavelength",
            "observation_interpolation": "none",
            "extrapolation": False,
            "fitted_parameters": [],
            "scale_factor": 1,
            "offset": 0,
            "display_exposure_used": False,
            "residual_convention": "model_minus_observation",
            "point_metrics": "unweighted; dense wavelength regions contribute more samples",
            "integration": "trapezoid on compared observation grid; gaps are bridged linearly",
            "pass_fail_thresholds": None,
        },
        "coverage": {
            "requested_range_nm": [minimum_nm, maximum_nm],
            "model_range_nm": [model["x"][0], model["x"][-1]],
            "observation_range_nm": [observed_x[0], observed_x[-1]],
            "common_range_nm": [lower, upper],
            "evaluated_range_nm": [x[0], x[-1]],
            "observation_points_total": len(observed_x),
            "observation_points_compared": n,
            "observation_point_fraction": n / len(observed_x),
            "excluded_observation_indices": [i for i in range(len(observed_x)) if i not in included_set],
            "observation_span_fraction": evaluated_span / (observed_x[-1] - observed_x[0]),
            "model_span_fraction": evaluated_span / (model["x"][-1] - model["x"][0]),
            "largest_compared_observation_gap_nm": max(b - a for a, b in zip(x, x[1:])),
            "largest_intersecting_model_gap_nm": max(model_gaps),
            "continuous_spectral_coverage_verified": False,
        },
        "samples": {"observation_indices": included, "wavelengths_nm": x,
                    "observed_W_m2_nm": observed, "model_W_m2_nm": predicted,
                    "residual_W_m2_nm": residuals},
        "metrics": metrics,
        "uncertainty": u_result,
        "negative_observation_count": validation["negative_observation_count"],
        "limitations": [
            "Input provenance and calibration text are declarations, not independently verified evidence.",
            "Finite instrument bandwidth and model grid error are not corrected or quantified.",
            "Scalar condition matches do not establish matching profiles, time history or location.",
            "Integral uncertainty is omitted for unknown covariance; declared independence is not verified.",
            "RMSE and standardized residuals are descriptive and have no automatic acceptance threshold.",
        ],
    }
    canonical_sha256(report)  # Reject any overflowed NaN/Inf before returning JSON.
    return report


def observation_template() -> dict:
    """An intentionally incomplete form: no invented measurement or uncertainty."""
    return {
        "schema": OBSERVATION_SCHEMA,
        "id": "REPLACE_WITH_DATASET_ID",
        "quantity": {"kind": "spectral_irradiance", "units": IRRADIANCE_UNITS, "component": "total_down"},
        "spectrum": {"wavelength_units": "nm", "wavelengths": [], "values": [],
                     "sampling": "point", "bandwidth_fwhm_nm": None, "instrument_line_shape": None,
                     "resolution_note": "REPLACE: measured spectral resolution and how values were sampled"},
        "geometry": {"measurement_plane": "horizontal", "direction": "downwelling", "angular_response": "unknown",
                     "notes": "REPLACE: receiver orientation, angular response and obstructions",
                     "model_geometry": None, "model_geometry_unavailable_reason": "Not yet assessed"},
        "conditions": dict.fromkeys(CONDITION_BOUNDS),
        "conditions_unavailable": dict.fromkeys(CONDITION_BOUNDS, "Not supplied"),
        "time": {"start_utc": None, "end_utc": None, "sampling": "unknown", "unavailable_reason": "Not supplied"},
        "provenance": {"kind": "measurement", "source_uri": "REPLACE_WITH_SOURCE_URI", "citation": "REPLACE_WITH_CITATION",
                       "instrument": "REPLACE_WITH_INSTRUMENT", "calibration": "REPLACE_WITH_CALIBRATION_RECORD",
                       "processing": "REPLACE_WITH_PROCESSING_HISTORY", "independent_of_model": False,
                       "raw_data_sha256": None, "raw_data_unavailable_reason": "Not supplied"},
        "uncertainty": {"kind": "not_available", "units": IRRADIANCE_UNITS, "values": None,
                        "coverage_factor": None, "spectral_correlation": "unknown", "notes": "Not supplied"},
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("template", "validate", "compare"):
        sub = commands.add_parser(command)
        sub.add_argument("--output", type=Path, help="write JSON here; default is stdout")
        sub.add_argument("--force", action="store_true", help="explicitly replace an existing output")
        if command != "template":
            sub.add_argument("--observation", type=Path, required=True)
        if command == "compare":
            sub.add_argument("--experiment", type=Path, required=True)
            sub.add_argument("--case", help="required when experiment is a gallery")
            sub.add_argument("--min-nm", type=float)
            sub.add_argument("--max-nm", type=float)
    args = parser.parse_args(argv)
    try:
        inputs = [getattr(args, name, None) for name in ("observation", "experiment")]
        if args.output and any(p and args.output.resolve() == p.resolve() for p in inputs):
            raise ValidationError("output must not overwrite an input, even with --force")
        if args.output and args.output.exists() and not args.force:
            raise ValidationError("output already exists; choose a new path or explicitly use --force")
        if args.command == "template":
            result = observation_template()
        else:
            obs, obs_hash = read_json(args.observation)
            if args.command == "validate":
                result = validate_observation(obs)
            else:
                experiment_file, experiment_hash = read_json(args.experiment)
                selected = select_experiment(experiment_file, args.case)
                result = compare_observation(obs, selected, minimum_nm=args.min_nm, maximum_nm=args.max_nm)
                result["experiment_file_sha256"] = experiment_hash
                result["gallery_case"] = args.case
            result["observation_file_sha256"] = obs_hash
        rendered = json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            with args.output.open("w" if args.force else "x", encoding="utf-8") as handle:
                handle.write(rendered)
        else:
            print(rendered, end="")
    except (ValidationError, OSError) as exc:
        print(f"atmosphere-observations: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
