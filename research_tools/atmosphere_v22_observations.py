"""Frozen multi-day NOAA SURFRAD selection and reproducible model comparisons.

The pilot extends the historical day to explicit new dates without changing its
11-minute low-diffuse/stability thresholds. PAR never ranks a case. Selected
midpoint spectra remain proxies until time-mean and sensor response data exist.
Subcommands separate registration, acquisition, selection and model execution.
"""
from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
import gzip
import hashlib
import io
import json
import math
from pathlib import Path
import platform
import statistics
import time
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from .atmosphere_observations import canonical_sha256, read_json as _read_json
from .atmosphere_surfrad import parse_surfrad, make_par_plan, compare_par
from .atmosphere_v22_validation import clear_candidate, block_bootstrap

ROOT = Path(__file__).resolve().parents[1]
PLAN_SCHEMA = "keum.surfrad-multiday-plan.v1"
STATIONS = {"bon": "Bondville", "gwn": "Goodwin Creek"}
BASE = "https://gml.noaa.gov/aftp/data/radiation/surfrad"
DOCUMENTATION = "https://gml.noaa.gov/grad/surfrad/overview.html"
MAX_RAW_BYTES = 2_000_000


def read_json(path):
    return _read_json(Path(path))[0]


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _now():
    return datetime.now(timezone.utc).isoformat()


def _encoded(value):
    return (json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False)+"\n").encode()


def _write(path, value):
    path = Path(path)
    raw = value if isinstance(value, bytes) else _encoded(value)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        if path.read_bytes() != raw:
            raise ValueError(f"refusing to alter existing evidence: {path}")
    else:
        with path.open("xb") as stream:
            stream.write(raw)
    return {"bytes": len(raw), "sha256": _sha(raw)}


def _iso(value):
    return value.isoformat(timespec="seconds").replace("+00:00", "Z")


def _with_hash(value, key):
    value[key] = canonical_sha256(value)
    return value


def _verify(value, key):
    if not isinstance(value, dict):
        raise ValueError(f"{key}: object required")
    if value.get(key) != canonical_sha256({k: v for k, v in value.items() if k != key}):
        raise ValueError(f"{key} does not match content")


def default_plan():
    """Fixed calendar pilot; parameters are registered before acquiring these days."""
    sources = []
    for station in STATIONS:
        for offset in range(7):
            day = date(2020, 6, 23)+timedelta(days=offset)
            filename = f"{station}{day:%y}{day.timetuple().tm_yday:03}.dat"
            sources.append({"station_id": station, "station_name": STATIONS[station],
                            "date": day.isoformat(), "filename": filename,
                            "url": f"{BASE}/{station}/{day.year}/{filename}"})
    return _with_hash({
        "schema": PLAN_SCHEMA, "created_at_utc": _now(),
        "registration_kind": "local_plan_fixed_before_pilot_acquisition_and_selection; not independently registered or blinded",
        "source_design": "Two explicit stations and seven consecutive new calendar days; bounded pilot, not a representative climate sample",
        "sources": sources,
        "selection": {"center_zenith_min_deg": 30., "center_zenith_max_deg": 60.,
                      "window_offsets_minutes": list(range(-5, 6)),
                      "required_QC": 0, "minimum_GHI_W_m2": 1e-12,
                      "maximum_diffuse_fraction": .2, "maximum_absolute_closure_fraction_GHI": .03,
                      "maximum_population_GHI_CV": .03,
                      "ranking": ["minimum_center_zenith", "earliest_interval_end"],
                      "max_selected_per_station_day": 1,
                      "PAR_used_for_eligibility_or_ranking": False,
                      "PAR_QC_check_after_winner": True, "replace_failed_PAR_winner": False},
        "model_parameters": {"case": "clear", "geometry": "exterior", "duration_s": 0.,
                             "preillumination_s": 0., "end_solar_elevation_deg": None,
                             "uv_step_nm": 5., "visible_step_nm": 5., "vertical_refinement": 2,
                             "n_streams": 4, "direct_geometry": "spherical", "upper_boundary_screen": "reference_o2",
                             "aerosol_optical_depth_550": .05, "aerosol_angstrom": 1.3,
                             "aerosol_single_scattering_albedo": .94, "aerosol_asymmetry": .7,
                             "surface_albedo": .08, "solar_scale": 1., "cloud_liquid_water_g_m3": 0.},
        "allowed_observation_derived_model_inputs": ["solar_elevation_deg", "surface_altitude_m"],
        "bootstrap": {"blocks": "UTC calendar date across all stations", "resamples": 2000,
                      "seed": 20261209, "confidence": .95, "independence_between_days_established": False},
        "documentation_url": DOCUMENTATION, "scientific_acceptance_threshold": None,
        "observational_validation": False,
        "limitations": ["Thresholds originate in an earlier exploratory analysis, not a blind independent design.",
                        "Selecting low diffuse fraction does not establish cloud absence or measured aerosols.",
                        "Only geometry and altitude are observed model inputs; atmospheric profiles, aerosol and albedo remain prescribed.",
                        "A midpoint model spectrum is not the measured one-minute average, and sensor response/calibration uncertainties are absent.",
                        "No weather-dependent substitution, PAR fitting, criterion relaxation or deletion of failed days is allowed."]}, "plan_sha256")


