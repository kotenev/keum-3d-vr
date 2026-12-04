"""Frozen, auditable execution of the proposed plant protocols; no new observations.

Real analysis requires completed laboratory/pilot specifications and a frozen
cohort. Synthetic fixtures exercise software only. Hashes establish byte identity,
not the authenticity of biological measurements or external preregistration.
"""
import argparse
from collections import Counter
from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import random
import secrets
import sys

if __package__:
    from .research_dynamics import (GOLDEN_ANGLE_DEGREES, bootstrap_mean_interval,
                                   interval_decision, plant_golden_error, sector_contrast)
else:
    from research_dynamics import (GOLDEN_ANGLE_DEGREES, bootstrap_mean_interval,
                                  interval_decision, plant_golden_error, sector_contrast)


ROOT = Path(__file__).resolve().parents[1]
SOURCE_PATH = ROOT / "data/research_dynamics_evidence_2026-12-03.json"
PROTOCOL_SCHEMA = "keum.empirical.execution_protocol.v1"
MANIFEST_SCHEMA = "keum.empirical.frozen_manifest.v1"
DATA_SCHEMA = "keum.empirical.measurements.v1"
ALLOCATION_SCHEMA = "keum.empirical.private_allocation.v1"
REPORT_SCHEMA = "keum.empirical.analysis.v1"
RANDOMIZATION_METHOD = "balanced_pair_orientation_within_fixed_blocks.v1"
LAB_FIELDS = (
    "laboratory_id", "responsible_experimenter",
    "line_verification_method", "developmental_stage_definition", "medium_formulation",
    "illumination_intensity_and_units", "microscope_and_objective", "excitation_emission_settings",
    "exposure_and_gain", "registration_method_and_version", "segmentation_method_and_version",
    "background_calibration_method", "solvent_identity_and_final_concentration", "pairing_procedure",
    "annotation_blinding_procedure", "allocation_custodian", "measurement_lock_procedure",
)
PILOT_CHECKS = ("imaging_viability_passed", "solvent_media_compatibility_passed", "declared_stage_feasible")
UNKNOWN = {"", "todo", "tbd", "unknown", "pending", "n/a", "none", "null", "not supplied", "неизвестно"}
PUBLIC_MANIFEST_FIELDS = {"schema", "status", "mode", "created_at", "protocol", "protocol_sha256",
                          "implementation_files_sha256", "runtime", "allocation_commitment_sha256", "scope", "manifest_sha256"}


class ProtocolError(ValueError):
    pass


def _closed_fields(value, allowed, label, *, required=()):
    if not isinstance(value, dict):
        raise ProtocolError(label + " must be an object")
    unknown = set(value) - set(allowed)
    if unknown:
        raise ProtocolError(label + " contains unknown fields: " + ", ".join(sorted(map(str, unknown))))
    missing = set(required) - set(value)
    if missing:
        raise ProtocolError(label + " is missing fields: " + ", ".join(sorted(missing)))


