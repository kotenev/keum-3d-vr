#!/usr/bin/env python3
"""Separately register and execute the original KEUM v11 60-attempt plan.

Default operation is an offline preflight. This ancillary driver is outside the
selector freeze; it records its own hashes before any warmup or live selection.
It neither changes the original plan nor resumes an existing output directory.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import signal
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from evidence_tools import selector_v11_protocol as protocol
from knowledge_service.runtime_state import audit_model, audit_ollama_runtime_evidence, audit_ollama_runtime

PLAN_SHA256 = "ff22d0021277aab6f64e88d0b3dfd12eeedb6533c0226368d2e1cbf0c3b82c55"
BASELINE_REVISION = "9cc4f8b27161720d45e0638bfa0546e776990767"
CANDIDATE_CHECKPOINT = "161515c188f32443c50968b26d1cd904ff41deb1"
FREEZE = "data/rag_selection_policy_freeze_2026-12-08-selector-v11.json"
FREEZE_SHA256 = "2bae15be649083a49bb3ea15e3c485c43479eeb5afe41e2d37391b0abb235383"
DEFAULT_PLAN = ROOT / "data/selector_v11_experiments_2026-12-08/repeat-plan.json"
BENCHMARKS = {
    "bilingual_2026_12_04": "data/isolated_rag_2026-12-04/benchmark.json",
    "isolated_2026_12_06": "data/isolated_rag_2026-12-06/benchmark.json",
    "fixture": "data/rag_selection_benchmark_current.json",
    "holdout": "data/rag_selection_holdout_2026-12-03.json",
    "challenge": "data/rag_selection_challenge_2026-12-03.json",
}
IMPLEMENTATION = frozenset({"grounded_answer.py", "knowledge_platform.py", "knowledge_graph.py",
                          "lexical_retrieval.py", "selection_policy.py", "evaluate_selection.py"})
DRIVER_FILES = ("scripts/selector_v11_repeats.py", "scripts/test_selector_v11_repeats.py",
                "scripts/README-selector-v11-repeats.md")


def now():
    return datetime.now(timezone.utc).isoformat()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read(path):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            require(key not in result, "Duplicate JSON key: " + key)
            result[key] = value
        return result
    return json.loads(Path(path).read_text(encoding="utf-8"), object_pairs_hook=unique,
                      parse_constant=lambda value: (_ for _ in ()).throw(ValueError("Nonfinite JSON: " + value)))


def file_sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode()


def write_new(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as handle:
        handle.write(value if isinstance(value, bytes) else json_bytes(value))
        handle.flush()
        os.fsync(handle.fileno())


def atomic_json(path, value):
    """Only mutable ledger/journal files inside a newly reserved run directory."""
    path = Path(path)
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=path.name + ".", delete=False) as handle:
        temporary = Path(handle.name)
        handle.write(json_bytes(value))
        handle.flush()
        os.fsync(handle.fileno())
    try:
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def bind(path, output):
    return {"path": Path(path).relative_to(output).as_posix(), "sha256": file_sha(path)}


def git(root, *arguments):
    return subprocess.check_output(["git", "-C", str(root), *arguments], text=True,
                                   stderr=subprocess.PIPE, timeout=30).strip()


def validate_plan(plan):
    require(protocol.canonical_sha(plan) == PLAN_SHA256, "This driver accepts only the original immutable 60-attempt plan")
    require(set(plan["suites"]) == set(BENCHMARKS) and plan["repeats"] == 6 and len(plan["schedule"]) == 60,
            "Original five cohorts and six paired repeats are required")
    require(plan["schedule"] == protocol.repeat_schedule(plan["suites"], 6, plan["order_seed"]),
            "Registered counterbalanced order changed")
    for suite in plan["suites"].values():
        require(suite["model_configuration"] == {"temperature": 0, "max_tokens": 96,
                "response_format": "json_schema", "request_timeout_seconds": 60.0, "retries": 0},
                "Registered generation controls changed")
        for arm in ("baseline", "candidate"):
            require(set(suite["arms"][arm]["implementation_sha256"]) == IMPLEMENTATION,
                    "All six registered implementation files are required")


def verify_arm(root, plan, arm):
    """Check actual files, not a copied report's self-declared version."""
    for name, suite in plan["suites"].items():
        for filename, expected in suite["arms"][arm]["implementation_sha256"].items():
            require(file_sha(root / "concept_engine" / filename) == expected,
                    f"{arm} implementation drift: {filename}")
        contract = suite["contract"]
        benchmark = root / BENCHMARKS[name]
        require(file_sha(benchmark) == contract["benchmark_file_sha256"] and
                protocol.canonical_sha(read(benchmark)) == contract["benchmark_sha256"],
                f"{arm} benchmark drift: {name}")
        for filename, expected in contract["input_files_sha256"].items():
            require(file_sha(root / filename) == expected, f"{arm} input drift: {filename}")