def validate_plan(plan):
    _verify(plan, "plan_sha256")
    if plan.get("schema") != PLAN_SCHEMA:
        raise ValueError("unsupported observation plan")
    if not isinstance(plan.get("sources"), list) or not plan["sources"]:
        raise ValueError("explicit source list required")
    identities = set()
    for source in plan["sources"]:
        station = source.get("station_id")
        if station not in STATIONS or source.get("station_name") != STATIONS[station]:
            raise ValueError("unknown station identity")
        day = date.fromisoformat(source["date"])
        filename = f"{station}{day:%y}{day.timetuple().tm_yday:03}.dat"
        if source.get("filename") != filename or source.get("url") != f"{BASE}/{station}/{day.year}/{filename}":
            raise ValueError("source URL does not match station/day")
        identity = (station, day)
        if identity in identities:
            raise ValueError("duplicate station/day in plan")
        identities.add(identity)
    selection = plan["selection"]
    # These are explicit protocol versions, not arbitrary JSON claims. Future
    # criteria need a separate schema and registered plan, not a silent edit.
    if canonical_sha256(selection) != canonical_sha256(default_plan()["selection"]):
        raise ValueError("unsupported or altered selector contract")
    if canonical_sha256(plan.get("model_parameters")) != canonical_sha256(default_plan()["model_parameters"]):
        raise ValueError("unsupported or altered model contract")
    if canonical_sha256(plan.get("bootstrap")) != canonical_sha256(default_plan()["bootstrap"]):
        raise ValueError("unsupported or altered bootstrap contract")
    return plan


def validate_acquisition(plan, receipt):
    _verify(receipt, "receipt_sha256")
    if receipt.get("plan_sha256") != plan["plan_sha256"]:
        raise ValueError("acquisition source inventory differs from plan")
    rows = receipt.get("sources")
    if not isinstance(rows, list) or len(rows) != len(plan["sources"]):
        raise ValueError("acquisition source inventory differs from plan")
    for expected, row in zip(plan["sources"], rows):
        if any(row.get(key) != value for key, value in expected.items()):
            raise ValueError("acquisition station/date/URL differs from plan")
        if row.get("status") not in {"acquired", "acquisition_failed"}:
            raise ValueError("invalid acquisition status")
    return receipt


