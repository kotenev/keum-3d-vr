"""Replay the frozen exploratory selector; PAR is read only after ranking.

No network access or model execution occurs. The original observation and model
result are never changed. Existing output files must match exactly on replay.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
from pathlib import Path
import sys

BUNDLE = Path(__file__).resolve().parent
ROOT = BUNDLE.parents[2]
sys.path.insert(0, str(ROOT))
from research_tools.atmosphere_surfrad import make_par_plan, parse_surfrad, select_sample

EXPECTED_PLAN_SHA = "5a6b6da5107d3537078f089aa2892b786d9a13610fc0018bf0657082f62e633f"


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def canonical(value):
    return sha(json.dumps(value, sort_keys=True, separators=(",", ":"),
                          ensure_ascii=False, allow_nan=False).encode())


def write_new_or_identical(path, value):
    raw = (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)+"\n").encode()
    if path.exists():
        if path.read_bytes() != raw:
            raise RuntimeError(f"refusing to alter existing output: {path.name}")
    else:
        with path.open("xb") as handle:
            handle.write(raw)


def iso(value):
    return value.isoformat(timespec="seconds").replace("+00:00", "Z")


def selection_records(raw):
    """Independent NOAA one-based columns: SZA8,GHI9/10,DNI13/14,DHI15/16.

    PAR columns 31/32 are deliberately not parsed in this function. Exact raw
    lines are retained only for an auditable record after selection.
    """
    records = {}
    previous = None
    for line_number, line in enumerate(raw.decode("utf-8-sig").splitlines()[2:], 3):
        fields = line.split()
        if len(fields) != 48:
            raise ValueError(f"line {line_number}: expected 48 fields")
        year, day_of_year, month, day, hour, minute = map(int, fields[:6])
        end = datetime(year, month, day, hour, minute, tzinfo=timezone.utc)
        decimal_hour, zenith = map(float, fields[6:8])
        if (end.timetuple().tm_yday != day_of_year or
                abs(decimal_hour-hour-minute/60) > 0.00051 or
                not math.isfinite(zenith) or not 0 <= zenith <= 180 or
                (previous is not None and end <= previous)):
            raise ValueError(f"line {line_number}: invalid date, geometry or ordering")
        values = {name: float(fields[column-1])
                  for name, column in (("GHI", 9), ("DNI", 13), ("DHI", 15))}
        qc = {name: int(fields[column-1])
              for name, column in (("GHI", 10), ("DNI", 14), ("DHI", 16))}
        if not all(math.isfinite(v) for v in values.values()) or min(qc.values()) < 0:
            raise ValueError(f"line {line_number}: invalid required measurement or QC")
        direct_horizontal = values["DNI"]*math.cos(math.radians(zenith))
        total = values["DHI"]+direct_horizontal
        closure = total-values["GHI"]
        records[end] = {
            "end_utc": iso(end), "midpoint_utc": iso(end-timedelta(seconds=30)),
            "source_line": line_number, "source_line_sha256": sha(line.encode()),
            "raw_line": line, "solar_zenith_deg": zenith,
            "values_W_m2": values, "qc": qc,
            "direct_horizontal_W_m2": direct_horizontal,
            "component_total_W_m2": total,
            "diffuse_fraction": values["DHI"]/total if total else None,
            "closure_W_m2": closure,
            "closure_fraction_GHI": closure/values["GHI"] if values["GHI"] else None,
        }
        previous = end
    return records


def main():
    plan_bytes = (BUNDLE/"selector-plan.json").read_bytes()
    plan = json.loads(plan_bytes)
    registration = json.loads((BUNDLE/"selector-registration.json").read_bytes())
    digest = canonical({k: v for k, v in plan.items() if k != "selector_plan_sha256"})
    if digest != EXPECTED_PLAN_SHA or plan["selector_plan_sha256"] != digest:
        raise ValueError("selector plan does not match the pre-scan frozen rules")
    if sha(plan_bytes) != registration["plan_file_sha256"]:
        raise ValueError("selector plan bytes changed after registration")
    raw = (BUNDLE/plan["source"]["relative_path"]).read_bytes()
    if sha(raw) != plan["source"]["sha256"]:
        raise ValueError("source bytes differ from the frozen NOAA day")
    start_path = BUNDLE/"selector-execution-start.json"
    if not start_path.exists():
        write_new_or_identical(start_path, {
            "schema": "keum.surfrad-selector-execution.v1",
            "started_at_utc": datetime.now(timezone.utc).isoformat(),
            "selector_plan_sha256": digest,
            "selector_script_sha256": sha(Path(__file__).read_bytes()),
            "source_sha256": sha(raw), "model_snapshots_executed": 0,
        })
    records = selection_records(raw)
    evaluated, eligible, failure_counts = [], [], Counter()
    for center, record in records.items():
        if not 30 <= record["solar_zenith_deg"] <= 60:
            continue
        window = [records.get(center+timedelta(minutes=offset)) for offset in range(-5, 6)]
        failures = []
        cv = None
        if any(row is None for row in window):
            failures.append("window_not_11_exact_minutes")
        else:
            if any(row["qc"][name] != 0 for row in window for name in ("GHI", "DNI", "DHI")):
                failures.append("nonzero_required_QC")
            if any(row["values_W_m2"]["GHI"] <= 0 for row in window):
                failures.append("GHI_not_positive")
            if any(row["diffuse_fraction"] is None or row["diffuse_fraction"] > 0.20 for row in window):
                failures.append("diffuse_fraction_above_0.20_or_undefined")
            if any(row["closure_fraction_GHI"] is None or abs(row["closure_fraction_GHI"]) > 0.03 for row in window):
                failures.append("absolute_closure_fraction_above_0.03_or_undefined")
            values = [row["values_W_m2"]["GHI"] for row in window]
            mean = sum(values)/11
            cv = math.sqrt(sum((value-mean)**2 for value in values)/11)/mean if mean > 0 else None
            if cv is None or cv > 0.03:
                failures.append("GHI_population_CV_above_0.03_or_undefined")
        entry = {
            "end_utc": iso(center), "source_line": record["source_line"],
            "center_solar_zenith_deg": record["solar_zenith_deg"],
            "GHI_population_CV": cv, "eligible": not failures,
            "failed_criteria": failures,
        }
        evaluated.append(entry)
        failure_counts.update(failures)
        if not failures:
            eligible.append(entry)
    eligible.sort(key=lambda row: (row["center_solar_zenith_deg"], row["end_utc"]))
    report = {
        "schema": "keum.surfrad-clear-condition-selection.v1",
        "selector_plan_sha256": digest,
        "source_sha256": sha(raw), "source_record_count": len(records),
        "center_candidates_evaluated": len(evaluated), "eligible_count": len(eligible),
        "failed_criteria_counts_not_exclusive": dict(sorted(failure_counts.items())),
        "all_candidates": evaluated,
        "eligible_rank_order": [row["end_utc"] for row in eligible],
        "PAR_used_in_selection": False, "criteria_relaxed": False,
        "observational_validation": False,
        "interpretation": "Exploratory low-diffuse, stable-GHI condition screen; not an independent holdout or proof of cloud absence.",
        "status": "no_eligible_case", "selected": None,
    }
    if eligible:
        winner = eligible[0]
        center = datetime.fromisoformat(winner["end_utc"].replace("Z", "+00:00"))
        selected = records[center]
        # This is the first read of PAR, after the winner has been fixed.
        fields = selected["raw_line"].split()
        par, par_qc = float(fields[30]), int(fields[31])
        par_passed = par_qc == 0 and math.isfinite(par) and par != -9999.9
        window = [records[center+timedelta(minutes=offset)] for offset in range(-5, 6)]
        report["selected"] = {
            **winner, "record": selected, "window": window,
            "PAR_check_performed_only_after_ranking": True,
            "PAR_nominal_W_m2": par if math.isfinite(par) else None,
            "PAR_QC": par_qc, "PAR_check_passed": par_passed,
            "alternative_selected_after_PAR_check": False,
        }
        report["status"] = "eligible_case_selected" if par_passed else "selected_case_PAR_QC_failed"
        if par_passed:
            daily = parse_surfrad(raw, source_uri=plan["source"]["uri"],
                                   expected_sha256=plan["source"]["sha256"])
            sample = select_sample(daily, winner["end_utc"])
            parameters = json.loads((BUNDLE.parent/"parameters.json").read_bytes())
            parameters["solar_elevation_deg"] = 90-selected["solar_zenith_deg"]
            rationale = (
                f"Exploratory selection fixed by selector plan {digest} after analysis of the retained first case. "
                "Selected minimum solar zenith among all centers meeting the complete 11-minute QC, low diffuse fraction, closure and GHI variability rules; earliest UTC breaks ties. "
                "PAR was not used for eligibility or ranking and was QC-checked only after selecting the winner. "
                "Only solar_elevation_deg changes relative to the original prescribed clear-atmosphere parameters; no fitting and no threshold relaxation. "
                "A fresh source binding must be confirmed before execution."
            )
            comparison_plan = make_par_plan(daily, winner["end_utc"], parameters, rationale=rationale)
            write_new_or_identical(BUNDLE/"parameters.json", parameters)
            write_new_or_identical(BUNDLE/"plan.json", comparison_plan)
            write_new_or_identical(BUNDLE/"selected-observation.json", sample)
    report["selection_report_sha256"] = canonical(report)
    write_new_or_identical(BUNDLE/"selection-report.json", report)
    print(json.dumps({
        "status": report["status"], "candidate_count": len(evaluated),
        "eligible_count": len(eligible), "selected_utc": eligible[0]["end_utc"] if eligible else None,
        "selected_zenith": eligible[0]["center_solar_zenith_deg"] if eligible else None,
        "PAR_QC_after_selection": report["selected"]["PAR_QC"] if eligible else None,
        "selection_report_sha256": report["selection_report_sha256"],
    }, indent=2))


if __name__ == "__main__":
    main()