def canonical_sha256(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                    separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def file_sha256(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _number(value, name, low=None, high=None):
    try:
        finite = math.isfinite(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else False
    except (TypeError, ValueError, OverflowError):
        finite = False
    if not finite:
        raise ProtocolError(name + " must be a finite JSON number")
    if low is not None and value < low or high is not None and value > high:
        raise ProtocolError(name + " is outside its registered range")
    return float(value)


def _text(value, name, *, real=False):
    if not isinstance(value, str) or value.strip().casefold() in UNKNOWN:
        raise ProtocolError(name + " must be specified")
    if real and "synthetic" in value.casefold():
        raise ProtocolError(name + " contains a synthetic placeholder in a real protocol")
    return value.strip()


def _utc(value, name):
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, TypeError, ValueError) as error:
        raise ProtocolError(name + " must be an ISO-8601 timestamp with timezone") from error
    if parsed.tzinfo is None or parsed.utcoffset() != timedelta(0):
        raise ProtocolError(name + " must use UTC with explicit timezone")
    return parsed


def _stamp(value):
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def utcnow():
    return datetime.now(timezone.utc)


def _unique_pairs(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise ProtocolError("duplicate JSON key: " + key)
        out[key] = value
    return out


def load_json(path):
    def constant(value):
        raise ProtocolError("nonfinite JSON value: " + value)

    def finite_float(value):
        number = float(value)
        if not math.isfinite(number):
            raise ProtocolError("nonfinite JSON number")
        return number
    return json.loads(Path(path).read_text(encoding="utf-8"), object_pairs_hook=_unique_pairs,
                      parse_constant=constant, parse_float=finite_float)


def _source():
    return load_json(SOURCE_PATH)


def fixed_design():
    source = _source()
    defaults = source["protocol_defaults"]
    hypotheses = {row["id"]: row["protocol"] for row in source["hypotheses"]
                  if row["kind"] == "empirical_hypothesis"}
    angle = hypotheses["BIO-GOLDEN-ANGLE-COHORT"]
    contrast = hypotheses["BIO-AUXIN-CONTRAST"]
    return {
        "population": defaults["population"], "growth": defaults["proposed_growth_conditions"],
        "pilot_plants": defaults["technical_pilot"]["plants"], "pilot_max_angle_error_degrees": 2,
        "angles": {key: angle[key] for key in (
            "n_plants", "blocks", "plants_per_block", "imaging_interval_hours", "maximum_observation_days",
            "baseline_increments", "outcome_increments", "threshold_degrees", "direction")},
        "contrast": {**{key: contrast[key] for key in (
            "n_pairs", "n_plants", "blocks", "pairs_per_block", "treatment_micromolar", "duration_hours",
            "angular_sectors", "minimum_effect", "direction")}, "injury_fraction_limit": 0.1},
        "statistics": {"resamples": defaults["resamples"], "seed": defaults["seed"],
                       "confidence": defaults["interval_confidence"], "stratified": True},
        "missing_primary_policy": "inconclusive_without_replacement_or_complete_case_inference",
    }


def protocol_template(mode="real"):
    if mode not in {"real", "synthetic"}:
        raise ProtocolError("mode must be real or synthetic")
    return {"schema": PROTOCOL_SCHEMA, "protocol_id": "DYN-BIO-PROTOCOL-v1-execution",
            "mode": mode, "source_evidence_sha256": file_sha256(SOURCE_PATH), "design": fixed_design(),
            "laboratory": {**dict.fromkeys(LAB_FIELDS), "same_vehicle_in_both_arms": None,
                           "maximum_pair_size_difference_fraction": None,
                           "contrast_capture_tolerance_minutes": None},
            "pilot": {"plant_ids": [], "completed_at": None, "report": {"path": None, "sha256": None},
                      "angular_error_bound_degrees": None, **dict.fromkeys(PILOT_CHECKS),
                      "registered_design_changed": False},
            "cohorts": {"blocks": ["block-1", "block-2", "block-3"],
                        "angle_plants": [], "contrast_pairs": []},
            "randomization": {"method": RANDOMIZATION_METHOD,
                              "allocation_file_policy": "custodian_only_until_measurements_locked"},
            "observations_collected_by_template": 0,
            "scope": "Prospective operational template. Empty specifications block real execution; no experiment performed."}


def _file_reference(ref, data_root, name):
    if not isinstance(ref, dict):
        raise ProtocolError(name + " requires a file provenance object")
    relative = _text(ref.get("path"), name + " path")
    path = Path(relative)
    root = Path(data_root).resolve()
    resolved = (root / path).resolve()
    if path.is_absolute() or ".." in path.parts or not resolved.is_relative_to(root):
        raise ProtocolError(name + " path must stay inside the supplied data directory")
    if not resolved.is_file() or resolved.stat().st_size == 0:
        raise ProtocolError(name + " file is missing or empty")
    if ref.get("sha256") != file_sha256(resolved):
        raise ProtocolError(name + " file SHA-256 differs")
    return ref["sha256"]


def _rosters(protocol):
    cohorts = protocol.get("cohorts", {})
    if not isinstance(cohorts, dict):
        raise ProtocolError("cohorts must be an object")
    blocks = cohorts.get("blocks")
    if not isinstance(blocks, list) or len(blocks) != 3 or len(set(map(str, blocks))) != 3:
        raise ProtocolError("exactly three unique fixed blocks are required")
    for block in blocks:
        _text(block, "block ID")
    plants = cohorts.get("angle_plants")
    pairs = cohorts.get("contrast_pairs")
    if not isinstance(plants, list) or len(plants) != 48 or not isinstance(pairs, list) or len(pairs) != 48:
        raise ProtocolError("freeze requires exactly 48 angle plants and 48 matched pairs")
    plant_map, pair_map, all_plants = {}, {}, set()
    angle_blocks, pair_blocks = Counter(), Counter()
    for row in plants:
        if not isinstance(row, dict) or set(row) != {"id", "block"}:
            raise ProtocolError("angle roster rows require only id and block")
        cid = _text(row["id"], "plant ID")
        if cid in all_plants or row["block"] not in blocks:
            raise ProtocolError("duplicate plant or unknown angle block")
        all_plants.add(cid); plant_map[cid] = row; angle_blocks[row["block"]] += 1
    maximum = _number(protocol["laboratory"].get("maximum_pair_size_difference_fraction"),
                      "maximum pair size difference", 0, 1)
    pair_fields = {"id", "block", "plant_a", "plant_b", "matching_batch", "size_a", "size_b", "size_unit"}
    for row in pairs:
        if not isinstance(row, dict) or set(row) != pair_fields:
            raise ProtocolError("pair roster must fix IDs, block, batch, both pretreatment sizes and units")
        cid = _text(row["id"], "pair ID")
        if cid in pair_map or row["block"] not in blocks:
            raise ProtocolError("duplicate pair or unknown pair block")
        _text(row["matching_batch"], "matching batch"); _text(row["size_unit"], "meristem size unit")
        sizes = [_number(row[key], key, 0) for key in ("size_a", "size_b")]
        if min(sizes) <= 0 or abs(sizes[0] - sizes[1]) / max(sizes) > maximum:
            raise ProtocolError("pair violates the frozen pretreatment size-matching specification")
        for key in ("plant_a", "plant_b"):
            plant = _text(row[key], "paired plant ID")
            if plant in all_plants:
                raise ProtocolError("one biological plant cannot occur in two units or cohorts")
            all_plants.add(plant)
        pair_map[cid] = row; pair_blocks[row["block"]] += 1
    if angle_blocks != Counter({block: 16 for block in blocks}) or pair_blocks != Counter({block: 16 for block in blocks}):
        raise ProtocolError("each of the three blocks must contain exactly 16 plants and 16 pairs")
    return blocks, plant_map, pair_map, all_plants


def protocol_blockers(protocol, data_root):
    problems = []
    if not isinstance(protocol, dict) or protocol.get("schema") != PROTOCOL_SCHEMA:
        return ["unsupported execution protocol schema"]
    expected_fields = {"schema", "protocol_id", "mode", "source_evidence_sha256", "design", "laboratory", "pilot",
                       "cohorts", "randomization", "observations_collected_by_template", "scope"}
    if set(protocol) != expected_fields:
        problems.append("unexpected or missing top-level protocol fields")
    if type(protocol.get("observations_collected_by_template")) is not int or protocol["observations_collected_by_template"] != 0:
        problems.append("the software template has collected zero observations")
    real = protocol.get("mode") == "real"
    if protocol.get("mode") not in {"real", "synthetic"}:
        problems.append("mode must be real or synthetic")
    if protocol.get("source_evidence_sha256") != file_sha256(SOURCE_PATH):
        problems.append("source evidence snapshot changed; version and review the protocol")
    try:
        if canonical_sha256(protocol.get("design")) != canonical_sha256(fixed_design()):
            problems.append("registered design, thresholds or bootstrap settings were altered")
    except (TypeError, ValueError):
        problems.append("registered design is not finite JSON")
    lab = protocol.get("laboratory", {})
    if not isinstance(lab, dict):
        lab = {}
    for key in LAB_FIELDS:
        try:
            _text(lab.get(key), "laboratory." + key, real=real)
        except ProtocolError as error:
            problems.append(str(error))
    if lab.get("same_vehicle_in_both_arms") is not True:
        problems.append("same solvent and final concentration in both arms must be confirmed")
    for key, low, high in (("maximum_pair_size_difference_fraction", 0, 1),
                           ("contrast_capture_tolerance_minutes", 0, 0)):
        try:
            _number(lab.get(key), key, low, high)
        except ProtocolError as error:
            problems.append(str(error))
    pilot = protocol.get("pilot", {})
    if not isinstance(pilot, dict):
        pilot = {}
    ids = pilot.get("plant_ids")
    if not isinstance(ids, list) or len(ids) != 12 or any(not isinstance(i, str) or not i.strip() for i in ids) or len(set(map(str, ids))) != 12:
        problems.append("12 distinct technical-pilot plant IDs must be recorded")
    for key in PILOT_CHECKS:
        if pilot.get(key) is not True:
            problems.append("technical pilot must pass " + key)
    if pilot.get("registered_design_changed") is not False:
        problems.append("changed registered design requires a new preregistered version")
    try:
        _number(pilot.get("angular_error_bound_degrees"), "pilot angular error bound", 0, 2)
        _utc(pilot.get("completed_at"), "pilot completion")
        _file_reference(pilot.get("report"), data_root, "pilot report")
    except ProtocolError as error:
        problems.append(str(error))
    if protocol.get("randomization") != {"method": RANDOMIZATION_METHOD,
                                          "allocation_file_policy": "custodian_only_until_measurements_locked"}:
        problems.append("randomization and allocation concealment contract differs")
    try:
        _, _, _, all_plants = _rosters(protocol)
        if isinstance(ids, list) and all_plants.intersection(str(i) for i in ids):
            problems.append("technical-pilot plants cannot enter either confirmatory cohort")
    except (ProtocolError, KeyError, TypeError) as error:
        problems.append(str(error))
    return problems


def _allocation(protocol, seed, created_at):
    if isinstance(seed, bool) or not isinstance(seed, int) or seed < 0:
        raise ProtocolError("randomization seed must be a nonnegative integer")
    blocks, _, pairs, _ = _rosters(protocol)
    generator = random.Random(seed)
    assignments = {}
    for block in sorted(blocks):
        orientations = [True] * 8 + [False] * 8
        generator.shuffle(orientations)
        for cid, a_is_npa in zip(sorted(cid for cid, row in pairs.items() if row["block"] == block), orientations):
            pair = pairs[cid]
            assignments[cid] = {pair["plant_a"]: "NPA" if a_is_npa else "vehicle",
                                pair["plant_b"]: "vehicle" if a_is_npa else "NPA"}
    return {"schema": ALLOCATION_SCHEMA, "mode": protocol["mode"], "created_at": created_at,
            "method": RANDOMIZATION_METHOD, "seed": seed, "assignments": assignments,
            "handling": "private custodian file; release to analyst only after measurement lock"}


def implementation_hashes():
    return {"concept_engine/empirical_protocol.py": file_sha256(Path(__file__)),
            "concept_engine/research_dynamics.py": file_sha256(ROOT / "concept_engine/research_dynamics.py")}


def freeze_protocol(protocol, data_root, *, seed=None, synthetic_created_at=None):
    blockers = protocol_blockers(protocol, data_root)
    if blockers:
        raise ProtocolError("Cannot freeze: " + "; ".join(blockers))
    if synthetic_created_at is not None and protocol["mode"] != "synthetic":
        raise ProtocolError("backdated timestamps are available for synthetic fixtures only")
    created = _utc(synthetic_created_at, "synthetic freeze") if synthetic_created_at else utcnow()
    if _utc(protocol["pilot"]["completed_at"], "pilot completion") >= created:
        raise ProtocolError("pilot must finish before protocol freeze")
    allocation = _allocation(protocol, secrets.randbits(128) if seed is None else seed, _stamp(created))
    body = {"schema": MANIFEST_SCHEMA, "status": "frozen", "mode": protocol["mode"],
            "created_at": _stamp(created), "protocol": protocol, "protocol_sha256": canonical_sha256(protocol),
            "implementation_files_sha256": implementation_hashes(),
            "runtime": {"python": sys.version.split()[0], "randomization": "random.Random.shuffle",
                        "bootstrap": "research_dynamics.bootstrap_mean_interval"},
            "allocation_commitment_sha256": canonical_sha256(allocation),
            "scope": "Local prospective byte commitment; not external preregistration or authentication of observations"}
    return {**body, "manifest_sha256": canonical_sha256(body)}, allocation


def validate_public_manifest(manifest, data_root):
    """Validate the public freeze without requesting or revealing allocation.

    This verifies the commitment's public binding only. Private assignment
    reproduction remains mandatory in validate_manifest and analyze.
    """
    if not isinstance(manifest, dict) or manifest.get("schema") != MANIFEST_SCHEMA or manifest.get("status") != "frozen":
        raise ProtocolError("analysis requires a successfully frozen manifest")
    _closed_fields(manifest, PUBLIC_MANIFEST_FIELDS, "public manifest", required=PUBLIC_MANIFEST_FIELDS)
    runtime_fields = {"python", "randomization", "bootstrap"}
    _closed_fields(manifest["runtime"], runtime_fields, "public manifest runtime", required=runtime_fields)
    for key in runtime_fields:
        _text(manifest["runtime"][key], "public manifest runtime." + key)
    _text(manifest["scope"], "public manifest scope")
    body = {key: value for key, value in manifest.items() if key != "manifest_sha256"}
    if manifest.get("manifest_sha256") != canonical_sha256(body):
        raise ProtocolError("frozen manifest SHA-256 differs")
    protocol = manifest.get("protocol")
    if manifest.get("protocol_sha256") != canonical_sha256(protocol):
        raise ProtocolError("protocol snapshot SHA-256 differs")
    # Public inputs must not accidentally embed assignments in an ignored
    # extension field while being presented as a pre-disclosure manifest.
    if not isinstance(protocol, dict):
        raise ProtocolError("public protocol snapshot must be an object")
    _closed_fields(protocol.get("laboratory"), set(LAB_FIELDS) | {"same_vehicle_in_both_arms",
        "maximum_pair_size_difference_fraction", "contrast_capture_tolerance_minutes"}, "public protocol laboratory")
    _closed_fields(protocol.get("pilot"), {"plant_ids", "completed_at", "report", "angular_error_bound_degrees",
        "registered_design_changed", *PILOT_CHECKS}, "public protocol pilot")
    _closed_fields(protocol["pilot"].get("report"), {"path", "sha256"}, "public pilot report")
    _closed_fields(protocol.get("cohorts"), {"blocks", "angle_plants", "contrast_pairs"}, "public protocol cohorts")
    _text(protocol.get("protocol_id"), "public protocol ID")
    _text(protocol.get("scope"), "public protocol scope")
    blockers = protocol_blockers(protocol, data_root)
    if blockers:
        raise ProtocolError("Frozen protocol is blocked: " + "; ".join(blockers))
    if manifest.get("mode") != protocol["mode"] or manifest.get("implementation_files_sha256") != implementation_hashes():
        raise ProtocolError("frozen mode or analysis implementation changed")
    if protocol["mode"] == "real" and _utc(manifest["created_at"], "freeze") > utcnow():
        raise ProtocolError("a real protocol cannot have a future freeze timestamp")
    commitment = manifest.get("allocation_commitment_sha256")
    if not isinstance(commitment, str) or len(commitment) != 64 or any(c not in "0123456789abcdef" for c in commitment):
        raise ProtocolError("public allocation commitment must be a SHA-256 digest")
    if _utc(protocol["pilot"]["completed_at"], "pilot completion") >= _utc(manifest["created_at"], "freeze"):
        raise ProtocolError("pilot/freezing timestamps are inconsistent")
    return protocol


def validate_manifest(manifest, allocation, data_root):
    protocol = validate_public_manifest(manifest, data_root)
    if canonical_sha256(allocation) != manifest.get("allocation_commitment_sha256"):
        raise ProtocolError("private allocation commitment differs")
    if not isinstance(allocation, dict) or allocation.get("schema") != ALLOCATION_SCHEMA or \
            allocation != _allocation(protocol, allocation.get("seed"), manifest["created_at"]):
        raise ProtocolError("allocation does not reproduce the frozen randomization method")
    return protocol


def measurement_payload(data):
    return {key: data.get(key) for key in ("raw_sources", "angle_records", "contrast_records")}


def _record_map(rows, key, known, label):
    if not isinstance(rows, list):
        raise ProtocolError(label + " records must be a list")
    result = {}
    for row in rows:
        if not isinstance(row, dict) or row.get(key) not in known:
            raise ProtocolError(label + " contains a unit outside the frozen roster")
        cid = row[key]
        if cid in result:
            raise ProtocolError("duplicate " + label + " unit: " + cid)
        result[cid] = row
    return result


def _primary_sources(data, protocol, data_root, freeze_time, lock_time):
    _, angle_plants, pairs, all_plants = _rosters(protocol)
    sources = _record_map(data.get("raw_sources"), "plant_id", all_plants, "raw source")
    hashes = set()
    for cid, source in sources.items():
        sha = _file_reference(source, data_root, "raw source " + cid)
        if sha in hashes:
            raise ProtocolError("one raw file was reused across independent biological plants")
        hashes.add(sha)
        start = _utc(source.get("acquisition_started_at"), "acquisition start")
        end = _utc(source.get("acquisition_ended_at"), "acquisition end")
        if not freeze_time < start <= end <= lock_time:
            raise ProtocolError("primary acquisition must follow freeze and precede the measurement lock")
    return sources


def _angles(values, count, label):
    if values is None:
        return None
    if not isinstance(values, list) or len(values) > count:
        raise ProtocolError(label + " has an invalid number of observations")
    checked = [_number(value, label, -180, 180) for value in values if value is not None]
    return checked if len(values) == count and len(checked) == count else None


def _fixed_chirality(baseline, error_degrees):
    lower, upper = [], []
    for angle in baseline:
        left, right = math.radians(angle - error_degrees), math.radians(angle + error_degrees)
        values = [math.sin(left), math.sin(right)]
        for k in range(math.floor((left - math.pi / 2) / math.pi), math.ceil((right - math.pi / 2) / math.pi) + 1):
            extremum = math.pi / 2 + k * math.pi
            if left <= extremum <= right:
                values.append(math.sin(extremum))
        lower.append(min(values)); upper.append(max(values))
    roundoff = 16 * math.ulp(1.0) * len(baseline)
    if math.fsum(lower) > roundoff:
        return 1
    if math.fsum(upper) < -roundoff:
        return -1
    return None


def _observed_quality(row, keys, label):
    quality = row.get("quality")
    if not isinstance(quality, dict) or any(type(quality.get(key)) is not bool for key in keys):
        raise ProtocolError(label + " requires explicit Boolean quality observations")
    return all(quality[key] for key in keys)


def _check_annotation(row, source, lock_time):
    if row.get("annotator_blinded_to_arm") is not True:
        raise ProtocolError("image annotation must be recorded as blinded to allocation")
    annotated = _utc(row.get("annotated_at"), "annotation time")
    if not _utc(source["acquisition_ended_at"], "acquisition end") <= annotated <= lock_time:
        raise ProtocolError("annotation must follow acquisition and precede the measurement lock")


def _angle_units(data, protocol, sources, lock_time, *, validation_only=False):
    _, planned, _, _ = _rosters(protocol)
    records = _record_map(data.get("angle_records"), "plant_id", planned, "angle")
    values, missing = {}, []
    for cid, assigned in planned.items():
        row = records.get(cid)
        if row is None:
            missing.append({"plant_id": cid, "reason": "assigned plant has no primary record"}); continue
        if row.get("block") != assigned["block"]:
            raise ProtocolError("angle block differs from the frozen assignment")
        if row.get("status") == "missing":
            missing.append({"plant_id": cid, "reason": _text(row.get("missing_reason"), "missing reason")}); continue
        if row.get("status") != "observed":
            raise ProtocolError("angle status must be observed or missing")
        baseline = _angles(row.get("baseline_angles_degrees"), 3, "baseline angles")
        outcome = _angles(row.get("outcome_angles_degrees"), 6, "outcome angles")
        if baseline is None or outcome is None or cid not in sources:
            missing.append({"plant_id": cid, "reason": "missing baseline/outcome increment or raw source"}); continue
        if not _observed_quality(row, ("valid_order", "valid_apical_axis", "within_frozen_calibration"), "angle"):
            missing.append({"plant_id": cid, "reason": "angle measurement quality insufficient"}); continue
        source = sources[cid]
        _check_annotation(row, source, lock_time)
        frames = row.get("frame_times")
        if not isinstance(frames, list) or len(frames) < 10:
            missing.append({"plant_id": cid, "reason": "incomplete two-hour imaging chronology"}); continue
        times = [_utc(value, "frame time") for value in frames]
        if any((right - left) != timedelta(hours=2) for left, right in zip(times, times[1:])) or \
                times[-1] - times[0] > timedelta(days=7):
            raise ProtocolError("imaging chronology violates fixed 2-hour/7-day schedule")
        if times[0] != _utc(source["acquisition_started_at"], "acquisition start") or \
                times[-1] != _utc(source["acquisition_ended_at"], "acquisition end"):
            raise ProtocolError("frame chronology differs from raw-source acquisition bounds")
        indices = row.get("increment_frame_indices")
        ordinals = row.get("increment_ordinals")
        if not isinstance(indices, list) or len(indices) != 9 or any(type(i) is not int or i < 1 or i >= len(times) for i in indices) or \
                any(a >= b for a, b in zip(indices, indices[1:])) or not isinstance(ordinals, list) or \
                any(type(i) is not int for i in ordinals) or ordinals != list(range(1, 10)):
            raise ProtocolError("exactly nine consecutive chronological primordium increments must be identified")
        chirality = _fixed_chirality(baseline, protocol["pilot"]["angular_error_bound_degrees"])
        declared = row.get("fixed_chirality")
        if (declared is not None and type(declared) is not int) or declared not in (-1, 1, None) or declared != chirality:
            raise ProtocolError("chirality differs from the baseline uncertainty rule")
        fixed_at = _utc(row.get("chirality_fixed_at"), "chirality freeze")
        if not times[indices[2]] <= fixed_at < times[indices[3]]:
            raise ProtocolError("chirality must be fixed after baseline and before any outcome increment")
        if chirality is None:
            missing.append({"plant_id": cid, "reason": "baseline chirality unresolved within pilot error"}); continue
        values[cid] = None if validation_only else plant_golden_error(outcome, chirality=chirality)
    return values, missing


def _contrast_units(data, protocol, sources, freeze_time, lock_time, *, validation_only=False):
    _, _, pairs, _ = _rosters(protocol)
    members = {plant: pair for pair in pairs.values() for plant in (pair["plant_a"], pair["plant_b"])}
    records = _record_map(data.get("contrast_records"), "plant_id", members, "contrast")
    contrasts, missing, injury = {}, [], []
    for cid, pair in members.items():
        row = records.get(cid)
        if row is None:
            missing.append({"plant_id": cid, "pair_id": pair["id"], "reason": "assigned member has no primary image"}); continue
        if row.get("block") != pair["block"] or row.get("pair_id") != pair["id"]:
            raise ProtocolError("contrast pair/block differs from the frozen assignment")
        if row.get("status") == "missing":
            missing.append({"plant_id": cid, "pair_id": pair["id"], "reason": _text(row.get("missing_reason"), "missing reason")}); continue
        if row.get("status") != "observed":
            raise ProtocolError("contrast status must be observed or missing")
        sectors = row.get("sector_intensities")
        if sectors is None or cid not in sources:
            missing.append({"plant_id": cid, "pair_id": pair["id"], "reason": "missing primary sectors or raw source"}); continue
        if not isinstance(sectors, list) or len(sectors) > 24:
            raise ProtocolError("contrast requires exactly 24 fixed sectors")
        checked = [_number(value, "sector intensity", 0) for value in sectors if value is not None]
        if len(sectors) != 24 or len(checked) != 24:
            missing.append({"plant_id": cid, "pair_id": pair["id"], "reason": "incomplete 24-sector measurement"}); continue
        if not _observed_quality(row, ("valid_mask", "background_calibrated"), "contrast"):
            missing.append({"plant_id": cid, "pair_id": pair["id"], "reason": "mask or background calibration invalid"}); continue
        fraction = _number(row["quality"].get("l1_injury_fraction"), "L1 injury fraction", 0, 1)
        phototoxic = row["quality"].get("substantial_phototoxicity")
        if type(phototoxic) is not bool:
            raise ProtocolError("phototoxicity requires an explicit Boolean observation")
        if fraction > 0.1 or phototoxic:
            injury.append(cid)
        source = sources[cid]
        _check_annotation(row, source, lock_time)
        exposed = _utc(row.get("exposure_started_at"), "exposure start")
        captured = _utc(source["acquisition_started_at"], "capture time")
        if not freeze_time < exposed <= captured:
            raise ProtocolError("treatment exposure must start after protocol freeze")
        elapsed = (captured - exposed).total_seconds() / 3600
        tolerance = protocol["laboratory"]["contrast_capture_tolerance_minutes"] / 60
        if abs(elapsed - 24) > tolerance:
            raise ProtocolError("contrast image lies outside the predeclared 24-hour capture window")
        if row.get("npa_concentration_micromolar_if_assigned") != 20:
            raise ProtocolError("NPA dose differs from the fixed 20 micromolar design")
        try:
            if validation_only:
                # With 24 nonnegative values, P90 is zero exactly when its
                # upper interpolation order statistic is zero. Check the
                # existing signal precondition without calculating an effect.
                if sorted(checked)[math.ceil((len(checked) - 1) * 0.9)] == 0:
                    raise ValueError("insufficient signal")
                contrasts[cid] = None
            else:
                contrasts[cid] = sector_contrast(checked)
        except ValueError:
            missing.append({"plant_id": cid, "pair_id": pair["id"], "reason": "no usable signal; zero is not imputed"})
    return contrasts, missing, injury


def analyze(manifest, allocation, data, data_root, *, mode):
    report = {"schema": REPORT_SCHEMA, "mode": mode, "status": "invalid_input", "decision": "inconclusive",
              "new_real_observations_generated": 0, "independent_authentication": False,
              "scientific_claim_promotions": 0, "errors": [], "endpoints": {},
              "scope": "Supplied measurements only; hashes do not authenticate biology. No canonical claim flags are changed."}
    statistics_started = False
    try:
        protocol = validate_manifest(manifest, allocation, data_root)
        if mode not in {"real", "synthetic"} or protocol["mode"] != mode or not isinstance(data, dict) or \
                data.get("schema") != DATA_SCHEMA or data.get("mode") != mode:
            raise ProtocolError("explicit analysis mode, frozen protocol and data kind must agree")
        if data.get("frozen_manifest_sha256") != manifest["manifest_sha256"]:
            raise ProtocolError("measurement data are not bound to this frozen manifest")
        payload_sha = canonical_sha256(measurement_payload(data))
        if data.get("measurement_lock_sha256") != payload_sha:
            raise ProtocolError("measurement table changed after its recorded lock")
        _text(data.get("measurement_lock_reference"), "measurement lock reference", real=mode == "real")
        freeze_time = _utc(manifest["created_at"], "freeze")
        lock_time = _utc(data.get("measurements_locked_at"), "measurement lock")
        revealed = _utc(data.get("allocation_revealed_to_analyst_at"), "allocation disclosure")
        if not freeze_time < lock_time < revealed:
            raise ProtocolError("measurement table must be locked before analyst allocation disclosure")
        if mode == "real" and revealed > utcnow():
            raise ProtocolError("real acquisition, lock and disclosure cannot be in the future")
        sources = _primary_sources(data, protocol, data_root, freeze_time, lock_time)
        angles, angle_missing = _angle_units(data, protocol, sources, lock_time)
        contrasts, contrast_missing, injury = _contrast_units(data, protocol, sources, freeze_time, lock_time)
        blocks, angle_plan, pairs, _ = _rosters(protocol)
        differences = {}
        for cid, pair in pairs.items():
            if pair["plant_a"] not in contrasts or pair["plant_b"] not in contrasts:
                continue
            arms = allocation["assignments"][cid]
            control = next(plant for plant, arm in arms.items() if arm == "vehicle")
            treated = next(plant for plant, arm in arms.items() if arm == "NPA")
            differences[cid] = contrasts[control] - contrasts[treated]
        complete = len(angles) == 48 and len(differences) == 48
        report.update(status="complete" if complete else "incomplete", decision="reported_by_endpoint" if complete else "inconclusive",
                      frozen_manifest_sha256=manifest["manifest_sha256"], protocol_sha256=manifest["protocol_sha256"],
                      measurement_payload_sha256=payload_sha, allocation_commitment_sha256=manifest["allocation_commitment_sha256"],
                      implementation_files_sha256=implementation_hashes(), source_evidence_sha256=protocol["source_evidence_sha256"],
                      frozen_runtime=manifest["runtime"], analysis_python=sys.version.split()[0],
                      n_raw_source_plants=len(sources), supplied_real_primary_records=(len(data["angle_records"]) + len(data["contrast_records"])) if mode == "real" else 0,
                      all_assigned_units_retained=True,
                      mechanism={"status": "not_established_by_this_design", "injury_or_phototoxicity_plants": injury,
                                 "specific_PIN1_or_universal_golden_angle_proof": False})
        statistics_started = True
        for name, values, missing, threshold, direction, strata in (
            ("golden_angle", angles, angle_missing, 15, "at_most", {cid: row["block"] for cid, row in angle_plan.items()}),
            ("auxin_reporter_contrast", differences, contrast_missing, 0.1, "at_least", {cid: row["block"] for cid, row in pairs.items()}),
        ):
            endpoint = {"assigned_units": 48, "complete_units": len(values), "missing_primary_records": missing,
                        "unit_values": values, "threshold": threshold, "direction": direction,
                        "descriptive_complete_unit_mean": math.fsum(values.values()) / len(values) if values else None,
                        "interval": None, "decision": "inconclusive", "imputation": "none",
                        "resampling_unit": "plant" if name == "golden_angle" else "randomized matched pair"}
            if complete:
                stats = protocol["design"]["statistics"]
                interval = bootstrap_mean_interval(values, resamples=stats["resamples"], confidence=stats["confidence"],
                                                   seed=stats["seed"], strata=strata)
                decision = interval_decision(interval["lower"], interval["upper"], threshold, direction=direction)
                endpoint.update(interval=interval, decision=decision)
            else:
                endpoint["decision_reason"] = "Any incomplete primary cohort prevents confirmatory decisions; no complete-case inference."
            if mode == "synthetic":
                endpoint["simulated_decision"] = endpoint["decision"]
                endpoint["decision"] = "synthetic_only"
            report["endpoints"][name] = endpoint
        if mode == "synthetic":
            report["simulated_study_decision"] = report["decision"]
            report["decision"] = "synthetic_only"
            report["scope"] = "Synthetic software exercise only. Zero biological observations and no empirical support or refutation."
    except (ProtocolError, KeyError, TypeError, ValueError, OSError, StopIteration) as error:
        report.update(status="analysis_failed" if statistics_started else "invalid_input", decision="inconclusive",
                      endpoints={}, errors=[str(error)])
        report.pop("simulated_study_decision", None)
    return report


def _write_new(path, value, *, private=False):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600 if private else 0o644)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2, allow_nan=False)
        handle.write("\n")


def synthetic_fixture(directory):
    """Produce unmistakably artificial input files; never use as observations."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=False)
    start = datetime(2030, 1, 1, tzinfo=timezone.utc)
    protocol = protocol_template("synthetic")
    protocol["laboratory"].update({key: "synthetic_fixture_not_a_real_laboratory" for key in LAB_FIELDS})
    protocol["laboratory"].update(same_vehicle_in_both_arms=True, maximum_pair_size_difference_fraction=0.1,
                                  contrast_capture_tolerance_minutes=0)
    pilot_path = directory / "synthetic-pilot.txt"
    pilot_path.write_text("SYNTHETIC SOFTWARE FIXTURE. No pilot plants were observed.\n")
    protocol["pilot"].update(plant_ids=[f"synthetic-pilot-{i:02}" for i in range(12)],
                              completed_at=_stamp(start - timedelta(days=1)),
                              report={"path": pilot_path.name, "sha256": file_sha256(pilot_path)},
                              angular_error_bound_degrees=0.5, **{key: True for key in PILOT_CHECKS})
    for block_index, block in enumerate(protocol["cohorts"]["blocks"]):
        for position in range(16):
            index = block_index * 16 + position
            protocol["cohorts"]["angle_plants"].append({"id": f"synthetic-angle-{index:02}", "block": block})
            protocol["cohorts"]["contrast_pairs"].append({"id": f"synthetic-pair-{index:02}", "block": block,
                "plant_a": f"synthetic-paired-{index:02}-a", "plant_b": f"synthetic-paired-{index:02}-b",
                "matching_batch": "synthetic-batch-" + block, "size_a": 100.0, "size_b": 101.0, "size_unit": "synthetic micrometres"})
    manifest, allocation = freeze_protocol(protocol, directory, seed=20261204, synthetic_created_at=_stamp(start))
    data = {"schema": DATA_SCHEMA, "mode": "synthetic", "frozen_manifest_sha256": manifest["manifest_sha256"],
            "measurements_locked_at": _stamp(start + timedelta(hours=30)),
            "allocation_revealed_to_analyst_at": _stamp(start + timedelta(hours=31)),
            "measurement_lock_reference": "synthetic_fixture_not_an_external_commitment",
            "raw_sources": [], "angle_records": [], "contrast_records": []}
    def raw(cid, first, last):
        path = directory / "raw" / (cid + ".txt")
        path.parent.mkdir(exist_ok=True)
        path.write_text("SYNTHETIC, NOT AN IMAGE OR OBSERVATION: " + cid + "\n")
        data["raw_sources"].append({"plant_id": cid, "path": str(path.relative_to(directory)),
            "sha256": file_sha256(path), "acquisition_started_at": _stamp(first), "acquisition_ended_at": _stamp(last)})
    imaging_start = start + timedelta(hours=2)
    for row in protocol["cohorts"]["angle_plants"]:
        frames = [_stamp(imaging_start + timedelta(hours=2 * i)) for i in range(10)]
        raw(row["id"], imaging_start, imaging_start + timedelta(hours=18))
        data["angle_records"].append({"plant_id": row["id"], "block": row["block"], "status": "observed",
            "baseline_angles_degrees": [GOLDEN_ANGLE_DEGREES] * 3,
            "outcome_angles_degrees": [GOLDEN_ANGLE_DEGREES] * 6,
            "frame_times": frames, "increment_frame_indices": list(range(1, 10)), "increment_ordinals": list(range(1, 10)),
            "fixed_chirality": 1, "chirality_fixed_at": _stamp(imaging_start + timedelta(hours=6, minutes=1)),
            "annotated_at": _stamp(start + timedelta(hours=22)), "annotator_blinded_to_arm": True,
            "quality": {"valid_order": True, "valid_apical_axis": True, "within_frozen_calibration": True}})
    capture = start + timedelta(hours=26)
    for pair in protocol["cohorts"]["contrast_pairs"]:
        for cid in (pair["plant_a"], pair["plant_b"]):
            raw(cid, capture, capture)
            data["contrast_records"].append({"plant_id": cid, "pair_id": pair["id"], "block": pair["block"], "status": "observed",
                "exposure_started_at": _stamp(imaging_start), "npa_concentration_micromolar_if_assigned": 20,
                "sector_intensities": ([1.0] * 12 + [9.0] * 12) if allocation["assignments"][pair["id"]][cid] == "vehicle" else [5.0] * 24,
                "annotated_at": _stamp(start + timedelta(hours=28)), "annotator_blinded_to_arm": True,
                "quality": {"valid_mask": True, "background_calibrated": True, "l1_injury_fraction": 0.02,
                            "substantial_phototoxicity": False}})
    data["measurement_lock_sha256"] = canonical_sha256(measurement_payload(data))
    _write_new(directory / "protocol.synthetic.json", protocol)
    _write_new(directory / "manifest.synthetic.json", manifest)
    _write_new(directory / "allocation.synthetic.private.json", allocation, private=True)
    _write_new(directory / "measurements.synthetic.json", data)
    return protocol, manifest, allocation, data


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    template = sub.add_parser("template")
    template.add_argument("--mode", choices=("real", "synthetic"), default="real")
    template.add_argument("--out", type=Path, required=True)
    check = sub.add_parser("check")
    check.add_argument("--protocol", type=Path, default=ROOT / "data/empirical_protocol_v1.json")
    check.add_argument("--data-root", type=Path, default=Path("."))
    freeze = sub.add_parser("freeze")
    freeze.add_argument("--protocol", type=Path, required=True)
    freeze.add_argument("--data-root", type=Path, required=True)
    freeze.add_argument("--out", type=Path, required=True)
    freeze.add_argument("--private-allocation", type=Path, required=True)
    freeze.add_argument("--seed", type=int, help="Custodian-only randomization seed; absent means system randomness")
    run = sub.add_parser("analyze")
    run.add_argument("--manifest", type=Path, required=True)
    run.add_argument("--allocation", type=Path, required=True)
    run.add_argument("--data", type=Path, required=True)
    run.add_argument("--data-root", type=Path, required=True)
    run.add_argument("--mode", choices=("real", "synthetic"), required=True)
    run.add_argument("--out", type=Path, required=True)
    synth = sub.add_parser("synthetic-fixture")
    synth.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "template":
            _write_new(args.out, protocol_template(args.mode))
            print(json.dumps({"status": "draft_blocked", "mode": args.mode, "observations": 0}))
            return 0
        if args.command == "check":
            blockers = protocol_blockers(load_json(args.protocol), args.data_root)
            print(json.dumps({"status": "blocked" if blockers else "specifications_complete", "blockers": blockers,
                              "real_observations_generated": 0}, ensure_ascii=False, indent=2))
            return 2 if blockers else 0
        if args.command == "freeze":
            if args.out.resolve() == args.private_allocation.resolve():
                raise ProtocolError("public manifest and private allocation require different output paths")
            if args.out.exists() or args.private_allocation.exists():
                raise ProtocolError("freeze outputs already exist; do not overwrite a registered snapshot")
            protocol = load_json(args.protocol)
            manifest, allocation = freeze_protocol(protocol, args.data_root, seed=args.seed)
            _write_new(args.private_allocation, allocation, private=True)
            _write_new(args.out, manifest)
            print(json.dumps({"status": "frozen", "mode": manifest["mode"], "manifest_sha256": manifest["manifest_sha256"],
                              "manifest_file_sha256": file_sha256(args.out), "allocation_commitment_sha256": manifest["allocation_commitment_sha256"]}))
            return 0
        if args.command == "synthetic-fixture":
            _, manifest, allocation, data = synthetic_fixture(args.out_dir)
            report = analyze(manifest, allocation, data, args.out_dir, mode="synthetic")
            _write_new(args.out_dir / "report.synthetic.json", report)
        else:
            manifest = load_json(args.manifest); allocation = load_json(args.allocation); data = load_json(args.data)
            report = analyze(manifest, allocation, data, args.data_root, mode=args.mode)
            report["input_file_sha256"] = {"manifest": file_sha256(args.manifest), "allocation": file_sha256(args.allocation),
                                            "measurements": file_sha256(args.data)}
            _write_new(args.out, report)
        print(json.dumps({key: report[key] for key in ("mode", "status", "decision", "new_real_observations_generated", "errors")}, ensure_ascii=False))
        return 0 if report["status"] == "complete" else 2
    except (ProtocolError, OSError, ValueError, KeyError, TypeError) as error:
        print(json.dumps({"status": "blocked", "decision": "inconclusive", "error": str(error)}, ensure_ascii=False))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