def verify_frozen_files(root, freeze):
    for filename, expected in freeze["implementation_files_sha256"].items():
        require(file_sha(root / filename) == expected, "Frozen implementation dependency drift: " + filename)


def endpoint_origin(endpoint):
    value = urlsplit(endpoint)
    require(value.scheme == "http" and value.hostname in {"localhost", "127.0.0.1", "::1"}
            and value.path in {"", "/", "/v1", "/v1/"} and not value.query and not value.fragment
            and value.username is None and value.password is None,
            "Use a local HTTP Ollama endpoint, optionally ending in /v1")
    _ = value.port  # Reject malformed ports before any execution.
    netloc = value.netloc
    if value.hostname == "localhost":
        netloc = "127.0.0.1" + (":" + str(value.port) if value.port else "")
    return value.scheme + "://" + netloc


def environment(root, suite, endpoint, live):
    env = dict(os.environ)
    for name in tuple(env):
        if name.startswith("KEUM_LLM_"):
            del env[name]
    env.update(PYTHONPATH=os.pathsep.join((str(root / "concept_engine"), str(root))),
               PYTHONNOUSERSITE="1", KEUM_LLM_RETRIES="0", KEUM_LLM_RESPONSE_FORMAT="json_schema",
               KEUM_LLM_MODEL=suite["model_identity"]["name"], KEUM_LLM_TIMEOUT="60", KEUM_LLM_MAX_TOKENS="96")
    if live:
        env["KEUM_LLM_BASE_URL"] = endpoint + "/v1"
    return env


def evaluation_command(python, root, suite_name, suite, report, metadata=None):
    contract = suite["contract"]
    command = [str(python), str(root / "concept_engine/evaluate_selection.py"),
               "--benchmark", str(root / BENCHMARKS[suite_name]), "--mode", "live" if metadata else "offline",
               "--suite", "full", "--retrieval", contract["retrieval_mode"], "--k", str(contract["k"]),
               "--timeout", str(contract["evaluation_timeout_seconds"]), "--request-timeout",
               str(suite["model_configuration"]["request_timeout_seconds"]), "--out", str(report)]
    for name, value in sorted(contract["configured_gates"].items()):
        if value is not None:
            command.extend(("--" + name.replace("_", "-"), str(value)))
    if metadata is not None:
        command.extend(("--model-metadata", str(metadata)))
    return command


def check_preflight_report(report, suite, arm):
    require(report.get("mode") == "offline", "Preflight must not perform model inference")
    for key, value in suite["contract"].items():
        require(report.get(key) == value, "Offline contract drift: " + key)
    expected = suite["arms"][arm]
    require(report["implementation_sha256"] == expected["implementation_sha256"], "Offline implementation drift")
    require(report["pipeline_policy"]["version"] == expected["selection_policy_version"], "Offline policy drift")
    require([{k: row[k] for k in protocol.CASE_BINDINGS} for row in report["cases"]] == suite["cases"],
            "Offline case order, context, query, retrieval or gold drift")
    require({row["id"]: row["selector_request_analysis_sha256"] for row in report["cases"]}
            == expected["request_analysis_sha256"], "Offline selector request hints drift")