def acquire(plan, directory):
    """Retrieve only registered HTTPS NOAA paths; retain errors and exact bytes."""
    validate_plan(plan)
    directory = Path(directory)
    receipt_path = directory/"acquisition.json"
    if receipt_path.exists():
        receipt = read_json(receipt_path)
        validate_acquisition(plan, receipt)
        # Every retained input is verified on replay. Failed URLs remain failed;
        # retries must be recorded as another acquisition, never overwritten.
        for row in receipt["sources"]:
            if row["status"] == "acquired":
                read_source(directory, row)
        return receipt
    start = _now()
    def fetch(source):
        row = dict(source, started_at_utc=_now(), status="acquisition_failed")
        try:
            request = Request(source["url"], headers={"User-Agent": "KEUM-reproducible-SURFRAD-pilot/2.2"})
            with urlopen(request, timeout=45) as response:
                final = urlparse(response.url)
                if final.scheme != "https" or final.hostname != "gml.noaa.gov":
                    raise ValueError("response redirected outside the registered NOAA HTTPS host")
                raw = response.read(MAX_RAW_BYTES+1)
                if len(raw) > MAX_RAW_BYTES or not raw:
                    raise ValueError("daily source size outside declared bound")
                row.update(http_status=response.status, final_url=response.url,
                           headers={key: response.headers.get(key) for key in ("Content-Type", "Last-Modified", "ETag")})
            packed = gzip.compress(raw, compresslevel=9, mtime=0)
            relative = "raw/"+source["filename"]+".gz"
            stored = _write(directory/relative, packed)
            row.update(status="acquired", raw_bytes=len(raw), raw_sha256=_sha(raw),
                       path=relative, stored=stored)
        except Exception as exc:
            row["error"] = {"type": type(exc).__name__, "message": str(exc)}
        row["completed_at_utc"] = _now()
        return row
    with ThreadPoolExecutor(max_workers=3) as executor:
        rows = list(executor.map(fetch, plan["sources"]))
    receipt = _with_hash({"schema": "keum.surfrad-multiday-acquisition.v1", "started_at_utc": start,
                          "completed_at_utc": _now(), "plan_sha256": plan["plan_sha256"],
                          "sources": rows, "all_sources_acquired": all(r["status"] == "acquired" for r in rows)}, "receipt_sha256")
    _write(receipt_path, receipt)
    return receipt


def read_source(directory, row):
    expected = "raw/"+row["filename"]+".gz"
    if row.get("path") != expected:
        raise ValueError("invalid raw source path")
    path = Path(directory)/expected
    if path.stat().st_size != row["stored"]["bytes"] or path.stat().st_size > MAX_RAW_BYTES:
        raise ValueError("stored source size mismatch")
    packed = path.read_bytes()
    if _sha(packed) != row["stored"]["sha256"]:
        raise ValueError("stored source hash mismatch")
    with gzip.GzipFile(fileobj=io.BytesIO(packed)) as stream:
        raw = stream.read(MAX_RAW_BYTES+1)
    if len(raw) != row["raw_bytes"] or len(raw) > MAX_RAW_BYTES or _sha(raw) != row["raw_sha256"]:
        raise ValueError("raw source hash/size mismatch")
    return raw


def _selection_rows(raw, source):
    """Read only time, geometry and GHI/DNI/DHI columns; never PAR values/QC."""
    lines = raw.decode("utf-8-sig").splitlines()
    if len(lines) < 3 or lines[0].strip() != source["station_name"]:
        raise ValueError("station header differs from the planned station")
    header = lines[1].split()
    if len(header) != 6 or header[3:] != ["m", "version", "1"]:
        raise ValueError("unsupported station/header version")
    latitude, longitude, altitude = map(float, header[:3])
    if not (all(math.isfinite(v) for v in (latitude, longitude, altitude))
            and -90 <= latitude <= 90 and -180 <= longitude <= 180):
        raise ValueError("invalid station coordinates")
    records, previous = {}, None
    for number, line in enumerate(lines[2:], 3):
        fields = line.split()
        if len(fields) != 48:
            raise ValueError("daily row must have exactly 48 fields")
        year, jday, month, day, hour, minute = map(int, fields[:6])
        end = datetime(year, month, day, hour, minute, tzinfo=timezone.utc)
        decimal_time, zenith = map(float, fields[6:8])
        if (end.date().isoformat() != source["date"] or end.timetuple().tm_yday != jday
                or not math.isfinite(decimal_time) or abs(decimal_time-hour-minute/60) > .00051
                or not math.isfinite(zenith) or not 0 <= zenith <= 180
                or year < 2009 or (previous is not None and end <= previous)):
            raise ValueError("invalid time/day/geometry/order in registered daily source")
        values = {key: float(fields[index]) for key, index in (("ghi", 8), ("dni", 12), ("dhi", 14))}
        qc = {key: int(fields[index]) for key, index in (("ghi", 9), ("dni", 13), ("dhi", 15))}
        if not all(math.isfinite(v) for v in values.values()) or min(qc.values()) < 0:
            raise ValueError("nonfinite required measurement or negative QC")
        records[end] = {"end_utc": _iso(end), "zenith": zenith, **values, "qc": qc,
                        "line": number, "line_sha256": _sha(line.encode()), "raw_line": line}
        previous = end
    return records, {"name": source["station_name"], "latitude_deg_north": latitude,
                     "longitude_deg_east": longitude, "surface_altitude_m": altitude}


