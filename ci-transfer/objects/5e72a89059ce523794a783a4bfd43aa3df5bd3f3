"""Read NOAA SURFRAD measurements and compare an explicitly planned PAR proxy.

No network access or fitting occurs here. SURFRAD's reported PAR is a quantum
sensor quantity divided by 4.6, not an independently measured energy integral.
The comparison therefore restores PPFD and integrates model *photons* over
400--700 nm. A midpoint snapshot remains an approximation to the one-minute
measurement average; this tool never promotes it to empirical validation.

Primary format/processing source:
https://gml.noaa.gov/aftp/data/radiation/surfrad/bon/README_SURFRAD.txt
"""
from __future__ import annotations

import argparse
from bisect import bisect_right
from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
from pathlib import Path
import re

from .atmosphere_observations import (
    ValidationError, _model, canonical_sha256, read_json, select_experiment,
)

DATA_SCHEMA = "keum.surfrad-daily.v1"
PLAN_SCHEMA = "keum.surfrad-par-plan.v1"
REPORT_SCHEMA = "keum.surfrad-par-comparison.v1"
DOCUMENTATION_URI = "https://gml.noaa.gov/aftp/data/radiation/surfrad/bon/README_SURFRAD.txt"
PAR_TO_PPFD = 4.6
PLANCK = 6.62607015e-34
LIGHT_SPEED = 299792458.0
AVOGADRO = 6.02214076e23
MEASUREMENTS = (
    "dw_solar", "uw_solar", "direct_n", "diffuse", "dw_ir", "dw_casetemp",
    "dw_dometemp", "uw_ir", "uw_casetemp", "uw_dometemp", "uvb", "par",
    "netsolar", "netir", "totalnet", "temp", "rh", "windspd", "winddir", "pressure",
)
MISSING = -9999.9
SHA = re.compile(r"[0-9a-f]{64}\Z")


def _require(condition, message):
    if not condition:
        raise ValidationError(message)


def _finite(value, label):
    _require(not isinstance(value, bool) and isinstance(value, (int, float)),
             f"{label}: expected a number")
    _require(math.isfinite(value), f"{label}: nonfinite value")
    return float(value)


def _utc(value):
    _require(isinstance(value, str), "timestamp must be an ISO 8601 UTC string")
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValidationError("invalid timestamp") from exc
    _require(result.utcoffset() == timedelta(0), "timestamp must explicitly use UTC")
    return result


def _iso(value):
    return value.isoformat(timespec="seconds").replace("+00:00", "Z")


