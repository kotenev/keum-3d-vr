"""Frozen NOAA ozonesonde acquisition and independent ozone profile comparison.

This module imports no atmospheric solver. The fixed four-season Boulder pilot
compares real observations with a previously archived, unmatched initial-value
experiment. It cannot certify observational validation of that experiment or
the physical geometry. Raw observations are never used to fit model parameters.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import gzip
import hashlib
import json
import math
from pathlib import Path
import re
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = "keum.ozonesonde-benchmark.v1"
BASE = "https://gml.noaa.gov/aftp/data/ozwv/Ozonesonde/Boulder%2C%20Colorado/100%20Meter%20Average%20Files/"
FILES = ("bu809_2020_01_09_17.l100", "bu821_2020_04_01_21.l100",
         "bu842_2020_07_01_17.l100", "bu856_2020_10_07_18.l100")
MODEL_RECEIPT = "data/atmosphere_followup_2026-12-11/ode-controls/receipts/r8_dt2p5_rtol1e8.json"
MAX_SOURCE_BYTES = 2_000_000
K_BOLTZMANN = 1.380649e-23
MOLECULES_M2_PER_DU = 2.687e20
HEADER = "Level Press Alt Pottp Temp FtempV Hum Ozone Ozone Ozone Ptemp O3 # DN O3 Res O3 Uncert"
UNITS = "Num hPa km K C C % mPa ppmv atmcm C 10^11/cc DU %"


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def encoded(value):
    return (json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode()


def write_new(path, value):
    path = Path(path)
    raw = value if isinstance(value, bytes) else encoded(value)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        if path.read_bytes() != raw:
            raise ValueError(f"refusing to alter archived evidence: {path}")
    else:
        with path.open("xb") as stream:
            stream.write(raw)
    return {"sha256": sha(raw), "bytes": len(raw)}


def prepare(directory):
    directory = Path(directory)
    if directory.exists() and any(directory.iterdir()):
        raise ValueError("prepare requires an empty evidence directory")
    receipt_raw = (ROOT / MODEL_RECEIPT).read_bytes()
    receipt = json.loads(receipt_raw)
    plan = {
        "schema": SCHEMA,
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "selection": "First listed sounding by calendar date in January, April, July and October 2020 at Boulder; filename inventory inspected before data retrieval; no ozone values used in selection",
        "registration": "Local prospective freezing before selected raw-file acquisition; not externally registered or independently blinded",
        "station": "Boulder, Colorado",
        "sources": [{"filename": name, "url": BASE + name} for name in FILES],
        "model_receipt": {"path": MODEL_RECEIPT, "sha256": sha(receipt_raw),
                          "result_sha256": receipt["result_sha256"]},
        "model_context": "Archived 152-layer, 20-second AFGL midlatitude-winter initial-value experiment at fixed solar elevation 35 degrees; no date/site-matched meteorology",
        "comparison_policy": {
            "extrapolation_allowed": False,
            "observation_used_for_parameter_fitting": False,
            "uncertainty_imputation_allowed": False,
            "missing_values": "Reject affected observation intervals; do not bridge gaps",
            "total_column_claim_allowed": False,
            "observational_validation": False,
            "selection_changed_after_acquisition": False,
        },
        "references": [
            {"url": "https://gml.noaa.gov/data/dataset.php?item=bld-ozsondes", "purpose": "Boulder dataset and CC0 license"},
            {"url": "https://gml.noaa.gov/ozwv/ozsondes/", "purpose": "Instrument and residual ozone above balloon burst"},
            {"url": "https://acp.copernicus.org/articles/25/2895/2025/", "purpose": "Primary study using NOAA 100 m averaged profiles; matching and vertical resolution matter"},
        ],
    }
    write_new(directory / "plan.json", plan)
    return plan


def read_plan(directory):
    raw = (Path(directory) / "plan.json").read_bytes()
    plan = json.loads(raw)
    if (plan.get("schema") != SCHEMA or
            plan.get("sources") != [{"filename": name, "url": BASE + name} for name in FILES] or
            plan.get("model_receipt", {}).get("path") != MODEL_RECEIPT):
        raise ValueError("unsupported or changed source inventory")
    receipt_raw = (ROOT / MODEL_RECEIPT).read_bytes()
    if sha(receipt_raw) != plan["model_receipt"]["sha256"]:
        raise ValueError("archived model receipt changed")
    return plan, sha(raw)


def acquire(directory):
    directory = Path(directory)
    plan, plan_sha = read_plan(directory)
    target = directory / "acquisition.json"
    if target.exists():
        receipt = json.loads(target.read_bytes())
        if receipt.get("plan_sha256") != plan_sha:
            raise ValueError("acquisition plan changed")
        if ([{key: item[key] for key in ("filename", "url")} for item in receipt["sources"]]
                != plan["sources"]):
            raise ValueError("acquisition source inventory changed")
        for item in receipt["sources"]:
            if item["status"] == "acquired":
                raw = (directory / "raw" / item["filename"]).read_bytes()
                if sha(raw) != item["sha256"] or len(raw) != item["bytes"]:
                    raise ValueError("raw observation changed")
        return receipt
    rows = []
    for source in plan["sources"]:
        row = dict(source)
        try:
            request = Request(source["url"], headers={"User-Agent": "KEUM research ozone benchmark (public NOAA data)"})
            with urlopen(request, timeout=30) as response:
                raw = response.read(MAX_SOURCE_BYTES + 1)
                if len(raw) > MAX_SOURCE_BYTES:
                    raise ValueError("observation exceeds declared byte limit")
                row["resolved_url"] = response.url
                row["retrieved_at_utc"] = datetime.now(timezone.utc).isoformat()
                row["http_last_modified"] = response.headers.get("Last-Modified")
            row.update(write_new(directory / "raw" / source["filename"], raw))
            row["status"] = "acquired"
        except Exception as exc:
            row.update(status="acquisition_failed", error_type=type(exc).__name__, error=str(exc))
        rows.append(row)
        print(json.dumps({"filename": source["filename"], "status": row["status"]}), flush=True)
    receipt = {"schema": SCHEMA, "plan_sha256": plan_sha, "sources": rows}
    write_new(target, receipt)
    return receipt


def parse_l100(raw):
    """Parse the explicit NOAA SkySonde 100-m bin format, retaining QC failures.

    Reported number density is already an average and is used as such. p/(kT)
    from rounded averaged pressure and temperature is a unit cross-check only:
    a ratio of averages is not the average of a ratio.
    """
    text = raw.decode("utf-8-sig")
    if "Data are 0.10-km vertical averages centered on the listed altitudes." not in text:
        raise ValueError("100-m centered bin semantics are not declared")
    lines = text.splitlines()
    headers = [i for i, line in enumerate(lines) if " ".join(line.split()) == HEADER]
    if len(headers) != 1 or " ".join(lines[headers[0] + 1].split()) != UNITS:
        raise ValueError("unrecognized NOAA column order or units")
    metadata = {}
    for line in lines[:headers[0]]:
        if ":" in line:
            key, value = line.split(":", 1)
            if key.strip() in {"Station", "Station Height", "Latitude", "Longitude", "Flight Number",
                               "Launch Date", "Launch Time", "O3 Sonde ID", "Sonde Total O3"}:
                metadata[key.strip()] = value.strip()
    required = {"Station", "Station Height", "Latitude", "Longitude", "Flight Number", "Launch Date", "Launch Time"}
    if not required <= metadata.keys():
        raise ValueError("missing sounding identity or launch metadata")
    timestamp = datetime.strptime(metadata["Launch Date"] + " " + metadata["Launch Time"],
                                  "%d %B %Y %H:%M:%S GMT").replace(tzinfo=timezone.utc)
    station_height = float(metadata["Station Height"].split()[0])
    rows = []
    for line_number, line in enumerate(lines[headers[0] + 2:], start=headers[0] + 3):
        if not line.strip():
            continue
        parts = line.split()
        if len(parts) != 14:
            raise ValueError(f"line {line_number}: expected 14 numeric fields")
        values = [float(value) for value in parts]
        if not all(math.isfinite(value) for value in values):
            raise ValueError(f"line {line_number}: nonfinite input")
        level, pressure, height, _, temperature, _, _, partial_pressure, mixing_ratio, _, _, number, _, uncertainty = values
        if level != int(level) or not 0 <= height <= 100:
            raise ValueError("invalid level identity or altitude")
        altitude = height * 1000.
        if rows and altitude <= rows[-1]["altitude_m"]:
            raise ValueError("sounding altitude is not strictly increasing")
        issues = []
        # 999, 999.9, etc. denote unavailable fields in this source format.
        if not (0 <= number < 999 and 0 <= partial_pressure < 999 and 0 <= mixing_ratio < 999):
            issues.append("ozone_missing_or_invalid")
        if not (0 < pressure < 1100 and -150 < temperature < 80):
            issues.append("pressure_or_temperature_missing_or_invalid")
        if not (0 <= uncertainty < 999):
            issues.append("uncertainty_missing_or_invalid")
        n = None if "ozone_missing_or_invalid" in issues else number * 1e17
        independent_n = (partial_pressure * 1e-3 / (K_BOLTZMANN * (temperature + 273.15))
                         if n is not None and "pressure_or_temperature_missing_or_invalid" not in issues else None)
        rows.append({
            "source_line": line_number, "level": int(level), "altitude_m": altitude,
            "pressure_Pa": pressure * 100 if 0 < pressure < 1100 else None,
            "temperature_K": temperature + 273.15 if -150 < temperature < 80 else None,
            "O3_partial_pressure_Pa": partial_pressure * 1e-3 if n is not None else None,
            "O3_number_density_m3": n, "O3_reported_uncertainty_percent": uncertainty if 0 <= uncertainty < 999 else None,
            "independent_p_over_kT_m3": independent_n,
            "p_over_kT_relative_difference": ((independent_n - n) / n if n and independent_n is not None else None),
            "qc_issues": issues,
        })
    if len(rows) < 3:
        raise ValueError("fewer than three sounding levels")
    return {"metadata": metadata, "launch_time_utc": timestamp.isoformat(), "station_height_m": station_height,
            "latitude_deg": float(metadata["Latitude"]), "longitude_deg": float(metadata["Longitude"]),
            "raw_sha256": sha(raw), "rows": rows, "vertical_sampling": "100-m bin averages",
            "altitude_coordinate": "provider-reported altitude above sea level; GPS versus geopotential not specified in l100 header",
            "altitude_datum_matched_to_model": False,
            "uncertainty_coverage_factor": None,
            "uncertainty_note": "Percentages preserved from source; coverage factor and inter-bin covariance are not supplied in this file. No chi-square or significance claim is made."}


def model_bin_average(edges, values, lower, upper):
    """Exact overlap integration of the archived piecewise-constant cell means."""
    if (len(edges) != len(values) + 1 or len(values) < 1 or
            any(not math.isfinite(x) for x in [*edges, *values, lower, upper]) or
            any(b <= a for a, b in zip(edges, edges[1:])) or any(v < 0 for v in values)):
        raise ValueError("invalid model column")
    if lower < edges[0] or upper > edges[-1] or upper <= lower:
        raise ValueError("observation bin requires model extrapolation")
    column = math.fsum(max(0., min(b, upper) - max(a, lower)) * value
                       for a, b, value in zip(edges, edges[1:], values))
    return column / (upper - lower)


def compare_profile(profile, edges, values):
    rows = profile["rows"]
    bins, skipped = [], []
    for row in rows:
        z = row["altitude_m"]
        low, high = z - 50, z + 50
        reason = None
        if abs(z / 100 - round(z / 100)) > 1e-7:
            reason = "irregular_surface_bin_extent_not_declared"
        elif low < max(profile["station_height_m"], rows[0]["altitude_m"]) or high > rows[-1]["altitude_m"]:
            reason = "boundary_bin_not_fully_inside_reported_altitude_support"
        elif low < edges[0] or high > edges[-1]:
            reason = "outside_model_support"
        elif row["O3_number_density_m3"] is None:
            reason = "ozone_missing_or_invalid"
        if reason:
            skipped.append({"source_line": row["source_line"], "altitude_m": z, "reason": reason})
            continue
        model = model_bin_average(edges, values, low, high)
        observed = row["O3_number_density_m3"]
        bins.append({"altitude_m": z, "lower_m": low, "upper_m": high,
                     "observed_m3": observed, "model_m3": model, "model_minus_observed_m3": model - observed,
                     "reported_uncertainty_percent": row["O3_reported_uncertainty_percent"]})
    if not bins:
        raise ValueError("no complete, valid observed bins within model support")
    widths = [b["upper_m"] - b["lower_m"] for b in bins]
    observed_column = math.fsum(b["observed_m3"] * w for b, w in zip(bins, widths))
    model_column = math.fsum(b["model_m3"] * w for b, w in zip(bins, widths))
    if observed_column <= 0:
        raise ValueError("zero observed partial column cannot normalize differences")
    compared_depth = math.fsum(widths)
    return {
        "used_bins": len(bins), "skipped_bins": skipped,
        "lower_m": bins[0]["lower_m"], "upper_m": bins[-1]["upper_m"],
        "compared_depth_m": compared_depth,
        "missing_depth_inside_extent_m": bins[-1]["upper_m"] - bins[0]["lower_m"] - compared_depth,
        "observed_partial_column_m2": observed_column, "model_partial_column_m2": model_column,
        "observed_partial_column_DU": observed_column / MOLECULES_M2_PER_DU,
        "model_partial_column_DU": model_column / MOLECULES_M2_PER_DU,
        "normalized_mean_bias": (model_column - observed_column) / observed_column,
        "normalized_L1_profile_difference": math.fsum(abs(b["model_minus_observed_m3"]) * w
            for b, w in zip(bins, widths)) / observed_column,
        "RMS_profile_difference_m3": math.sqrt(math.fsum(b["model_minus_observed_m3"] ** 2 * w
            for b, w in zip(bins, widths)) / compared_depth),
        "total_column_comparison": False, "observational_validation": False, "bins": bins,
    }


def load_archived_model(plan):
    """Verify every original archive part, compressed and decompressed digests."""
    path = ROOT / plan["model_receipt"]["path"]
    receipt_raw = path.read_bytes()
    if sha(receipt_raw) != plan["model_receipt"]["sha256"]:
        raise ValueError("model receipt changed")
    receipt, directory = json.loads(receipt_raw), path.parent.parent
    parts = []
    for part in receipt["parts"]:
        target = (directory / part["path"]).resolve()
        if not target.is_relative_to(directory.resolve()):
            raise ValueError("external archive part path")
        raw = target.read_bytes()
        if len(raw) != part["bytes"] or sha(raw) != part["sha256"]:
            raise ValueError("model archive part bytes or digest changed")
        parts.append(raw)
    compressed = b"".join(parts)
    if len(compressed) != receipt["compressed_bytes"] or sha(compressed) != receipt["compressed_sha256"]:
        raise ValueError("model compressed archive changed")
    raw = gzip.decompress(compressed)
    if (len(raw) != receipt["result_bytes"] or sha(raw) != receipt["result_sha256"] or
            receipt["result_sha256"] != plan["model_receipt"]["result_sha256"]):
        raise ValueError("model result changed")
    full = json.loads(raw)
    return {"parameters": full["parameters"], "source_binding": full["source_binding"],
            "z_edges_m": full["grid"]["z_edges_m"],
            "initial_O3_m3": full["initial_concentrations_m3"]["O3"],
            "final_O3_m3": full["concentrations_m3"]["O3"],
            "original_result_sha256": receipt["result_sha256"]}


def analyze(directory, *, save=True):
    directory = Path(directory)
    plan, plan_sha = read_plan(directory)
    if not (directory / "acquisition.json").exists():
        raise ValueError("acquire the frozen sources before analysis")
    acquisition = acquire(directory)  # Existing receipts only: never a network request here.
    model = load_archived_model(plan)
    profiles = []
    for source in acquisition["sources"]:
        if source["status"] != "acquired":
            profiles.append({"filename": source["filename"], "status": source["status"]})
            continue
        profile = parse_l100((directory / "raw" / source["filename"]).read_bytes())
        expected = re.search(r"_(\d{4}_\d{2}_\d{2}_\d{2})\.l100$", source["filename"]).group(1)
        if datetime.fromisoformat(profile["launch_time_utc"]).strftime("%Y_%m_%d_%H") != expected:
            raise ValueError("sounding launch date/hour disagrees with frozen filename")
        comparisons = {state: compare_profile(profile, model["z_edges_m"], model[state + "_O3_m3"])
                       for state in ("initial", "final")}
        profiles.append({"filename": source["filename"], "source_url": source["url"], "status": "compared",
                         "profile": profile, "comparison": comparisons})
    report = {
        "schema": SCHEMA, "status": "completed", "plan_sha256": plan_sha,
        "analysis_source_sha256": sha(Path(__file__).read_bytes()),
        "acquisition_sha256": sha((directory / "acquisition.json").read_bytes()),
        "model_input": model, "profiles": profiles,
        "compared_profiles": sum(p["status"] == "compared" for p in profiles),
        "new_solver_calls": 0, "genuine_observational_data": True,
        "measurements_independent_of_model": True, "observational_validation": False,
        "method": {
            "observed_density": "Provider-reported O3 number density in 10^11 cm^-3, multiplied by 10^17 for m^-3; preserve supplied 100-m bin means",
            "model_mapping": "Exact overlap integrals of archived piecewise-constant cell means into fully supported 100-m observation bins",
            "altitude_comparison": "Reported-altitude alignment proxy; source l100 does not distinguish GPS from geopotential altitude, so the coordinate datum is not established as identical to model geometric height",
            "no_gap_filling": True, "no_extrapolation": True, "no_parameter_fitting": True,
            "molecules_m2_per_DU": MOLECULES_M2_PER_DU,
            "DU_reference": "https://www.weather.gov/media/epz/mesonet/CWOP-WMO8.pdf (Annex 16.A)",
            "uncertainty": "Reported percentages retained; no coverage factor, covariance, p-value, confidence interval or validation threshold inferred",
            "method_registration": "Source selection and model bytes fixed before retrieval; parser and bin-comparison method developed after inspecting source format",
        },
        "limitations": [
            "Four calendar-selected soundings at one station are a bounded pilot, not climate validation.",
            "The model is prescribed AFGL winter climatology and a 20-second initial-value run, not a meteorological simulation matched to the launch date.",
            "Only the measured, supported part of the column is compared; sonde total ozone includes an above-burst residual and is not substituted.",
            "Profile mismatch is descriptive. Agreement would not establish the model physics or a concave Earth.",
            "Temperature/pressure, aerosols, radiation, transport history and time-dependent boundary conditions remain unmatched.",
            "NOAA format documentation allows GPS or geopotential altitude; the selected l100 headers do not identify which one was used. This proxy does not silently convert or assume coordinate equivalence.",
        ],
    }
    if save:
        write_new(directory / "report.json", report)
        write_new(directory / "executed-analysis-sources" / Path(__file__).name, Path(__file__).read_bytes())
    return report


def verify(directory):
    directory = Path(directory)
    report = analyze(directory, save=False)
    if json.loads((directory / "report.json").read_bytes()) != report:
        raise ValueError("stored observation report differs from independently reread raw observations and model archive")
    if (directory / "executed-analysis-sources" / Path(__file__).name).read_bytes() != Path(__file__).read_bytes():
        raise ValueError("archived analysis implementation differs")
    return {"schema": SCHEMA, "verification_passed": True, "compared_profiles": report["compared_profiles"],
            "observational_validation": False, "new_solver_calls": 0, "new_network_requests": 0,
            "report_sha256": sha((directory / "report.json").read_bytes())}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("prepare", "acquire", "analyze", "verify"))
    parser.add_argument("--directory", required=True, type=Path)
    args = parser.parse_args(argv)
    result = globals()[args.command](args.directory)
    if args.command == "analyze":
        result = {"compared_profiles": result["compared_profiles"], "observational_validation": result["observational_validation"],
                  "summary": [{"filename": row["filename"], "launch": row["profile"]["launch_time_utc"],
                    **{key: row["comparison"]["final"][key] for key in ("lower_m", "upper_m", "observed_partial_column_DU", "model_partial_column_DU", "normalized_mean_bias", "normalized_L1_profile_difference")}}
                    for row in result["profiles"] if row["status"] == "compared"]}
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