def select_daily(raw, source, selector):
    """Deterministic original-threshold screen, retaining all candidate failures."""
    records, station = _selection_rows(raw, source)
    evaluated, eligible, counts = [], [], Counter()
    for instant, center in records.items():
        if not selector["center_zenith_min_deg"] <= center["zenith"] <= selector["center_zenith_max_deg"]:
            continue
        window = [records.get(instant+timedelta(minutes=offset)) for offset in selector["window_offsets_minutes"]]
        failures, cv = [], None
        if any(row is None for row in window):
            failures.append("window_not_11_exact_minutes")
        else:
            for row in window:
                if not clear_candidate(row["dni"], row["dhi"], row["ghi"], row["zenith"],
                        all(flag == 0 for flag in row["qc"].values()),
                        min_ghi=selector["minimum_GHI_W_m2"], max_diffuse=selector["maximum_diffuse_fraction"],
                        max_closure=selector["maximum_absolute_closure_fraction_GHI"]):
                    failures.append("QC_or_nonnegative_flux_or_diffuse_or_closure")
                    break
            ghis = [row["ghi"] for row in window]
            mean = statistics.fmean(ghis)
            cv = statistics.pstdev(ghis)/mean if mean > 0 else None
            if cv is None or cv > selector["maximum_population_GHI_CV"]:
                failures.append("GHI_population_CV_above_0.03_or_undefined")
        entry = {"end_utc": center["end_utc"], "center_zenith": center["zenith"],
                 "GHI_CV": cv, "failed_criteria": failures, "eligible": not failures}
        evaluated.append(entry)
        counts.update(failures)
        if not failures:
            eligible.append(entry)
    eligible.sort(key=lambda row: (row["center_zenith"], row["end_utc"]))
    winner = None
    if eligible:
        entry = eligible[0]
        row = records[datetime.fromisoformat(entry["end_utc"].replace("Z", "+00:00"))]
        # The winner is final before these fields are read. Failed PAR does not
        # cause replacement with an easier observation.
        fields = row["raw_line"].split()
        par, qc = float(fields[30]), int(fields[31])
        good_par = math.isfinite(par) and par != -9999.9 and qc == 0
        winner = {**entry, "line": row["line"], "line_sha256": row["line_sha256"],
                  "PAR_nominal_W_m2": par if math.isfinite(par) else None,
                  "PAR_QC": qc, "PAR_passed": good_par,
                  "observed_PPFD_umol_m2_s": par*4.6 if good_par else None,
                  "replacement_after_PAR_check": False}
    return {"station": station, "records": len(records), "candidates": len(evaluated),
            "eligible": len(eligible), "failures_not_exclusive": dict(sorted(counts.items())),
            "all_candidates": evaluated, "eligible_rank_order": [r["end_utc"] for r in eligible],
            "selected": winner,
            "status": "no_eligible_case" if winner is None else ("selected" if winner["PAR_passed"] else "selected_PAR_QC_failed")}


def select(plan, directory):
    validate_plan(plan)
    directory = Path(directory)
    receipt = read_json(directory/"acquisition.json")
    validate_acquisition(plan, receipt)
    days = []
    for source in receipt["sources"]:
        day = {"station_id": source["station_id"], "date": source["date"], "url": source["url"],
               "filename": source["filename"], "raw_sha256": source.get("raw_sha256")}
        if source["status"] != "acquired":
            day.update(status="acquisition_failed", error=source.get("error"))
        else:
            raw = read_source(directory, source)
            try:
                day.update(select_daily(raw, source, plan["selection"]))
            except (ValueError, KeyError, UnicodeError) as exc:
                day.update(status="invalid_source", error={"type": type(exc).__name__, "message": str(exc)})
        days.append(day)
    report = _with_hash({"schema": "keum.surfrad-multiday-selection.v1", "plan_sha256": plan["plan_sha256"],
        "acquisition_receipt_sha256": receipt["receipt_sha256"], "days": days,
        "counts": dict(sorted(Counter(row["status"] for row in days).items())),
        "all_candidates_evaluated": sum(row.get("candidates", 0) for row in days),
        "all_eligible_windows": sum(row.get("eligible", 0) for row in days),
        "PAR_used_for_selection": False, "criteria_relaxed": False,
        "new_physical_solver_runs": 0, "observational_validation": False,
        "scientific_gate_passed": None}, "selection_sha256")
    _write(directory/"selection.json", report)
    return report


