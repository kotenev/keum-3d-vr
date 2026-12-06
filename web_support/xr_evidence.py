"""Audit opt-in XR captures and prepare a source-bound hardware review packet.

Telemetry is not hardware attestation. Even a complete operator declaration
remains an assertion to be reviewed; this module never issues hardware approval.
It uses the four explicitly captured source files, not a claim about all code
that the browser executed.
"""
import argparse
from datetime import datetime
import hashlib
import json
import math
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
SOURCES = ("webxr-session.js", "xr-diagnostics.js", "src.js", "knowledge-xr.js")
STATES = {"checking", "ready", "unavailable", "requesting", "presenting", "suspended", "error", "context-lost"}
PAGES = {"/": "atlas", "/index.html": "atlas", "/knowledge-xr.html": "knowledge"}
MAX_BYTES = 16 * 1024 * 1024
SCENARIOS = (
    "enter_stereo_session", "left_controller_selection", "right_controller_selection",
    "controller_disconnect_reconnect", "system_pause_resume", "tracking_loss_blocks_selection",
    "exit_restores_desktop_camera", "reenter_session", "readability_and_comfort",
)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key: " + key)
        result[key] = value
    return result


def read(path):
    path = Path(path)
    if path.stat().st_size > MAX_BYTES:
        raise ValueError("XR input exceeds the 16 MiB limit")
    raw = path.read_bytes()
    if len(raw) > MAX_BYTES:
        raise ValueError("XR input exceeds the 16 MiB limit")
    value = json.loads(raw, object_pairs_hook=_pairs, parse_float=_finite_float,
                       parse_constant=lambda value: (_ for _ in ()).throw(ValueError("Nonfinite JSON number")))
    if not isinstance(value, dict):
        raise ValueError("XR input must be a JSON object")
    return value, raw


def _time(value):
    if not isinstance(value, str):
        raise ValueError("Timestamp must be a string")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("Timestamp must include a timezone")
    return parsed


def _number(value):
    try:
        return type(value) in (int, float) and math.isfinite(value)
    except OverflowError:
        return False


def _finite_float(value):
    parsed = float(value)
    if not math.isfinite(parsed):
        raise ValueError("Nonfinite JSON number")
    return parsed


def _integer(value):
    return type(value) is int and 0 <= value <= 2 ** 53 - 1


def source_bindings(root=ROOT, commit=None):
    root = Path(root)
    if commit is not None and not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("Supply the complete immutable source commit SHA")
    result = {}
    for name in SOURCES:
        raw = ((root / name).read_bytes() if commit is None else
               subprocess.check_output(["git", "show", commit + ":" + name], cwd=root))
        result[name] = {"sha256": sha(raw), "bytes": len(raw)}
    return result