def source_preflight(args, plan, output):
    validate_plan(plan)
    require(args.baseline != args.candidate, "Use separate baseline and candidate checkouts")
    require(git(args.baseline, "rev-parse", "HEAD") == BASELINE_REVISION, "Baseline is not the original v10 commit")
    require(not git(args.baseline, "status", "--porcelain", "--untracked-files=normal"), "Baseline checkout has local changes")
    require(file_sha(args.candidate / FREEZE) == FREEZE_SHA256, "Original selector freeze changed")
    for arm in ("baseline", "candidate"):
        verify_arm(getattr(args, arm), plan, arm)
    suite = next(iter(plan["suites"].values()))
    with (output / "candidate-freeze-verify.log").open("xb") as log:
        verified = subprocess.run([args.python, "-m", "validation.current_rag", "verify"], cwd=args.candidate,
                                  env=environment(args.candidate, suite, args.endpoint, False),
                                  stdout=log, stderr=subprocess.STDOUT, timeout=180)
    require(verified.returncode == 0, "Candidate frozen checkpoint verification failed; see retained log")
    reports = []
    for arm in ("baseline", "candidate"):
        root = getattr(args, arm)
        for name, suite in plan["suites"].items():
            directory = output / "preflights" / arm / name
            directory.mkdir(parents=True)
            report_path = directory / "report.json"
            command = evaluation_command(args.python, root, name, suite, report_path)
            with (directory / "evaluation.log").open("xb") as log:
                result = subprocess.run(command, cwd=root, env=environment(root, suite, args.endpoint, False),
                                        stdout=log, stderr=subprocess.STDOUT, timeout=120)
            require(result.returncode in (0, 1) and report_path.is_file(), "Offline preflight failed: " + arm + "/" + name)
            check_preflight_report(read(report_path), suite, arm)
            reports.append({"arm": arm, "suite": name, "report": bind(report_path, output),
                            "exit_code": result.returncode, "model_inference_performed": False})
        verify_arm(root, plan, arm)
    result = {"status": "source_preflight_passed", "checked_at": now(), "plan_sha256": PLAN_SHA256,
              "cohorts": len(plan["suites"]), "arms": 2, "reports": reports, "model_inference_performed": False,
              "new_bilingual_holdout_evaluated": False, "runtime_checked": False, "attempts_started": 0}
    write_new(output / "source-preflight.json", result)
    return result


def registration(args, plan):
    files = {name: file_sha(ROOT / name) for name in DRIVER_FILES}
    files["evidence_tools/selector_v11_protocol.py"] = file_sha(Path(protocol.__file__))
    payload = {"model": next(iter(plan["suites"].values()))["model_identity"]["name"],
               "prompt": "Ready", "stream": False, "keep_alive": "40m",
               "options": {"num_predict": 4, "temperature": 0}}
    return {"schema": "keum.selector-repeat-driver-registration.v1", "registered_at": now(),
            "plan_sha256": PLAN_SHA256, "plan_file_sha256": file_sha(args.plan),
            "driver_files_sha256": files, "selector_freeze_sha256": FREEZE_SHA256,
            "candidate_implementation_digest_sha256": read(args.candidate / FREEZE)["implementation_digest_sha256"],
            "selector_freeze_replaced": False, "baseline_revision": BASELINE_REVISION,
            "candidate_frozen_checkpoint": CANDIDATE_CHECKPOINT,
            "observed_checkout_refs": {arm: git(getattr(args, arm), "rev-parse", "HEAD") for arm in ("baseline", "candidate")},
            "source_directories": {arm: str(getattr(args, arm)) for arm in ("baseline", "candidate")},
            "original_output_directory": str(args.out.resolve()),
            "candidate_binding": "Actual frozen file bytes; no remote or published commit is required",
            "python": {"executable": str(Path(args.python).resolve()),
                       "executable_sha256": file_sha(args.python),
                       "version": subprocess.check_output([args.python, "--version"], text=True).strip()},
            "endpoint": args.endpoint, "docker": args.docker, "container": args.container,
            "warmup": {"path": "/api/generate", "payload": payload, "timeout_seconds": 180,
                       "count_per_attempt": 1, "scored": False, "retries": 0},
            "environment_controls": {"KEUM_LLM_RETRIES": "0", "KEUM_LLM_RESPONSE_FORMAT": "json_schema",
                                     "KEUM_LLM_TIMEOUT": "60", "KEUM_LLM_MAX_TOKENS": "96",
                                     "inherited_KEUM_LLM_variables": "removed_before_explicit_controls"},
            "execution_controls": {"schedule": "original_exact_order", "same_host": True,
                                   "automatic_retries": 0, "resume": "not_supported",
                                   "quality_failures": "retain_and_continue", "interruption": "retain_and_stop_incomplete"},
            "independent_human_validation": False, "model_seed_control": plan["model_seed_control"]}