def verify_selection(plan, directory):
    """Cross-check winner/eligibility using the existing full-format NOAA parser.

    This independent arithmetic path uses explicit instrument columns decoded by
    atmosphere_surfrad and does not call clear_candidate or select_daily.
    """
    validate_plan(plan)
    directory = Path(directory)
    receipt = validate_acquisition(plan, read_json(directory/"acquisition.json"))
    report = read_json(directory/"selection.json")
    _verify(report, "selection_sha256")
    if report["plan_sha256"] != plan["plan_sha256"] or report["acquisition_receipt_sha256"] != receipt["receipt_sha256"]:
        raise ValueError("selector report belongs to different inputs")
    if [row["filename"] for row in report["days"]] != [row["filename"] for row in receipt["sources"]]:
        raise ValueError("selector source inventory differs from acquisition")
    sources = {row["filename"]: row for row in receipt["sources"]}
    checked = []
    for day in report["days"]:
        if day["status"] in {"acquisition_failed", "invalid_source"}:
            checked.append({"filename": day["filename"], "status": "not_verified_input_unavailable"})
            continue
        source = sources[day["filename"]]
        raw = read_source(directory, source)
        daily = parse_surfrad(raw, source_uri=source["url"], expected_sha256=source["raw_sha256"])
        records = {datetime.fromisoformat(r["time"]["end_utc"].replace("Z", "+00:00")): r for r in daily["records"]}
        eligible, candidates = [], 0
        for instant, center in records.items():
            zenith = center["solar_zenith_deg_at_midpoint"]
            if not 30 <= zenith <= 60:
                continue
            candidates += 1
            window = [records.get(instant+timedelta(minutes=offset)) for offset in range(-5, 6)]
            if any(row is None for row in window):
                continue
            allowed = True
            ghi_values = []
            for row in window:
                names = ("dw_solar", "direct_n", "diffuse")
                if any(row["qc"][name] != 0 or row["values"][name] is None for name in names):
                    allowed = False
                    break
                ghi, dni, dhi = [row["values"][name] for name in names]
                z = row["solar_zenith_deg_at_midpoint"]
                total = dni*math.cos(z*math.pi/180)+dhi
                if not (ghi >= 1e-12 and min(dni, dhi) >= 0 and 0 <= z < 90 and total > 0
                        and dhi/total <= .2 and abs(total-ghi)/ghi <= .03):
                    allowed = False
                    break
                ghi_values.append(ghi)
            if not allowed:
                continue
            mean = sum(ghi_values)/len(ghi_values)
            cv = math.sqrt(sum((value-mean)**2 for value in ghi_values)/len(ghi_values))/mean
            if cv <= .03:
                eligible.append((zenith, center["time"]["end_utc"]))
        expected = [end for zenith, end in sorted(eligible)]
        if expected != day["eligible_rank_order"] or candidates != day["candidates"]:
            raise ValueError("independent eligibility/ranking replay disagrees")
        if expected:
            selected = records[datetime.fromisoformat(expected[0].replace("Z", "+00:00"))]
            par = selected["values"]["par"]
            good = par is not None and selected["qc"]["par"] == 0
            if (day["selected"]["end_utc"] != expected[0]
                    or day["selected"]["PAR_passed"] != good
                    or day["selected"]["line_sha256"] != selected["source_line_sha256"]):
                raise ValueError("independent winner/PAR/source-line replay disagrees")
        checked.append({"filename": day["filename"], "raw_sha256": source["raw_sha256"],
                        "records": len(records), "candidates": candidates, "eligible": len(expected),
                        "status": "verified"})
    verification = _with_hash({"schema": "keum.surfrad-multiday-independent-replay.v1",
        "plan_sha256": plan["plan_sha256"], "selection_sha256": report["selection_sha256"],
        "sources": checked, "all_available_sources_verified": all(row["status"] == "verified" for row in checked),
        "new_physical_solver_runs": 0, "observational_validation": False}, "verification_sha256")
    _write(directory/"independent-selection-replay.json", verification)
    return verification