def parse_surfrad(raw: bytes, *, source_uri: str, expected_sha256: str | None = None):
    """Strictly parse version-1 daily ASCII bytes; retain QC and source identity.

    Dates, day-of-year, decimal time, ordering, field count and missing-value QC
    are checked. Negative sensor offsets are retained; they are never clipped.
    The URI is a provenance declaration; a digest alone cannot authenticate NOAA.
    """
    _require(isinstance(raw, bytes), "raw input must be bytes")
    _require(isinstance(source_uri, str) and source_uri.startswith("https://"),
             "an explicit HTTPS source URI is required")
    digest = hashlib.sha256(raw).hexdigest()
    if expected_sha256 is not None:
        _require(isinstance(expected_sha256, str) and SHA.fullmatch(expected_sha256),
                 "expected SHA-256 must be lowercase hex")
        _require(digest == expected_sha256, "raw source SHA-256 mismatch")
    try:
        lines = raw.decode("utf-8-sig").splitlines()
    except UnicodeDecodeError as exc:
        raise ValidationError("SURFRAD input must be UTF-8 ASCII-compatible text") from exc
    _require(len(lines) >= 3 and bool(lines[0].strip()), "daily file needs two headers and data")
    header = lines[1].split()
    _require(len(header) == 6 and header[3:5] == ["m", "version"] and header[5] == "1",
             "unsupported SURFRAD station header/version")
    try:
        latitude, longitude, altitude = map(float, header[:3])
    except ValueError as exc:
        raise ValidationError("invalid station coordinates") from exc
    _require(all(math.isfinite(v) for v in (latitude, longitude, altitude)),
             "nonfinite station coordinate")
    _require(-90 <= latitude <= 90 and -180 <= longitude <= 180,
             "station coordinates outside geographic bounds")
    records, previous, day = [], None, None
    for line_number, line in enumerate(lines[2:], 3):
        fields = line.split()
        _require(len(fields) == 48, f"line {line_number}: expected exactly 48 fields")
        try:
            year, jday, month, date, hour, minute = map(int, fields[:6])
            end = datetime(year, month, date, hour, minute, tzinfo=timezone.utc)
            decimal_time, zenith = map(float, fields[6:8])
            values = [float(fields[8 + 2*i]) for i in range(len(MEASUREMENTS))]
            flags = [int(fields[9 + 2*i]) for i in range(len(MEASUREMENTS))]
        except (ValueError, OverflowError) as exc:
            raise ValidationError(f"line {line_number}: invalid date or numeric field") from exc
        _require(all(math.isfinite(v) for v in [decimal_time, zenith, *values]),
                 f"line {line_number}: nonfinite numeric value")
        _require(end.timetuple().tm_yday == jday, f"line {line_number}: day-of-year mismatch")
        _require(abs(decimal_time - (hour + minute/60)) <= 0.00051,
                 f"line {line_number}: decimal time mismatch")
        _require(0 <= zenith <= 180, f"line {line_number}: solar zenith outside [0, 180]")
        _require(all(flag >= 0 for flag in flags), f"line {line_number}: negative QC flag")
        _require(all(value != MISSING or flag == 1 for value, flag in zip(values, flags)),
                 f"line {line_number}: missing value requires QC=1")
        _require(previous is None or end > previous, "records must be unique and strictly time ordered")
        _require(day is None or end.date() == day, "a SURFRAD daily file cannot mix dates")
        previous, day = end, end.date()
        cadence = 60 if year >= 2009 else 180
        records.append({
            "source_line": line_number,
            "source_line_sha256": hashlib.sha256(line.encode("utf-8")).hexdigest(),
            "time": {"start_utc": _iso(end-timedelta(seconds=cadence)), "end_utc": _iso(end),
                     "midpoint_utc": _iso(end-timedelta(seconds=cadence/2)),
                     "averaging_seconds": cadence, "sampling": "interval_average"},
            "solar_zenith_deg_at_midpoint": zenith,
            "values": {name: None if value == MISSING else value
                       for name, value in zip(MEASUREMENTS, values)},
            "qc": dict(zip(MEASUREMENTS, flags)),
        })
    return {
        "schema": DATA_SCHEMA,
        "station": {"name": lines[0].strip(), "latitude_deg_north": latitude,
                    "longitude_deg_east": longitude, "surface_altitude_m": altitude,
                    "file_format_version": 1},
        "source": {"uri": source_uri, "sha256": digest, "bytes": len(raw),
                   "documentation_uri": DOCUMENTATION_URI,
                   "data_kind": "measurement", "authenticity_verified_by_parser": False},
        "records": records,
    }


def select_sample(daily, end_utc):
    instant = _utc(end_utc)
    matches = [r for r in daily["records"] if _utc(r["time"]["end_utc"]) == instant]
    _require(len(matches) == 1, "exact requested UTC observation is absent; no nearest-time substitution")
    return matches[0]


def _integral(wavelengths, irradiance, low, high, *, photon_weighted=False):
    """Integrate piecewise-linear spectra, including exact clipped band edges.

    For photons the integral of wavelength times the linear interpolant is
    analytic on each segment. There is no extrapolation or 4.6 energy shortcut.
    """
    _require(isinstance(wavelengths, (list, tuple)) and isinstance(irradiance, (list, tuple)),
             "spectral coordinates and values must be arrays")
    _require(len(wavelengths) == len(irradiance) and len(wavelengths) >= 2,
             "spectral dimensions disagree")
    x = [_finite(v, "wavelength") for v in wavelengths]
    y = [_finite(v, "irradiance") for v in irradiance]
    _require(all(b > a for a, b in zip(x, x[1:])) and x[0] > 0,
             "wavelengths must be positive and strictly increasing")
    _require(all(v >= 0 for v in y), "model irradiance cannot be negative")
    _finite(low, "lower band edge"); _finite(high, "upper band edge")
    _require(0 < low < high, "invalid integration band")
    _require(x[0] <= low and x[-1] >= high,
             "model spectrum does not cover the complete instrument band; no extrapolation")
    total = 0.0
    for i in range(max(0, bisect_right(x, low)-1), len(x)-1):
        a, b = max(low, x[i]), min(high, x[i+1])
        if b <= a:
            if x[i] >= high:
                break
            continue
        slope = (y[i+1]-y[i])/(x[i+1]-x[i])
        ya, delta = y[i]+slope*(a-x[i]), b-a
        if photon_weighted:
            total += ya*(a*delta+delta*delta/2)+slope*(a*delta*delta/2+delta**3/3)
        else:
            total += ya*delta+slope*delta*delta/2
    return total