def check_registration(args, plan, registered):
    require(file_sha(args.plan) == registered["plan_file_sha256"] and protocol.canonical_sha(read(args.plan)) == PLAN_SHA256,
            "Registered plan bytes changed")
    for name, expected in registered["driver_files_sha256"].items():
        require(file_sha(ROOT / name) == expected, "Registered driver or protocol changed: " + name)
    require(file_sha(args.python) == registered["python"]["executable_sha256"], "Registered Python executable changed")
    require(file_sha(args.candidate / FREEZE) == FREEZE_SHA256, "Original selector freeze changed")
    freeze = read(args.candidate / FREEZE)
    verify_frozen_files(args.candidate, freeze)
    if ROOT != args.candidate:
        verify_frozen_files(ROOT, freeze)  # Bind imported protocol dependencies too.
    for arm in ("baseline", "candidate"):
        verify_arm(getattr(args, arm), plan, arm)


def http_json(endpoint, path, payload=None, timeout=30):
    request = Request(endpoint + path, data=json_bytes(payload) if payload is not None else None,
                      headers={"Content-Type": "application/json"} if payload is not None else {})
    with urlopen(request, timeout=timeout) as response:
        require(response.geturl() == endpoint + path, "Runtime endpoint redirected to another location")
        raw = response.read(16 * 1024 * 1024 + 1)
    require(len(raw) <= 16 * 1024 * 1024, "Runtime JSON exceeds evidence limit")
    json.loads(raw)
    return raw


def local_docker(args):
    """Honor Docker's context-over-host precedence, then pin an explicit host."""
    if not hasattr(args, "_docker_host"):
        context = json.loads(subprocess.check_output([args.docker, "context", "inspect"], timeout=30))
        require(len(context) == 1, "Expected one effective Docker context")
        context_host = context[0]["Endpoints"]["docker"]["Host"]
        host = context_host if os.environ.get("DOCKER_CONTEXT") else os.environ.get("DOCKER_HOST") or context_host
        require(host.startswith("unix://"), "Docker effective context is not a local Unix daemon")
        args._docker_host = host
    env = {key: value for key, value in os.environ.items() if key not in {"DOCKER_HOST", "DOCKER_CONTEXT"}}
    return [args.docker, "--host", args._docker_host], env


def check_port_binding(container, endpoint):
    value = urlsplit(endpoint)
    permitted = {"127.0.0.1", "0.0.0.0"} if value.hostname == "127.0.0.1" else {"::1", "::"}
    bindings = (container.get("NetworkSettings", {}).get("Ports", {}) or {}).get("11434/tcp") or []
    require(any(row.get("HostPort") == str(value.port or 80) and row.get("HostIp") in permitted for row in bindings),
            "Local API address/port is not published by the observed container")


def capture_runtime(args, plan, directory):
    directory.mkdir(parents=True)
    docker, env = local_docker(args)
    write_new(directory / "docker-connection.json", {"host": args._docker_host, "endpoint": args.endpoint})
    raw_container = subprocess.check_output([*docker, "inspect", "--type", "container", args.container], env=env, timeout=30)
    write_new(directory / "runtime-container.json", raw_container)
    container = json.loads(raw_container)
    require(len(container) == 1, "Expected one running Ollama container")
    raw_image = subprocess.check_output([*docker, "image", "inspect", container[0]["Image"]], env=env, timeout=30)
    write_new(directory / "runtime-image.json", raw_image)
    version = http_json(args.endpoint, "/api/version")
    write_new(directory / "ollama-version.json", version)
    audit = audit_ollama_runtime(container, json.loads(raw_image), json.loads(version), plan["runtime_image"])
    write_new(directory / "runtime-audit.json", audit)
    require(audit["current"], "Observed Docker/API evidence does not match the pinned running image")
    check_port_binding(container[0], args.endpoint)
    metadata = http_json(args.endpoint, "/api/tags")
    write_new(directory / "observed-model-metadata.json", metadata)
    model_metadata = read(directory / "observed-model-metadata.json")
    for suite in plan["suites"].values():
        identity = suite["model_identity"]
        require(audit_model(model_metadata, identity["name"], identity["digest"])["current"], "Observed model digest differs")
    return {**audit_ollama_runtime_evidence(directory, plan["runtime_image"]), "container_id": container[0]["Id"]}