def model_tasks(plan, selection):
    from labs.concave.advanced.settings import Experiment
    tasks = []
    for day in selection["days"]:
        if day["status"] != "selected":
            continue
        selected = day["selected"]
        parameters = Experiment.from_dict({**plan["model_parameters"],
                       "solar_elevation_deg": 90-selected["center_zenith"],
                       "surface_altitude_m": day["station"]["surface_altitude_m"]}).to_dict()
        tasks.append({"id": day["station_id"]+"-"+day["date"], "filename": day["filename"],
                      "url": day["url"], "raw_sha256": day["raw_sha256"],
                      "end_utc": selected["end_utc"], "line_sha256": selected["line_sha256"],
                      "parameters": parameters})
    return tasks


def analysis_binding():
    paths = ("research_tools/atmosphere_v22_observations.py", "research_tools/atmosphere_v22_validation.py",
             "research_tools/atmosphere_surfrad.py", "research_tools/atmosphere_observations.py")
    hashes = {path: _sha((ROOT/path).read_bytes()) for path in paths}
    return {"files_sha256": hashes, "sha256": canonical_sha256(hashes)}


def freeze_model_plan(plan, directory):
    """Bind every selected task to current solver files before running any task."""
    from labs.concave.advanced.coupled import source_binding
    validate_plan(plan)
    directory = Path(directory)
    selection = select(plan, directory)
    tasks = model_tasks(plan, selection)
    value = _with_hash({"schema": "keum.surfrad-multiday-model-plan.v1", "created_at_utc": _now(),
                       "plan_sha256": plan["plan_sha256"], "selection_sha256": selection["selection_sha256"],
                       "source_binding": source_binding(), "analysis_binding": analysis_binding(), "tasks": tasks,
                       "fitting_performed": False, "scientific_acceptance_threshold": None,
                       "time_strategy": "midpoint_snapshot_proxy_for_interval_mean",
                       "observational_validation": False}, "model_plan_sha256")
    _write(directory/"model-plan.json", value)
    return value