def par_ppfd(wavelengths, irradiance):
    """Ideal 400--700 nm photon-counting PPFD in micromol m-2 s-1."""
    return _integral(wavelengths, irradiance, 400, 700, photon_weighted=True) * (
        1e-9 * 1e6 / (PLANCK * LIGHT_SPEED * AVOGADRO))


def broadband_irradiance(wavelengths, irradiance):
    """The complete 280--3000 nm SURFRAD shortwave band is mandatory."""
    return _integral(wavelengths, irradiance, 280, 3000)


def make_par_plan(daily, end_utc, parameters, *, rationale):
    """Freeze a descriptive comparison before running its selected model inputs."""
    _require(isinstance(parameters, dict) and bool(parameters), "explicit complete model parameters required")
    _require(isinstance(rationale, str) and bool(rationale.strip()), "plan rationale required")
    sample = select_sample(daily, end_utc)
    elevation = 90-sample["solar_zenith_deg_at_midpoint"]
    _require(parameters.get("solar_elevation_deg") == elevation,
             "model solar elevation must equal the recorded midpoint geometry")
    _require(parameters.get("surface_altitude_m") == daily["station"]["surface_altitude_m"],
             "model lower boundary must equal station altitude")
    _require(parameters.get("duration_s") == 0 and parameters.get("preillumination_s", 0) == 0,
             "this protocol supports an explicit zero-duration midpoint snapshot only")
    _require(parameters.get("end_solar_elevation_deg") is None,
             "a snapshot cannot declare a separate final solar angle")
    _require(parameters.get("geometry") == "exterior", "observed surface requires exterior geometry")
    plan = {
        "schema": PLAN_SCHEMA,
        "source": daily["source"], "observation_end_utc": sample["time"]["end_utc"],
        "observation_line_sha256": sample["source_line_sha256"],
        "model_parameters": parameters,
        "model_snapshot_utc": sample["time"]["midpoint_utc"],
        "time_strategy": "midpoint_snapshot_proxy_for_interval_mean",
        "response": {"kind": "ideal_photon_box", "band_nm": [400, 700],
                     "measured_sensor_response_available": False,
                     "reported_PAR_to_PPFD_factor": PAR_TO_PPFD},
        "uncertainty": {"sample_specific_standard_uncertainty": None,
                        "coverage_factor": None,
                        "reason": "Daily data have QC flags but no sample-specific PAR uncertainty or response curve."},
        "criteria": {"scientific_acceptance_threshold": None,
                     "purpose": "descriptive_residual_without_fitting",
                     "requires_good_par_qc": True,
                     "requires_exact_source_parameters_time_and_geometry": True},
        "selection_rationale": rationale,
        "registration_kind": "operator_plan_after_data_acquisition_before_model_execution",
    }
    plan["plan_sha256"] = canonical_sha256(plan)
    return plan


def validate_plan(plan, daily):
    _require(isinstance(plan, dict) and plan.get("schema") == PLAN_SCHEMA, "wrong comparison plan schema")
    _require(plan.get("plan_sha256") == canonical_sha256({k: v for k, v in plan.items() if k != "plan_sha256"}),
             "comparison plan content hash mismatch")
    _require(plan.get("source") == daily["source"], "comparison source differs from the frozen plan")
    rebuilt = make_par_plan(daily, plan.get("observation_end_utc"), plan.get("model_parameters"),
                            rationale=plan.get("selection_rationale"))
    _require(plan == rebuilt, "comparison plan changes the fixed channel, time, response or criteria contract")
    return plan