def host_fingerprint():
    boot = Path("/proc/sys/kernel/random/boot_id")
    return protocol.canonical_sha({"hostname": platform.node(), "system": platform.platform(),
                                   "boot_id": boot.read_text().strip() if boot.is_file() else None,
                                   "cpu_count": os.cpu_count()})


def attempt_files(directory):
    return {path.relative_to(directory).as_posix(): file_sha(path) for path in sorted(directory.rglob("*"))
            if path.is_file() and path.name != "attempt.json"}


def audit_driver_evidence(plan, ledger, registered, output):
    """Supplement the unchanged auditor with retained warmup/after/command checks."""
    require(registered["plan_sha256"] == protocol.canonical_sha(plan), "Driver registration binds another plan")
    require(ledger["plan_sha256"] == protocol.canonical_sha(plan), "Driver ledger binds another plan")
    require([row["run_id"] for row in ledger["attempts"]] == [row["run_id"] for row in plan["schedule"]],
            "Driver audit requires the complete registered schedule")
    checked, connection = [], None
    for row in ledger["attempts"]:
        directory = protocol.safe_path(output, "attempts/" + row["run_id"])
        require(read(directory / "attempt.json") == row, "Immutable attempt record differs from ledger")
        require(attempt_files(directory) == row.get("supplemental_files_sha256"), "Supplemental evidence bytes changed")
        start = read(directory / "attempt-start.json")
        require(all(start[key] == row[key] for key in ("run_id", "repeat", "suite", "arm", "started_at")), "Attempt start binding differs")
        # Failed attempts preserve every available byte; only completed attempts
        # promise complete supplemental observations.
        if row["status"] == "completed":
            before = audit_ollama_runtime_evidence(directory / "runtime", plan["runtime_image"])
            after = audit_ollama_runtime_evidence(directory / "runtime-after", plan["runtime_image"])
            require(before["audit"]["version"] == after["audit"]["version"], "Runtime API version changed within attempt")
            left = read(directory / "runtime/runtime-container.json")[0]
            right = read(directory / "runtime-after/runtime-container.json")[0]
            require(left["Id"] == right["Id"] and left["Image"] == right["Image"], "Runtime container changed within attempt")
            for name in ("runtime", "runtime-after"):
                observed = read(directory / name / "docker-connection.json")
                require(observed["host"].startswith("unix://") and observed["endpoint"] == registered["endpoint"],
                        "Unregistered Docker/API connection")
                connection = connection or observed
                require(observed == connection, "Docker connection changed across attempts")
                check_port_binding(read(directory / name / "runtime-container.json")[0], observed["endpoint"])
                identity = plan["suites"][row["suite"]]["model_identity"]
                require(audit_model(read(directory / name / "observed-model-metadata.json"), identity["name"], identity["digest"])["current"],
                        "Supplemental observed model digest differs")
            require(read(directory / "warmup-request.json") == registered["warmup"]["payload"], "Warmup payload differs")
            warmup = read(directory / "warmup-response.json")
            require(warmup.get("done") is True and not warmup.get("error"), "Warmup did not complete")
            original = Path(registered["original_output_directory"]) / "attempts" / row["run_id"]
            command = evaluation_command(registered["python"]["executable"], Path(registered["source_directories"][row["arm"]]),
                       row["suite"], plan["suites"][row["suite"]], original / "live.json", original / "runtime/observed-model-metadata.json")
            require(read(directory / "evaluation-command.json") == command, "Retained evaluator command differs")
        else:
            require(row["status"] == "failed", "Incomplete attempt cannot pass the supplemental audit")
        checked.append({"run_id": row["run_id"], "status": row["status"],
                        "retained_file_count": len(row["supplemental_files_sha256"])})
    return {"schema": "keum.selector-repeat-driver-audit.v1", "status": "supplemental_evidence_audited",
            "plan_sha256": protocol.canonical_sha(plan), "driver_registration_sha256": protocol.canonical_sha(registered),
            "attempts": checked, "new_inference_by_auditor": False, "policy_replay_verified": False}


def write_artifact_manifest(output):
    files = {path.relative_to(output).as_posix(): file_sha(path) for path in sorted(output.rglob("*"))
             if path.is_file() and path.name != "driver-artifacts-manifest.json"}
    write_new(output / "driver-artifacts-manifest.json", {"schema": "keum.selector-repeat-driver-artifacts.v1",
                                                        "created_at": now(), "files_sha256": files})


