"""Supplementary coordinate-aware operator for the unchanged NOAA ozone pilot.

This changes the observation operator, not the atmospheric experiment. It uses
an explicitly assumed standard-atmosphere gravity convention and preserves the
reported launch anchor. Actual geodetic datum, sampling response and meteorology
remain unverified. Historical raw data, plans, reports and code are never edited.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path

from . import atmosphere_ozonesonde as pilot

ROOT = Path(__file__).resolve().parents[1]
PARENT = ROOT / "data/atmosphere_ozonesonde_2026-12-11"
SCHEMA = "keum.ozonesonde-coordinate-operator.v2"
R_STANDARD_M = 6_356_766.0
G_STANDARD_M_S2 = 9.80665
MODES = ("launch_anchored_standard", "absolute_standard_sensitivity", "reported_height_identity_control")
REFERENCES = [
    {"url": "https://www.itu.int/dms_pubrec/itu-r/rec/p/R-REC-P.835-6-201712-S!!PDF-E.pdf",
     "location": "Annex 1, printed pages 1-2, equations (1a) and (1b)",
     "supports": "H=R*z/(R+z), z=R*H/(R-H), effective radius R=6356.766 km; standard-atmosphere convention, not a local geoid model"},
    {"url": "https://eop-cfi.esa.int/REPO/PUBLIC/DOCUMENTATION/SYSTEM_SUPPORT_DOCS/Mission%20Convention%20Documents/MCD_conventions_v4_28.pdf",
     "location": "Earth Observation Mission CFI Software Conventions, issue 4.28, printed page 61",
     "supports": "g(z)=g0*(R/(R+z))^2, R=6356766 m, g0=9.80665 m/s^2; geopotential-height definition"},
    {"url": "https://gml.noaa.gov/aftp/user/fritz/SkySonde%20User%20Manual.pdf",
     "location": "Version 1.9 July 2016, PDF pages 4-5",
     "supports": "Selectable pressure/altitude sources and user-supplied station altitude; the manual does not establish a local vertical datum or exact averaging response for these files"},
]
ASSUMPTIONS = {
    "gravity_convention": "US Standard Atmosphere effective spherical gravity; g0=9.80665 m/s^2 and R=6356766 m. The selected NOAA files do not establish this as the exact processing gravity convention.",
    "launch_anchor": "Native headers state First Row Set to Launch Altitude. Treat the reported station elevation as geometric height z0 and preserve z(H_reported=z0)=z0; the station's geodetic vertical datum is not established.",
    "primary_mapping": "H_abs=R*z0/(R+z0)+(H_reported-z0); z=R*H_abs/(R-H_abs). Derived from the cited standard relation and the declared launch-anchor assumption.",
    "mean_operator": "Treat the supplied 100-m bin mean as a top-hat mean in the reported geopotential coordinate H. Detailed sample weights and ascent-speed response are not supplied and remain unmatched.",
    "density": "Number density is a scalar physical concentration in molecules/m^3; no coordinate Jacobian is applied to its ordinate. Jacobians enter integration measures.",
    "model": "Use the verified archived 152-layer, 20-second AFGL-winter exterior experiment; geometric model edges, no new solver or parameter fit.",
    "observed_geometric_column": "Reconstruct a constant concentration in each H-bin and multiply by the transformed geometric width. Also bound the exact geometric integral using nonnegativity and minimum/maximum dz/dH, conditional on the top-hat interpretation.",
    "absolute_sensitivity": "A secondary absolute-standard conversion deliberately omits launch re-anchoring to expose sensitivity to that convention. It is not an alternative validated datum or a confidence interval.",
    "latitude": "Retain native latitude and longitude for provenance. No local latitude gravity, ellipsoid, geoid, horizontal drift or GPS calibration is inferred.",
}


def encoded(value):
    return (json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False) + "\n").encode()


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def write_new(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as stream:
        stream.write(value if isinstance(value, bytes) else encoded(value))


@dataclass(frozen=True)
class HeightMapping:
    """Monotone, launch-anchored standard map; all arguments and results in m."""
    launch_m: float
    mode: str = MODES[0]
    radius_m: float = R_STANDARD_M

    def __post_init__(self):
        if (self.mode not in MODES or isinstance(self.launch_m, bool) or
                not math.isfinite(self.launch_m) or not 0 <= self.launch_m <= 86_000 or
                isinstance(self.radius_m, bool) or not math.isfinite(self.radius_m) or self.radius_m <= 100_000):
            raise ValueError("Invalid altitude mapping or standard-atmosphere domain")

    @property
    def offset_m(self):
        return (self.radius_m * self.launch_m / (self.radius_m + self.launch_m) - self.launch_m
                if self.mode == MODES[0] else 0.)

    def geometric(self, reported_m):
        if not math.isfinite(reported_m) or not 0 <= reported_m <= 86_000:
            raise ValueError("Reported altitude is outside the declared domain")
        if self.mode == MODES[2]:
            return float(reported_m)
        h = reported_m + self.offset_m
        if not 0 <= h < self.radius_m:
            raise ValueError("Geopotential altitude is outside the declared domain")
        z = self.radius_m * h / (self.radius_m - h)
        if z > 86_000:
            raise ValueError("Geometric altitude exceeds the standard-atmosphere domain")
        return z

    def reported(self, geometric_m):
        if not math.isfinite(geometric_m) or not 0 <= geometric_m <= 86_000:
            raise ValueError("Geometric altitude is outside the declared domain")
        if self.mode == MODES[2]:
            return float(geometric_m)
        return self.radius_m * geometric_m / (self.radius_m + geometric_m) - self.offset_m

    def reported_width(self, lower_z, upper_z):
        """Exact difference of inverse coordinates, avoiding subtraction of heights."""
        if not 0 <= lower_z < upper_z <= 86_000:
            raise ValueError("Invalid geometric interval")
        if self.mode == MODES[2]:
            return upper_z - lower_z
        return self.radius_m ** 2 * (upper_z - lower_z) / ((self.radius_m + lower_z) * (self.radius_m + upper_z))

    def jacobian(self, reported_m):
        self.geometric(reported_m)  # Apply the same domain guard.
        if self.mode == MODES[2]:
            return 1.
        return (self.radius_m / (self.radius_m - reported_m - self.offset_m)) ** 2


def model_projection(edges, values, lower_h, upper_h, mapping):
    """Exact H-bin mean and geometric integral of a piecewise-constant model."""
    lower_z, upper_z = mapping.geometric(lower_h), mapping.geometric(upper_h)
    # This existing guarded routine validates both the full model and support.
    geometric_mean = pilot.model_bin_average(edges, values, lower_z, upper_z)
    pieces = []
    for left, right, value in zip(edges, edges[1:], values):
        lo, hi = max(left, lower_z), min(right, upper_z)
        if lo < hi:
            pieces.append(value * mapping.reported_width(lo, hi))
    return {"mean_in_reported_height_m3": math.fsum(pieces) / (upper_h - lower_h),
            "geometric_column_m2": geometric_mean * (upper_z - lower_z),
            "lower_geometric_m": lower_z, "upper_geometric_m": upper_z}


def compare_profile(profile, edges, values, mode=MODES[0]):
    mapping = HeightMapping(profile["station_height_m"], mode)
    rows, bins, skipped = profile["rows"], [], []
    for row in rows:
        center = row["altitude_m"]
        low, high = center - 50., center + 50.
        reason = None
        if abs(center / 100 - round(center / 100)) > 1e-7:
            reason = "irregular_surface_bin_extent_not_declared"
        elif low < max(profile["station_height_m"], rows[0]["altitude_m"]) or high > rows[-1]["altitude_m"]:
            reason = "boundary_bin_not_fully_inside_reported_altitude_support"
        elif mapping.geometric(low) < edges[0] or mapping.geometric(high) > edges[-1]:
            reason = "outside_model_support_after_mapping"
        elif row["O3_number_density_m3"] is None:
            reason = "ozone_missing_or_invalid"
        if reason:
            skipped.append({"source_line": row["source_line"], "reported_altitude_m": center, "reason": reason})
            continue
        projected = model_projection(edges, values, low, high, mapping)
        observed = row["O3_number_density_m3"]
        width_z = projected["upper_geometric_m"] - projected["lower_geometric_m"]
        bins.append({"source_line": row["source_line"], "reported_center_m": center,
            "lower_reported_m": low, "upper_reported_m": high,
            "geometric_center_m": mapping.geometric(center), **projected,
            "observed_mean_m3": observed,
            "mean_residual_m3": projected["mean_in_reported_height_m3"] - observed,
            "observed_geometric_column_reconstruction_m2": observed * width_z,
            "observed_geometric_column_lower_bound_m2": observed * (high - low) * mapping.jacobian(low),
            "observed_geometric_column_upper_bound_m2": observed * (high - low) * mapping.jacobian(high),
            "reported_uncertainty_percent": row["O3_reported_uncertainty_percent"]})
    if not bins:
        raise ValueError("No complete usable observation intervals within transformed model support")
    sum_h = math.fsum(b["upper_reported_m"] - b["lower_reported_m"] for b in bins)
    observed_h_integral = math.fsum(b["observed_mean_m3"] * (b["upper_reported_m"] - b["lower_reported_m"]) for b in bins)
    if observed_h_integral <= 0:
        raise ValueError("Zero observed integral cannot normalize profile differences")
    observed_z = math.fsum(b["observed_geometric_column_reconstruction_m2"] for b in bins)
    model_z = math.fsum(b["geometric_column_m2"] for b in bins)
    lower_bound = math.fsum(b["observed_geometric_column_lower_bound_m2"] for b in bins)
    upper_bound = math.fsum(b["observed_geometric_column_upper_bound_m2"] for b in bins)
    sum_z = math.fsum(b["upper_geometric_m"] - b["lower_geometric_m"] for b in bins)
    return {"mode": mode, "used_bins": len(bins), "bins": bins, "skipped_bins": skipped,
        "geometric_lower_m": bins[0]["lower_geometric_m"], "geometric_upper_m": bins[-1]["upper_geometric_m"],
        "compared_reported_depth_m": sum_h, "compared_geometric_depth_m": sum_z,
        "missing_geometric_depth_inside_extent_m": bins[-1]["upper_geometric_m"] - bins[0]["lower_geometric_m"] - sum_z,
        "maximum_boundary_coordinate_shift_m": max(abs(b[key_z] - b[key_h]) for b in bins
            for key_z, key_h in (("lower_geometric_m", "lower_reported_m"), ("upper_geometric_m", "upper_reported_m"))),
        "profile_metrics_in_reported_height": {
            "normalized_mean_bias": math.fsum(b["mean_residual_m3"] * (b["upper_reported_m"] - b["lower_reported_m"]) for b in bins) / observed_h_integral,
            "normalized_L1_difference": math.fsum(abs(b["mean_residual_m3"]) * (b["upper_reported_m"] - b["lower_reported_m"]) for b in bins) / observed_h_integral,
            "RMS_difference_m3": math.sqrt(math.fsum(b["mean_residual_m3"] ** 2 * (b["upper_reported_m"] - b["lower_reported_m"]) for b in bins) / sum_h)},
        "geometric_partial_columns": {
            "observed_constant_bin_reconstruction_DU": observed_z / pilot.MOLECULES_M2_PER_DU,
            "model_exact_piecewise_constant_DU": model_z / pilot.MOLECULES_M2_PER_DU,
            "normalized_bias_vs_reconstruction": (model_z - observed_z) / observed_z,
            "observed_nonnegative_top_hat_lower_bound_DU": lower_bound / pilot.MOLECULES_M2_PER_DU,
            "observed_nonnegative_top_hat_upper_bound_DU": upper_bound / pilot.MOLECULES_M2_PER_DU,
            "bound_width_relative_to_reconstruction": (upper_bound - lower_bound) / observed_z,
            "bounds_include_measurement_uncertainty": False,
            "bounds_conditional_on_reported_height_top_hat_mean": True},
        "coordinate_mapping_implemented": mode != MODES[2], "geodetic_datum_established": False,
        "observational_validation": False, "total_column_comparison": False}


def source_bindings():
    return {p.relative_to(ROOT).as_posix(): sha(p.read_bytes()) for p in (Path(__file__), Path(pilot.__file__))}


def parent_inputs():
    paths = [PARENT / name for name in ("plan.json", "acquisition.json", "report.json", "verification.json",
        "native-header-audit/plan.json", "native-header-audit/receipt.json")]
    paths += sorted((PARENT / "raw").glob("*.l100"))
    paths += sorted((PARENT / "native-header-audit").glob("*.prefix.txt"))
    return {p.relative_to(ROOT).as_posix(): sha(p.read_bytes()) for p in paths}


def checked_metadata(profile, item):
    """Bind the retained native header to the same flight, date and launch anchor."""
    path = PARENT / "native-header-audit" / item["prefix_filename"]
    if path.name != item["prefix_filename"] or path.is_symlink():
        raise ValueError("Unsafe native header path")
    raw = path.read_bytes()
    if len(raw) != item["bytes"] or sha(raw) != item["sha256"]:
        raise ValueError("Native header bytes changed")
    meta = {line.split("=", 1)[0].strip(): line.split("=", 1)[1].strip()
            for line in raw.decode("utf-8-sig").splitlines() if "=" in line}
    stamp = datetime.strptime(meta["Date [GMT]"] + " " + meta["Time [GMT]"], "%d-%m-%Y %H:%M:%S").replace(tzinfo=timezone.utc)
    if (meta["Altitude data source"] != "Radiosonde Geopot Altitude" or
            meta["Geo alt anchoring method"] != "First Row Set to Launch Altitude" or
            meta["Flight number"] != profile["metadata"]["Flight Number"] or
            stamp.isoformat() != profile["launch_time_utc"] or
            float(meta["Launch altitude (km)"]) * 1000 != profile["station_height_m"]):
        raise ValueError("Native coordinate identity or launch anchor differs")
    return {"altitude_data_source": meta["Altitude data source"], "anchoring": meta["Geo alt anchoring method"],
        "launch_m": profile["station_height_m"], "latitude_deg": float(meta["Latitude"]),
        "longitude_deg": float(meta["Longitude"]), "prefix_sha256": item["sha256"]}


def build_report(plan):
    if plan["parent_inputs_sha256"] != parent_inputs() or plan["source_files_sha256"] != source_bindings():
        raise ValueError("Bound parent evidence or coordinate implementation changed")
    # Reverify original raw observations and archived model bytes without a solve.
    pilot.verify(PARENT)
    old = json.loads((PARENT / "report.json").read_bytes())
    native = json.loads((PARENT / "native-header-audit/receipt.json").read_bytes())
    if native["plan_sha256"] != sha((PARENT / "native-header-audit/plan.json").read_bytes()):
        raise ValueError("Native metadata plan changed")
    native_by_file = {item["l100_filename"]: item for item in native["sources"]}
    if set(native_by_file) != set(pilot.FILES) or len(native["sources"]) != len(pilot.FILES):
        raise ValueError("Native metadata inventory differs")
    model, profiles = old["model_input"], []
    for filename in pilot.FILES:
        profile = pilot.parse_l100((PARENT / "raw" / filename).read_bytes())
        meta = checked_metadata(profile, native_by_file[filename])
        variants = {mode: {state: compare_profile(profile, model["z_edges_m"], model[state + "_O3_m3"], mode)
                           for state in ("initial", "final")} for mode in MODES}
        old_row = next(p for p in old["profiles"] if p["filename"] == filename)
        baseline = variants[MODES[2]]["final"]
        old_final = old_row["comparison"]["final"]
        if (baseline["used_bins"] != old_final["used_bins"] or
                not math.isclose(baseline["geometric_partial_columns"]["model_exact_piecewise_constant_DU"], old_final["model_partial_column_DU"], rel_tol=2e-14) or
                not math.isclose(baseline["profile_metrics_in_reported_height"]["normalized_L1_difference"], old_final["normalized_L1_profile_difference"], rel_tol=2e-14)):
            raise ValueError("Identity control does not reproduce the original pilot")
        profiles.append({"filename": filename, "launch_time_utc": profile["launch_time_utc"], "native_metadata": meta,
            "comparisons": variants, "identity_control_reproduces_original": True})
    return {"schema": SCHEMA, "status": "completed_conditional_coordinate_comparison", "plan_sha256": sha(encoded(plan)),
        "compared_profiles": len(profiles), "profiles": profiles,
        "original_model_result_sha256": model["original_result_sha256"],
        "coordinate_operator_implemented": True, "launch_anchor_preserved": True,
        "geodetic_datum_established": False, "actual_processing_gravity_established": False,
        "within_bin_sampling_response_matched": False, "meteorology_matched": False,
        "observational_validation": False, "new_atmospheric_solver_calls": 0, "new_observation_downloads": 0,
        "method": ASSUMPTIONS, "references": REFERENCES,
        "limitations": ["Same four unblinded calendar-selected profiles; no additional independent sample.",
            "Standard gravity and station geometric anchor are explicit assumptions, not recovered NOAA processing internals or a measured geoid.",
            "Uniform reported-height bin weights are an idealized response; original per-sample weights are unavailable.",
            "Geometric observed columns require within-bin reconstruction; analytic bounds exclude measurement error and gravity/datum uncertainty.",
            "The archived short AFGL-winter experiment remains unmatched to site, launch meteorology and transport history.",
            "No accuracy threshold, confidence interval, physical validation or concave-Earth inference is added."]}


def execute(directory):
    directory = Path(directory)
    if directory.exists() and any(directory.iterdir()):
        raise ValueError("Use an empty directory; existing coordinate evidence must be preserved")
    plan = {"schema": SCHEMA, "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "registration": "Supplementary operator specified after the original pilot data and mismatches were known; not a blind or independently preregistered experiment.",
        "parent_inputs_sha256": parent_inputs(), "source_files_sha256": source_bindings(),
        "constants": {"effective_radius_m": R_STANDARD_M, "standard_gravity_m_s2": G_STANDARD_M_S2},
        "modes": list(MODES), "assumptions": ASSUMPTIONS, "references": REFERENCES}
    write_new(directory / "plan.json", plan)
    report = build_report(plan)
    write_new(directory / "report.json", report)
    for relative in source_bindings():
        write_new(directory / "executed-sources" / Path(relative).name, (ROOT / relative).read_bytes())
    write_new(directory / "manifest.json", {"files_sha256": {
        p.relative_to(directory).as_posix(): sha(p.read_bytes()) for p in sorted(directory.rglob("*")) if p.is_file()}})
    return summarize(report)


def summarize(report):
    return {"schema": SCHEMA, "compared_profiles": report["compared_profiles"],
        "coordinate_operator_implemented": True, "geodetic_datum_established": False,
        "observational_validation": False, "new_atmospheric_solver_calls": 0, "new_observation_downloads": 0,
        "profiles": [{"filename": p["filename"], "used_bins": p["comparisons"][MODES[0]]["final"]["used_bins"],
            "maximum_boundary_coordinate_shift_m": p["comparisons"][MODES[0]]["final"]["maximum_boundary_coordinate_shift_m"],
            "profile_L1": p["comparisons"][MODES[0]]["final"]["profile_metrics_in_reported_height"]["normalized_L1_difference"],
            "geometric_column_bias": p["comparisons"][MODES[0]]["final"]["geometric_partial_columns"]["normalized_bias_vs_reconstruction"]}
            for p in report["profiles"]]}


def verify(directory):
    directory = Path(directory)
    manifest = json.loads((directory / "manifest.json").read_bytes())
    expected = {"plan.json", "report.json", *("executed-sources/" + Path(p).name for p in source_bindings())}
    if set(manifest["files_sha256"]) != expected:
        raise ValueError("Coordinate evidence inventory differs")
    for relative, digest in manifest["files_sha256"].items():
        path = directory / relative
        if path.is_symlink() or sha(path.read_bytes()) != digest:
            raise ValueError("Coordinate evidence bytes changed")
    plan = json.loads((directory / "plan.json").read_bytes())
    if (plan["schema"] != SCHEMA or plan["modes"] != list(MODES) or plan["assumptions"] != ASSUMPTIONS or
            plan["references"] != REFERENCES or plan["constants"] != {"effective_radius_m": R_STANDARD_M, "standard_gravity_m_s2": G_STANDARD_M_S2}):
        raise ValueError("Coordinate plan differs from the declared method")
    report = build_report(plan)
    if report != json.loads((directory / "report.json").read_bytes()):
        raise ValueError("Coordinate report differs from archived inputs")
    return {**summarize(report), "verification_passed": True, "report_file_sha256": sha((directory / "report.json").read_bytes())}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("run", "verify"))
    parser.add_argument("--directory", required=True, type=Path)
    args = parser.parse_args(argv)
    print(json.dumps(execute(args.directory) if args.command == "run" else verify(args.directory), indent=2))


if __name__ == "__main__":
    main()
