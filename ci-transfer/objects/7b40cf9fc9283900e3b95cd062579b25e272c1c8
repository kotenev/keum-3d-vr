"""Independent direct-column audit of the fixed NOAA minute and ±5 minutes.

No model execution, parameter fitting, time reselection or scientific pass/fail.
Column offsets below are transcribed from the NOAA README FORTRAN read order,
independently of research_tools.atmosphere_surfrad's parser implementation.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
from pathlib import Path
import statistics

BUNDLE = Path(__file__).resolve().parent
RAW_SHA = "40e5168044902068cb15f9ff7ef1263deeee099b63e2ac6e1a66223cf1e4a7ee"
README_SHA = "ed3e5c16f169a9def997877e6037735977f2761c9c3c39d493c8f3127e82f3a6"
TARGET = datetime(2020, 6, 21, 19, 0, tzinfo=timezone.utc)
FIELDS = {
    # One-based field numbers from the official free-format FORTRAN input list.
    "global_horizontal_W_m2": (9, 10),
    "upwelling_solar_W_m2": (11, 12),
    "direct_normal_W_m2": (13, 14),
    "diffuse_horizontal_W_m2": (15, 16),
    "par_reported_nominal_W_m2": (31, 32),
    "net_solar_W_m2": (33, 34),
}


def iso(value):
    return value.isoformat(timespec="seconds").replace("+00:00", "Z")


def summarize(values):
    mean = statistics.mean(values)
    deviation = statistics.pstdev(values)
    return {"minimum": min(values), "maximum": max(values), "mean": mean,
            "population_standard_deviation": deviation,
            "coefficient_of_variation": deviation/mean if mean > 0 else None,
            "maximum_absolute_adjacent_change": max(abs(b-a) for a, b in zip(values, values[1:])),
            "note": "Descriptive variability of the 11 minute means; not instrument uncertainty or a standard error."}


def main():
    raw = (BUNDLE/"noaa-surfrad/bon20173.dat").read_bytes()
    readme = (BUNDLE/"noaa-surfrad/README_SURFRAD.txt").read_bytes()
    assert hashlib.sha256(raw).hexdigest() == RAW_SHA
    assert hashlib.sha256(readme).hexdigest() == README_SHA
    rows = []
    for line_number, raw_line in enumerate(raw.decode("utf-8-sig").splitlines()[2:], 3):
        tokens = raw_line.split()
        assert len(tokens) == 48
        year, ordinal, month, day, hour, minute = map(int, tokens[:6])
        end = datetime(year, month, day, hour, minute, tzinfo=timezone.utc)
        assert end.timetuple().tm_yday == ordinal
        assert abs(float(tokens[6])-(hour+minute/60)) <= .00051
        if abs((end-TARGET).total_seconds()) > 300:
            continue
        zenith = float(tokens[7])
        values = {name: float(tokens[column-1]) for name, (column, flag) in FIELDS.items()}
        qc = {name: int(tokens[flag-1]) for name, (column, flag) in FIELDS.items()}
        assert all(flag == 0 for flag in qc.values())
        assert all(math.isfinite(value) and value != -9999.9 for value in values.values())
        direct_horizontal = values["direct_normal_W_m2"]*math.cos(math.radians(zenith))
        total = direct_horizontal+values["diffuse_horizontal_W_m2"]
        ghi = values["global_horizontal_W_m2"]
        assert total > 0 and ghi > 0
        rows.append({
            "source_line": line_number, "source_line_text": raw_line,
            "source_line_sha256_without_newline": hashlib.sha256(raw_line.encode()).hexdigest(),
            "time": {"start_utc": iso(end-timedelta(minutes=1)), "end_utc": iso(end),
                     "midpoint_utc": iso(end-timedelta(seconds=30))},
            "solar_zenith_deg_at_midpoint": zenith,
            "measured": values, "qc": qc,
            "derived": {
                "direct_horizontal_W_m2": direct_horizontal,
                "component_sum_global_horizontal_W_m2": total,
                "component_sum_minus_measured_global_W_m2": total-ghi,
                "closure_relative_to_measured_global": (total-ghi)/ghi,
                "diffuse_fraction_of_component_sum": values["diffuse_horizontal_W_m2"]/total,
                "beam_fraction_of_component_sum": direct_horizontal/total,
                "par_ppfd_umol_m2_s": values["par_reported_nominal_W_m2"]*4.6,
                "noaa_net_solar_plus_upwelling_W_m2": values["net_solar_W_m2"]+values["upwelling_solar_W_m2"],
                "component_sum_minus_noaa_derived_total_W_m2": total-(values["net_solar_W_m2"]+values["upwelling_solar_W_m2"]),
            },
        })
    assert len(rows) == 11
    assert all(_utc(b["time"]["end_utc"])-_utc(a["time"]["end_utc"]) == timedelta(minutes=1)
               for a, b in zip(rows, rows[1:]))
    selected = next(row for row in rows if row["time"]["end_utc"] == iso(TARGET))
    stored = json.loads((BUNDLE/"selected-observation.json").read_text())["sample"]
    assert selected["source_line"] == stored["source_line"] == 1143
    assert selected["time"]["end_utc"] == stored["time"]["end_utc"]
    assert selected["solar_zenith_deg_at_midpoint"] == stored["solar_zenith_deg_at_midpoint"] == 21.4
    assert selected["measured"]["par_reported_nominal_W_m2"] == stored["values"]["par"] == 216.8
    assert selected["derived"]["par_ppfd_umol_m2_s"] == 997.28
    statistics_by_field = {name: summarize([row["measured"][name] for row in rows]) for name in FIELDS}
    for name in selected["derived"]:
        statistics_by_field[name] = summarize([row["derived"][name] for row in rows])
    context = {
        "schema": "keum.surfrad-observation-context.v1",
        "analysis_kind": "post-comparison contextual audit with fixed symmetric window; no model run or fitting",
        "source_uri": "https://gml.noaa.gov/aftp/data/radiation/surfrad/bon/2020/bon20173.dat",
        "source_sha256": RAW_SHA,
        "documentation_uri": "https://gml.noaa.gov/aftp/data/radiation/surfrad/bon/README_SURFRAD.txt",
        "documentation_sha256": README_SHA,
        "documentation_locations": {"FORTRAN_column_order_lines": [147, 159], "UTC_and_interval_lines": [167, 178],
                                    "quantity_definitions_lines": [196, 216], "component_sum_processing_lines": [271, 279],
                                    "PAR_conversion_lines": [388, 401]},
        "column_audit": {"numbering": "one-based whitespace fields, excluding header lines",
                         "fields": {name: {"value_column": column, "qc_column": flag} for name, (column, flag) in FIELDS.items()},
                         "solar_zenith_column": 8, "date_time_columns": [1, 2, 3, 4, 5, 6, 7],
                         "independently_read_raw_row_matches_existing_selected_observation": True,
                         "local_timezone_conversion_applied": False,
                         "PAR_conversion": "PPFD = reported nominal PAR * 4.6"},
        "window": {"centre_end_utc": iso(TARGET), "end_time_offsets_minutes": [-5, 5], "record_count": 11,
                   "measurement_interval_union_start_utc": rows[0]["time"]["start_utc"],
                   "measurement_interval_union_end_utc": rows[-1]["time"]["end_utc"],
                   "all_six_channels_all_eleven_records_qc_zero": True},
        "method": {"direct_horizontal": "DNI * cos(midpoint solar zenith)",
                   "component_sum": "DNI * cos(midpoint solar zenith) + DHI",
                   "closure": "component_sum - measured GHI",
                   "closure_denominator": "measured GHI",
                   "diffuse_fraction_denominator": "component_sum",
                   "time_average_caveat": "The midpoint cosine times minute-mean DNI approximates the mean of their product. This is the documented NOAA component-sum convention; subminute covariance is unavailable.",
                   "noaa_derived_total_caveat": "net_solar + upwelling is a processed redundant check, not an independent extra instrument.",
                   "negative_values_clipped": False},
        "selected": selected, "records": rows, "descriptive_statistics": statistics_by_field,
        "interpretation": {
            "supported_radiative_description": "The selected minute and all ten neighbours are strongly diffuse-dominated with low direct-beam contributions.",
            "observed_temporal_variability": "Minute-mean global, direct and PAR values vary over the fixed window; magnitudes and adjacent changes are reported without a weather-category threshold.",
            "cloudiness_classification": "undetermined_without_independent_cloud_measurements",
            "compatible_explanation": "Substantial attenuation and redistribution of the direct beam is compatible with clouds, aerosol or their combination; these radiation channels alone do not identify their separate contributions.",
            "clear_sky_condition_verified": False,
            "instrument_failure_identified": False,
            "interpretation_limit": "Small component closure and QC=0 support consistency of these reported channels, not a sensor-calibration certificate or a retrieved cloud profile.",
        },
        "model_parameters_changed": False,
        "new_model_calculations": 0,
        "original_comparison_replaced": False,
        "observational_validation": False,
    }
    encoded = json.dumps(context, ensure_ascii=False, indent=2, allow_nan=False)+"\n"
    path = BUNDLE/"observation-context.json"
    if path.exists():
        assert path.read_text() == encoded
    else:
        path.write_text(encoded)
    print(json.dumps({"selected": selected["derived"], "statistics": statistics_by_field}, indent=2))


def _utc(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


if __name__ == "__main__":
    main()