def compare_par(daily, experiment, plan):
    """Compute a descriptive PPFD residual while retaining every readiness gap."""
    validate_plan(plan, daily)
    sample = select_sample(daily, plan["observation_end_utc"])
    model = _model(experiment, "total_down")
    _require(experiment["parameters"] == plan["model_parameters"],
             "model parameters differ from the frozen comparison plan")
    _require(model["final_time_s"] == 0 and model["geometry"] == "exterior",
             "comparison requires the declared exterior midpoint snapshot")
    _require(model["conditions"]["solar_elevation_deg"] == 90-sample["solar_zenith_deg_at_midpoint"],
             "model solar elevation does not match the observed midpoint geometry")
    _require(model["conditions"]["surface_altitude_m"] == daily["station"]["surface_altitude_m"],
             "model lower boundary does not match station altitude")
    _require(sample["qc"]["par"] == 0 and sample["values"]["par"] is not None,
             "PAR measurement is absent or fails NOAA quality control")
    predicted = par_ppfd(model["x"], model["y"])
    observed = sample["values"]["par"]*PAR_TO_PPFD
    residual = predicted-observed
    parameters = experiment["parameters"]
    unknown_conditions = {
        key: parameters.get(key) for key in (
            "aerosol_optical_depth_550", "aerosol_angstrom", "aerosol_single_scattering_albedo",
            "aerosol_asymmetry", "cloud_liquid_water_g_m3", "cloud_base_m", "cloud_thickness_m",
            "droplet_radius_um", "surface_albedo", "solar_scale")
    }
    return {
        "schema": REPORT_SCHEMA,
        "status": "computed_descriptive_metrics_with_readiness_gaps",
        "observational_validation": False,
        "scientific_gate_passed": None,
        "threshold": None,
        "source": daily["source"], "station": daily["station"],
        "sample": sample, "plan_sha256": plan["plan_sha256"],
        "model": {"canonical_sha256": canonical_sha256(experiment),
                  "source_binding_sha256": model["binding_sha256"],
                  "parameters": parameters, "snapshot_utc": plan["model_snapshot_utc"],
                  "field": model["field"], "band_nm": [400, 700]},
        "comparison": {"units": "umol m-2 s-1", "quantity": "photosynthetic_photon_flux_density",
                       "observed": observed, "model": predicted, "model_minus_observed": residual,
                       "relative_to_observed": residual/observed if observed != 0 else None,
                       "reported_PAR_nominal_W_m2": sample["values"]["par"],
                       "reported_PAR_to_PPFD_factor": PAR_TO_PPFD,
                       "model_band_energy_W_m2": _integral(model["x"], model["y"], 400, 700),
                       "note": "Energy integral is diagnostic only; comparison uses photons, not energy times 4.6."},
        "readiness_gaps": [
            {"code": "time_average_approximated", "detail": "A midpoint spectrum proxies the measured interval mean; no modeled time average was supplied."},
            {"code": "actual_spectral_response_unavailable", "detail": "The calculation uses an ideal 400--700 nm quantum response, not the deployed sensor's measured response."},
            {"code": "sample_uncertainty_unavailable", "detail": "QC=0 is not a standard uncertainty or evidence of complete calibration metadata."},
            {"code": "unmeasured_atmospheric_conditions", "detail": "AFGL climatology and prescribed aerosol/cloud fields are not measured site conditions.", "prescribed_inputs": unknown_conditions},
            {"code": "one_selected_sample", "detail": "This single calendar-selected minute cannot establish general model validity."},
        ],
        "input_selection_independence_verified": False,
        "fitting_performed": False,
    }


def _write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2, allow_nan=False)
        handle.write("\n")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    for name in ("inspect", "plan", "compare"):
        action = sub.add_parser(name)
        action.add_argument("--raw", type=Path, required=True)
        action.add_argument("--source-uri", required=True)
        action.add_argument("--expected-sha256", required=True)
        action.add_argument("--output", type=Path, required=True)
        if name in {"inspect", "plan"}:
            action.add_argument("--end-utc", required=True)
        if name == "plan":
            action.add_argument("--parameters", type=Path, required=True)
            action.add_argument("--rationale", required=True)
        if name == "compare":
            action.add_argument("--plan", type=Path, required=True)
            action.add_argument("--experiment", type=Path, required=True)
            action.add_argument("--case")
    args = parser.parse_args(argv)
    try:
        daily = parse_surfrad(args.raw.read_bytes(), source_uri=args.source_uri,
                              expected_sha256=args.expected_sha256)
        if args.action == "inspect":
            result = {"schema": "keum.surfrad-selected-observation.v1", "source": daily["source"],
                      "station": daily["station"], "record_count": len(daily["records"]),
                      "sample": select_sample(daily, args.end_utc)}
        elif args.action == "plan":
            parameters, _ = read_json(args.parameters)
            result = make_par_plan(daily, args.end_utc, parameters, rationale=args.rationale)
        else:
            plan, _ = read_json(args.plan)
            raw_experiment, _ = read_json(args.experiment)
            result = compare_par(daily, select_experiment(raw_experiment, args.case), plan)
        _write(args.output, result)
    except (ValidationError, OSError) as exc:
        parser.exit(2, f"SURFRAD comparison rejected: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