def run_models(plan, directory):
    """Execute or byte-verified resume every frozen selected case; retain failure."""
    from labs.concave.advanced import artifacts
    from labs.concave.advanced.coupled import run_experiment, source_binding
    directory = Path(directory)
    validate_plan(plan)
    model_plan = read_json(directory/"model-plan.json")
    _verify(model_plan, "model_plan_sha256")
    selection = select(plan, directory)
    if model_plan["plan_sha256"] != plan["plan_sha256"] or model_plan["selection_sha256"] != selection["selection_sha256"]:
        raise ValueError("model plan is not bound to current plan/selection")
    if model_plan.get("analysis_binding") != analysis_binding():
        raise ValueError("analysis source changed after model registration")
    if model_plan["tasks"] != model_tasks(plan, selection):
        raise ValueError("model task list/parameters differ from frozen selected observations")
    if source_binding() != model_plan["source_binding"]:
        raise ValueError("solver source changed after model registration")
    receipt = validate_acquisition(plan, read_json(directory/"acquisition.json"))
    raw_sources = {r["filename"]: r for r in receipt["sources"]}
    records, comparisons = [], []
    for task in model_plan["tasks"]:
        path = directory/"results"/(task["id"]+".json.gz")
        record_path = directory/"records"/(task["id"]+".json")
        if record_path.exists():
            record = read_json(record_path)
            _verify(record, "record_sha256")
            if record["model_plan_sha256"] != model_plan["model_plan_sha256"] or record["task"] != task:
                raise ValueError("resume receipt belongs to a different task/plan")
            if record["status"] == "completed":
                packed = path.read_bytes()
                if _sha(packed) != record["result_gzip_sha256"]:
                    raise ValueError("stored model result changed")
                payload = gzip.decompress(packed)
                if _sha(payload) != record["result_raw_sha256"]:
                    raise ValueError("raw model result changed")
                result = json.loads(payload)
                artifacts.validate_experiment(result, expected_binding=model_plan["source_binding"], expected_parameters=task["parameters"])
                raw = read_source(directory, raw_sources[task["filename"]])
                daily = parse_surfrad(raw, source_uri=task["url"], expected_sha256=task["raw_sha256"])
                comparison = compare_par(daily, result, record["comparison_plan"])
                if comparison != record["comparison"]:
                    raise ValueError("resume comparison does not match saved physical fields")
                comparisons.append(comparison)
            records.append(record)
            continue
        record = {"task": task, "started_at_utc": _now(), "model_plan_sha256": model_plan["model_plan_sha256"]}
        started = time.monotonic()
        try:
            if (source_binding() != model_plan["source_binding"]
                    or analysis_binding() != model_plan["analysis_binding"]):
                raise ValueError("solver/analysis source changed between tasks")
            raw = read_source(directory, raw_sources[task["filename"]])
            daily = parse_surfrad(raw, source_uri=task["url"], expected_sha256=task["raw_sha256"])
            comparison_plan = make_par_plan(daily, task["end_utc"], task["parameters"],
                rationale=f"Frozen multi-day pilot {plan['plan_sha256']}; rank based only on GHI/DNI/DHI/QC/zenith before PAR check; prescribed inputs, no fitting")
            result = run_experiment(task["parameters"])
            artifacts.validate_experiment(result, expected_binding=model_plan["source_binding"], expected_parameters=task["parameters"])
            if (source_binding() != model_plan["source_binding"]
                    or analysis_binding() != model_plan["analysis_binding"]
                    or not result["diagnostics"]["source_unchanged_during_run"]):
                raise ValueError("solver source changed during model execution")
            comparison = compare_par(daily, result, comparison_plan)
            payload = _encoded(result)
            packed = gzip.compress(payload, compresslevel=9, mtime=0)
            _write(path, packed)
            record.update(status="completed", result_raw_bytes=len(payload), result_raw_sha256=_sha(payload),
                          result_gzip_sha256=_sha(packed), result_path=path.relative_to(directory).as_posix(),
                          comparison_plan=comparison_plan, comparison=comparison)
            comparisons.append(comparison)
        except Exception as exc:
            record.update(status="failed", error={"type": type(exc).__name__, "message": str(exc)})
        record.update(completed_at_utc=_now(), elapsed_s=time.monotonic()-started)
        _with_hash(record, "record_sha256")
        _write(record_path, record)
        records.append(record)
        print(json.dumps({"task": task["id"], "status": record["status"], "elapsed_s": record["elapsed_s"]}), flush=True)
    completed = [r for r in records if r["status"] == "completed"]
    statistic = None
    if completed:
        pairs = [(r["comparison"]["comparison"]["observed"], r["comparison"]["comparison"]["model"]) for r in completed]
        blocks = [r["task"]["end_utc"][:10] for r in completed]
        settings = plan["bootstrap"]
        statistic = block_bootstrap(pairs, blocks, resamples=settings["resamples"], confidence=settings["confidence"], seed=settings["seed"])
        statistic["comparison_kind"] = "descriptive_midpoint_proxies; not matched time-mean/sensor-response validation"
    summary = _with_hash({"schema": "keum.surfrad-multiday-model-summary.v1", "model_plan_sha256": model_plan["model_plan_sha256"],
        "planned_tasks": len(model_plan["tasks"]), "completed_tasks": len(completed),
        "failed_tasks": len(records)-len(completed), "task_receipt_hashes": [r["record_sha256"] for r in records],
        "statistics": statistic, "python": platform.python_version(),
        "observational_validation": False, "scientific_gate_passed": None,
        "fitting_performed": False, "historical_artifacts_modified": False}, "summary_sha256")
    _write(directory/"model-summary.json", summary)
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("plan", "acquire", "select", "verify-selection", "freeze-models", "run-models"))
    parser.add_argument("--directory", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.action == "plan":
        plan = default_plan()
        _write(args.directory/"plan.json", plan)
        print(json.dumps({"plan_sha256": plan["plan_sha256"], "sources": len(plan["sources"])}))
        return 0
    plan = read_json(args.directory/"plan.json")
    function = {"acquire": acquire, "select": select, "verify-selection": verify_selection, "freeze-models": freeze_model_plan, "run-models": run_models}[args.action]
    result = function(plan, args.directory)
    print(json.dumps({key: value for key, value in result.items() if key.endswith("sha256") or key in ("counts", "all_candidates_evaluated", "all_eligible_windows", "completed_tasks", "failed_tasks", "all_sources_acquired")}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