def audit(capture, expected_sources):
    errors = []

    def require(condition, message):
        if not condition:
            errors.append(message)

    require(capture.get("schema") == "keum.xr-diagnostic-capture.v1", "Unsupported capture schema")
    require(capture.get("page_path") in PAGES, "Unknown scene path")
    try:
        require(_time(capture.get("started_at")) <= _time(capture.get("captured_at")), "Capture ends before it starts")
    except (ValueError, TypeError):
        errors.append("Missing or invalid timezone-aware capture timestamps")
    require(type(capture.get("secure_context")) is bool, "Missing secure-context flag")
    require(isinstance(capture.get("user_agent"), str) and bool(capture["user_agent"].strip()), "Missing browser user agent")
    for name in ("hardware_identity_attested", "physical_headset_tested"):
        require(capture.get(name) is False, "Telemetry must not assert " + name)
    require(capture.get("operator_device_declaration") is None and capture.get("manual_scenario_results") is None,
            "Operator statements must be separate from original telemetry")
    require(capture.get("hardware_qualification_status") == "requires_device_declaration_and_independent_review",
            "Telemetry cannot qualify hardware")
    first, last = capture.get("source_bindings_at_start"), capture.get("source_bindings_at_export")
    require(set(expected_sources) == set(SOURCES), "Expected source binding is incomplete")
    for key, bindings in (("start", first), ("export", last)):
        if not isinstance(bindings, dict) or set(bindings) != set(SOURCES):
            errors.append("Missing or extra source files at " + key)
            continue
        for name, metadata in bindings.items():
            require(isinstance(metadata, dict) and set(metadata) == {"sha256", "bytes"}
                    and isinstance(metadata.get("sha256"), str)
                    and re.fullmatch(r"[0-9a-f]{64}", metadata["sha256"]) is not None
                    and _integer(metadata.get("bytes")) and metadata["bytes"] > 0,
                    "Invalid source binding at " + key + ": " + name)
        require(bindings == expected_sources, "Source bytes differ from selected version at " + key)
    require(type(capture.get("source_changed_during_capture")) is bool,
            "Missing source-change flag")
    require(capture.get("source_changed_during_capture") is (first != last),
            "Source-change flag disagrees with recorded bindings")
    require(first == last, "Source files changed during the capture")
    samples = capture.get("state_samples")
    if not isinstance(samples, list) or not 1 <= len(samples) <= 2000:
        errors.append("Capture needs 1–2000 retained state samples")
        samples = []
    drops = capture.get("dropped_state_samples")
    require(_integer(drops), "Invalid dropped-state count")
    valid_samples = []
    previous = None
    for index, row in enumerate(samples):
        valid = isinstance(row, dict)
        if valid:
            valid = (row.get("state") in STATES and _number(row.get("at_ms")) and row["at_ms"] >= 0
                     and all(type(row.get(key)) is bool for key in ("supported", "presenting", "controlsEnabled", "poseAvailable"))
                     and all(_integer(row.get(key)) for key in ("frames", "views", "connectedControllers", "selections"))
                     and row.get("visibility") in (None, "visible", "visible-blurred", "hidden")
                     and row.get("referenceSpace") in (None, "local", "local-floor")
                     and all(isinstance(row.get(key), list) and len(row[key]) == 3
                             and all(_number(v) for v in row[key]) for key in ("camera", "rig"))
                     and (row.get("lastSelection") is None or isinstance(row.get("lastSelection"), str)))
        if not valid:
            errors.append("Malformed state sample " + str(index))
            continue
        if previous is not None:
            require(row["at_ms"] >= previous["at_ms"], "State time moves backwards")
            for key in ("frames", "selections"):
                require(row[key] >= previous[key], "Cumulative " + key + " moves backwards")
            if row["selections"] > previous["selections"]:
                require(row["state"] == "presenting" and row["presenting"] and row["poseAvailable"]
                        and row["visibility"] == "visible", "Selection increased without active visible pose")
        if row["state"] in ("ready", "unavailable"):
            require(not row["presenting"], "Desktop state still claims an immersive session")
        if row["presenting"]:
            require(capture.get("secure_context") is True and row["supported"] and not row["controlsEnabled"],
                    "Immersive sample requires secure supported XR and disabled desktop controls")
        valid_samples.append(row)
        previous = row
    cadence = capture.get("xr_callback_intervals")
    if not isinstance(cadence, dict):
        errors.append("Missing callback cadence summary")
    else:
        counts = all(_integer(cadence.get(k)) for k in ("callbacks", "retained_samples", "dropped_samples"))
        require(counts, "Invalid callback counters")
        require(cadence.get("unit") == "milliseconds", "Unexpected callback time unit")
        if counts:
            retained = cadence["retained_samples"]
            require(retained <= 6000, "Callback retention limit exceeded")
            require(retained + cadence["dropped_samples"] <= max(0, cadence["callbacks"] - 1),
                    "More callback intervals than possible frame gaps")
            values = [cadence.get(k) for k in ("median", "p95", "maximum")]
            require((all(v is None for v in values) if retained == 0 else
                     all(_number(v) and v >= 0 for v in values) and values == sorted(values)),
                    "Invalid callback percentile summary")
    active = [r for r in valid_samples if r["state"] == "presenting" and r["presenting"]]
    initially_active = bool(valid_samples and valid_samples[0]["presenting"])
    completed, entries, inside = 0, 0, initially_active
    for row in valid_samples:
        if row["state"] == "presenting" and row["presenting"] and not inside:
            entries += 1
            inside = True
        if row["state"] == "ready" and inside:
            completed += 1
            inside = False
    last_sample = valid_samples[-1] if valid_samples else {}
    facts = {
        "scene": PAGES.get(capture.get("page_path")), "retained_state_samples": len(valid_samples),
        "state_samples_truncated": drops != 0, "observed_session_entries": entries,
        "capture_begins_inside_session": initially_active,
        "observed_completed_sessions": completed,
        "stereo_pose_observed": any(r["views"] >= 2 and r["poseAvailable"] for r in active),
        "two_controllers_observed": any(r["connectedControllers"] >= 2 for r in active),
        "selection_count_at_last_sample": last_sample.get("selections"),
        "suspended_state_observed": any(r["state"] == "suspended" for r in valid_samples),
        "desktop_controls_restored_at_end": bool(completed and last_sample and last_sample["state"] == "ready"
                                                   and not last_sample["presenting"] and last_sample["controlsEnabled"]),
    }
    return {"schema": "keum.xr-capture-audit.v1", "status": "valid_capture" if not errors else "invalid_capture",
            "errors": sorted(set(errors)), "observed_telemetry": facts,
            "hardware_identity_attested": False, "hardware_qualified": False,
            "manual_scenarios_verified": False,
            "scope": "Recorded structure, chronology and four source byte bindings only. Telemetry can be emulated or edited; cadence summary lacks raw intervals and is not recomputed. Source fetches do not attest executed code."}