def perform_attempt(args, plan, registered, slot, directory, output, host):
    suite, root = plan["suites"][slot["suite"]], getattr(args, slot["arm"])
    row = {**slot, "status": "failed", "started_at": read(directory / "attempt-start.json")["started_at"],
           "finished_at": None, "failure_reason": None, "report": None, "runtime_directory": None,
           "runtime_files_sha256": None, "host_fingerprint": host, "model_metadata": {"path": None, "sha256": None}}
    interrupted = False
    with (directory / "evaluation.log").open("x", encoding="utf-8") as log:
        try:
            check_registration(args, plan, registered)
            require(host_fingerprint() == host, "Host fingerprint changed")
            runtime = capture_runtime(args, plan, directory / "runtime")
            row.update(runtime_directory=(directory / "runtime").relative_to(output).as_posix(),
                       runtime_files_sha256=runtime["files_sha256"])
            metadata = directory / "runtime/observed-model-metadata.json"
            row["model_metadata"] = bind(metadata, output)
            warmup = registered["warmup"]
            write_new(directory / "warmup-request.json", warmup["payload"])
            write_new(directory / "warmup-response.json", http_json(args.endpoint, warmup["path"], warmup["payload"], warmup["timeout_seconds"]))
            response = read(directory / "warmup-response.json")
            require(response.get("done") is True and not response.get("error"), "Warmup failed")
            command = evaluation_command(args.python, root, slot["suite"], suite, directory / "live.json", metadata)
            write_new(directory / "evaluation-command.json", command)
            log.write("Starting registered evaluation: " + slot["run_id"] + "\n")
            log.flush()
            result = subprocess.run(command, cwd=root, env=environment(root, suite, args.endpoint, True),
                                    stdout=log, stderr=subprocess.STDOUT,
                                    timeout=suite["contract"]["evaluation_timeout_seconds"] + 120)
            row["evaluation_exit_code"] = result.returncode
            require(result.returncode in (0, 1, 2), "Evaluator failed with exit " + str(result.returncode))
            report = read(directory / "live.json")
            counts = protocol.validate_run_report(report, suite, slot["arm"])
            row["report"] = bind(directory / "live.json", output)
            row["outcome"] = "gates_passed" if counts["gates_passed"] else "original_gates_failed"
            after = capture_runtime(args, plan, directory / "runtime-after")
            require(after["container_id"] == runtime["container_id"], "Runtime container changed within attempt")
            check_registration(args, plan, registered)
            require(host_fingerprint() == host, "Host fingerprint changed")
            row["status"] = "completed"
        except BaseException as exc:
            interrupted = isinstance(exc, (KeyboardInterrupt, SystemExit))
            row["failure_reason"] = type(exc).__name__ + ": " + str(exc)
            log.write("\nRetained failure: " + row["failure_reason"] + "\n")
            if (directory / "live.json").is_file() and row["report"] is None:
                row["unvalidated_report"] = bind(directory / "live.json", output)
        finally:
            log.flush()
    row["finished_at"] = now()
    row["log"] = bind(directory / "evaluation.log", output)
    row["supplemental_files_sha256"] = attempt_files(directory)
    return row, interrupted


def run_schedule(plan, output, execute):
    """Persist a start before every attempt and an immutable result after it."""
    ledger = protocol.ledger_template(plan)
    write_new(output / "attempt-ledger.json", ledger)
    interrupted = False
    for position, slot in enumerate(plan["schedule"]):
        directory = output / "attempts" / slot["run_id"]
        directory.mkdir(parents=True)
        start = {**slot, "started_at": now()}
        write_new(directory / "attempt-start.json", start)
        ledger["attempts"][position].update(status="running", started_at=start["started_at"])
        atomic_json(output / "attempt-ledger.json", ledger)
        atomic_json(output / "journal.json", {"active_run_id": slot["run_id"], "started_at": start["started_at"],
                    "completed_slots": position, "ledger_sha256": protocol.canonical_sha(ledger)})
        row, interrupted = execute(slot, directory)
        write_new(directory / "attempt.json", row)
        ledger["attempts"][position] = row
        atomic_json(output / "attempt-ledger.json", ledger)
        atomic_json(output / "journal.json", {"active_run_id": None, "completed_slots": position + 1,
                    "interrupted": interrupted, "ledger_sha256": protocol.canonical_sha(ledger)})
        if interrupted:
            break
    return ledger, interrupted


def reserve_output(output, roots):
    output = output.resolve()
    for root in roots:
        if output.is_relative_to(root):
            relative = output.relative_to(root)
            require(relative.parts and relative.parts[0] == "build", "Inside a checkout use a new build/ output directory")
    output.mkdir(parents=True, exist_ok=False)
    return output


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, default=DEFAULT_PLAN)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--candidate", type=Path, default=ROOT)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--docker", default="docker")
    parser.add_argument("--container", default="keum-selector-v11-ollama")
    parser.add_argument("--endpoint", default="http://127.0.0.1:11434")
    parser.add_argument("--python", default=sys.executable)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--execute", action="store_true", help="Run all 60 slots after complete source and real runtime preflight")
    mode.add_argument("--preflight-only", action="store_true", help="Default: verify sources and original cohorts without any network/model call")
    args = parser.parse_args(argv)
    output = None
    old_term = None
    try:
        args.plan, args.baseline, args.candidate = args.plan.resolve(), args.baseline.resolve(), args.candidate.resolve()
        args.python = str(Path(shutil.which(args.python) or args.python).resolve())
        args.endpoint = endpoint_origin(args.endpoint)
        plan = read(args.plan)
        validate_plan(plan)
        output = reserve_output(args.out, (args.baseline, args.candidate))
        write_new(output / "registered-plan.json", args.plan.read_bytes())
        source_preflight(args, plan, output)
        registered = registration(args, plan)
        write_new(output / "driver-registration.json", registered)
        if not args.execute:
            status = {"status": "preflight_only_complete", "model_inference_performed": False,
                      "attempts_started": 0, "runtime_checked": False, "output": str(output)}
            write_new(output / "execution-status.json", status)
            write_artifact_manifest(output)
            print(json.dumps(status))
            return 0
        # A missing runtime does not consume or invent any of the 60 attempts.
        capture_runtime(args, plan, output / "runtime-preflight")
        check_registration(args, plan, registered)
        host = host_fingerprint()
        write_new(output / "execution-start.json", {"started_at": now(), "host_fingerprint": host,
                  "driver_registration_sha256": protocol.canonical_sha(registered)})
        old_term = signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt("SIGTERM")))
        execute = lambda slot, directory: perform_attempt(args, plan, registered, slot, directory, output, host)
        ledger, interrupted = run_schedule(plan, output, execute)
        if interrupted:
            status = {"status": "interrupted_incomplete_schedule", "attempts_started": sum(r["started_at"] is not None for r in ledger["attempts"]),
                      "complete_audit_available": False, "resume_supported": False}
            write_new(output / "execution-status.json", status)
            write_artifact_manifest(output)
            print(json.dumps(status))
            return 130
        check_registration(args, plan, registered)
        audit = protocol.validate_attempts(plan, ledger, output)
        write_new(output / "repeat-audit.json", audit)
        write_new(output / "driver-audit.json", audit_driver_evidence(plan, ledger, registered, output))
        passed = all(row["all_original_gates_passed"] for row in audit["totals"].values())
        status = {"status": "complete_schedule_audited", "attempts_started": 60,
                  "all_original_gates_passed": passed, "policy_replay_verified": False,
                  "independent_human_validation": False, "output": str(output)}
        write_new(output / "execution-status.json", status)
        write_artifact_manifest(output)
        print(json.dumps(status))
        return 0 if passed else 1
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        status = {"status": "blocked_before_first_attempt" if output is None or not (output / "execution-start.json").exists()
                  else "execution_or_audit_failed", "error": type(exc).__name__ + ": " + str(exc),
                  "complete_audit_available": False}
        if status["status"] == "blocked_before_first_attempt":
            status.update(attempts_started=0, model_inference_performed=False)
        if output is not None and not (output / "execution-status.json").exists():
            write_new(output / "execution-status.json", status)
            write_artifact_manifest(output)
        print(json.dumps(status), file=sys.stderr)
        return 3
    finally:
        if old_term is not None:
            signal.signal(signal.SIGTERM, old_term)


if __name__ == "__main__":
    raise SystemExit(main())