def audit_file(path, root=ROOT, commit=None):
    capture, raw = read(path)
    report = audit(capture, source_bindings(root, commit))
    report.update(capture_sha256=sha(raw), capture_bytes=len(raw), source_commit=commit,
                  source_binding_kind="immutable_git_commit" if commit else "working_files")
    return report


def _write(path, value):
    with Path(path).open("x", encoding="utf-8") as handle:
        handle.write(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n")


def packet(captures, output, commit, root=ROOT):
    if commit is None:
        raise ValueError("A review packet requires an immutable source commit")
    expected = source_bindings(root, commit)
    accepted = {}
    for path in captures:
        capture, raw = read(path)
        report = audit(capture, expected)
        if report["status"] != "valid_capture":
            raise ValueError("Invalid capture: " + "; ".join(report["errors"]))
        scene = report["observed_telemetry"]["scene"]
        if scene in accepted:
            raise ValueError("Exactly one capture per scene is required")
        accepted[scene] = (capture, raw, report)
    if set(accepted) != {"atlas", "knowledge"}:
        raise ValueError("Both atlas and knowledge scene captures are required")
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    files = {}
    for scene, (capture, raw, report) in sorted(accepted.items()):
        name = scene + "-capture.json"
        (output / name).write_bytes(raw)
        files[name] = {"sha256": sha(raw), "bytes": len(raw)}
        report.update(capture_sha256=sha(raw), source_commit=commit)
        audit_name = scene + "-audit.json"
        _write(output / audit_name, report)
        audit_raw = (output / audit_name).read_bytes()
        files[audit_name] = {"sha256": sha(audit_raw), "bytes": len(audit_raw)}
    manifest = {"schema": "keum.xr-review-packet.v1", "source_commit": commit,
                "source_bindings": expected, "files": files,
                "hardware_qualified": False, "independent_review_status": "not_recorded"}
    _write(output / "manifest.json", manifest)
    template = {"schema": "keum.xr-operator-declaration.v1", "packet_manifest_sha256": sha((output / "manifest.json").read_bytes()),
                "source_commit": commit, "operator": None, "recorded_at": None,
                "runtime_kind": None, "device_model": None, "device_firmware": None,
                "browser_name_version": None, "connection_method": None,
                "scenarios": [{"scene": scene, "scenario": name, "status": "not_recorded", "observations": None}
                              for scene in sorted(accepted) for name in SCENARIOS],
                "scope": "Fill only actual observations. Use passed, failed or not_performed. This declaration is an operator assertion, not independent review or automatic approval."}
    _write(output / "operator-template.json", template)
    return {"status": "packet_prepared", "source_commit": commit, "scenes": sorted(accepted),
            "hardware_qualified": False, "manual_results_prefilled": False}


def review_declaration(directory, declaration_path, root=ROOT):
    directory = Path(directory)
    manifest, manifest_raw = read(directory / "manifest.json")
    if manifest.get("schema") != "keum.xr-review-packet.v1":
        raise ValueError("Unsupported review packet")
    if manifest.get("hardware_qualified") is not False or manifest.get("independent_review_status") != "not_recorded":
        raise ValueError("A prepared packet cannot certify hardware or independent review")
    commit = manifest.get("source_commit")
    if not isinstance(commit, str) or not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("Review packet requires an immutable source commit")
    if source_bindings(root, commit) != manifest.get("source_bindings"):
        raise ValueError("Review packet source bytes differ")
    expected_names = {scene + suffix for scene in ("atlas", "knowledge") for suffix in ("-capture.json", "-audit.json")}
    if not isinstance(manifest.get("files"), dict) or set(manifest["files"]) != expected_names:
        raise ValueError("Incomplete review packet")
    evidence = {}
    for name in expected_names:
        value, raw = read(directory / name)
        if manifest["files"][name] != {"sha256": sha(raw), "bytes": len(raw)}:
            raise ValueError("Review packet evidence changed: " + name)
        evidence[name] = (value, raw)
    for scene in ("atlas", "knowledge"):
        value, raw = evidence[scene + "-capture.json"]
        recomputed = audit(value, manifest["source_bindings"])
        if recomputed["status"] != "valid_capture" or recomputed["observed_telemetry"]["scene"] != scene:
            raise ValueError("Review packet contains invalid or mislabelled scene capture")
        recomputed.update(capture_sha256=sha(raw), source_commit=commit)
        if evidence[scene + "-audit.json"][0] != recomputed:
            raise ValueError("Stored capture audit does not reproduce from original evidence")
    declaration, raw = read(declaration_path)
    if declaration.get("schema") != "keum.xr-operator-declaration.v1" or declaration.get("packet_manifest_sha256") != sha(manifest_raw) or declaration.get("source_commit") != commit:
        raise ValueError("Declaration does not bind this review packet")
    for key in ("operator", "device_model", "device_firmware", "browser_name_version", "connection_method"):
        if not isinstance(declaration.get(key), str) or not declaration[key].strip():
            raise ValueError("Missing operator/device field: " + key)
    recorded = _time(declaration.get("recorded_at"))
    for scene in ("atlas", "knowledge"):
        capture, _ = read(directory / (scene + "-capture.json"))
        if recorded < _time(capture["captured_at"]):
            raise ValueError("Operator declaration predates the capture")
    if declaration.get("runtime_kind") not in ("physical_headset", "emulator", "unknown"):
        raise ValueError("Explicit runtime kind is required")
    scenarios = declaration.get("scenarios")
    expected = {(scene, scenario) for scene in ("atlas", "knowledge") for scenario in SCENARIOS}
    seen, counts = set(), {"passed": 0, "failed": 0, "not_performed": 0}
    if not isinstance(scenarios, list):
        raise ValueError("Scenario records are required")
    for row in scenarios:
        if not isinstance(row, dict):
            raise ValueError("Malformed scenario record")
        key = (row.get("scene"), row.get("scenario"))
        if key not in expected or key in seen or row.get("status") not in counts:
            raise ValueError("Unknown, duplicate or unrecorded scenario")
        if not isinstance(row.get("observations"), str) or not row["observations"].strip():
            raise ValueError("Every scenario needs observations or a reason it was not performed")
        seen.add(key)
        counts[row["status"]] += 1
    if seen != expected:
        raise ValueError("Incomplete scenario inventory")
    return {"schema": "keum.xr-operator-intake.v1", "status": "operator_record_complete",
            "source_commit": commit, "declaration_sha256": sha(raw), "runtime_kind_declared": declaration["runtime_kind"],
            "scenario_counts_declared": counts, "hardware_identity_attested": False, "hardware_qualified": False,
            "independent_review_status": "required", "scope": "Validates bindings and completeness of an operator assertion; does not establish that observations happened or approve hardware."}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    for name in ("audit", "packet", "review"):
        command = sub.add_parser(name)
        command.add_argument("--source-root", type=Path, default=ROOT)
        command.add_argument("--output", type=Path, required=True)
        if name == "review":
            command.add_argument("--packet", type=Path, required=True)
            command.add_argument("--declaration", type=Path, required=True)
        else:
            command.add_argument("--source-commit", required=name == "packet")
            command.add_argument("--capture", type=Path, required=True, action="append" if name == "packet" else "store")
    args = parser.parse_args(argv)
    try:
        if args.action == "packet":
            result = packet(args.capture, args.output, args.source_commit, args.source_root)
        elif args.action == "audit":
            result = audit_file(args.capture, args.source_root, args.source_commit)
        else:
            result = review_declaration(args.packet, args.declaration, args.source_root)
        if args.action != "packet":
            args.output.parent.mkdir(parents=True, exist_ok=True)
            _write(args.output, result)
    except (ValueError, KeyError, TypeError, OverflowError, RecursionError, OSError, subprocess.SubprocessError) as error:
        print(json.dumps({"status": "invalid_input", "error": str(error)}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["status"] != "invalid_capture" else 2


if __name__ == "__main__":
    raise SystemExit(main())
