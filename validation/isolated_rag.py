"""Seal and run an AI-authored suite against the unchanged PR5 selector.

This verifies byte bindings and declared isolation; it does not certify human
independence. The first inference report is retained even when its gates fail.
"""
import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = Path("data/isolated_rag_2026-12-04")
FILES = ("protocol.json", "author-catalog.json", "benchmark.json", "declaration.json", "model-metadata.json")


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def save_new(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as handle:
        handle.write(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n")


def check_package(root=ROOT):
    package = root / PACKAGE
    protocol = read(package / "protocol.json")
    if protocol["schema"] != "keum.isolated-rag-protocol.v1":
        raise ValueError("Unsupported protocol")
    if sha(root / "validation/isolated_rag.py") != protocol["harness_sha256"]:
        raise ValueError("Harness differs from the pre-authoring protocol")
    packet = read(package / "author-catalog.json")
    if sha(package / "author-catalog.json") != protocol["author_packet_sha256"]:
        raise ValueError("Author packet changed")
    benchmark = read(package / "benchmark.json")
    registration = benchmark["pre_registration"]
    for key in ("thresholds", "retrieval", "k", "baseline_commit"):
        if registration[key] != protocol[key]:
            raise ValueError("Pre-authoring evaluation contract changed: " + key)
    if registration["protocol_sha256"] != sha(package / "protocol.json"):
        raise ValueError("Suite does not bind the pre-authoring protocol")
    if benchmark.get("independent_human_validation", False) is not False:
        raise ValueError("AI authorship cannot certify independent human validation")
    if benchmark["registry_text_sha256_at_authoring"] != packet["registry_text_sha256"]:
        raise ValueError("Registry snapshot changed")
    cases = benchmark["cases"]
    if len(cases) != protocol["case_count"]:
        raise ValueError("The complete predeclared suite is required")
    if Counter(row["language"] for row in cases) != protocol["language_counts"]:
        raise ValueError("Language composition changed")
    if Counter(row["kind"] for row in cases) != protocol["kind_counts"]:
        raise ValueError("Case composition changed")
    eligible = {row["id"] for row in packet["eligible_concepts"]}
    for row in cases:
        if not set(row["candidate_ids"]).issubset(eligible):
            raise ValueError("Previously exposed candidate reused")
        n = len(row["relevant_ids"])
        if not ((row["kind"] == "single" and n == 1) or
                (row["kind"] == "multi" and n == 2) or
                (row["kind"] == "abstain" and n == 0)):
            raise ValueError("Gold cardinality does not match the case type")
        if set(row["annotation_source_sha256"]) != set(row["candidate_ids"]):
            raise ValueError("Every candidate must have an exact annotation text hash")
    if len({row["query"].strip().casefold() for row in cases}) != len(cases):
        raise ValueError("Repeated query")
    return protocol


def baseline_inputs(baseline, root=ROOT):
    baseline = Path(baseline).resolve()
    protocol = check_package(root)
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=baseline, text=True).strip()
    if head != protocol["baseline_commit"]:
        raise ValueError("Evaluation must use the exact pre-authoring baseline commit")
    # Intake independently verifies all 22 frozen implementation files and the
    # complete registry. A second checkout isolates later bibliography changes.
    destination = baseline / PACKAGE
    destination.mkdir(parents=True, exist_ok=True)
    for name in FILES:
        shutil.copyfile(root / PACKAGE / name, destination / name)
    env = dict(os.environ, PYTHONPATH=str(baseline / "concept_engine"))
    return baseline, env


def seal(baseline, root=ROOT):
    package = root / PACKAGE
    if (package / "seal.json").exists() or (package / "intake.json").exists():
        raise ValueError("An existing seal must never be replaced")
    baseline, env = baseline_inputs(baseline, root)
    args = [sys.executable, "-m", "knowledge_service.blinded_suite", "freeze"]
    for flag, name in (("benchmark", "benchmark.json"), ("declaration", "declaration.json"),
                       ("model-metadata", "model-metadata.json")):
        args += ["--" + flag, str(PACKAGE / name)]
    args += ["--out", str(PACKAGE / "intake.json")]
    subprocess.run(args, cwd=baseline, env=env, check=True)
    shutil.copyfile(baseline / PACKAGE / "intake.json", package / "intake.json")
    result = {"schema": "keum.isolated-rag-seal.v1", "sealed_at": datetime.now(timezone.utc).isoformat(),
              "files_sha256": {name: sha(package / name) for name in FILES + ("intake.json",)},
              "harness_sha256": sha(root / "validation/isolated_rag.py"),
              "evaluation_started": False, "implementer_had_seen_cases_at_seal": False,
              "isolation": "AI subagent started with no conversation history and a registry-only input packet; operator attestation, not independently verified",
              "independent_human_validation": False}
    save_new(package / "seal.json", result)
    print(json.dumps({"status": "sealed_before_inference", "suite_sha256": result["files_sha256"]["benchmark.json"],
                      "case_count": read(package / "protocol.json")["case_count"]}))


def verify(baseline, root=ROOT):
    package = root / PACKAGE
    binding = read(package / "seal.json")
    expected_names = set(FILES + ("intake.json",))
    if set(binding["files_sha256"]) != expected_names:
        raise ValueError("Seal file inventory changed")
    if binding["files_sha256"] != {name: sha(package / name) for name in expected_names}:
        raise ValueError("Sealed input changed")
    if binding["harness_sha256"] != sha(root / "validation/isolated_rag.py"):
        raise ValueError("Sealed harness changed")
    baseline, env = baseline_inputs(baseline, root)
    shutil.copyfile(package / "intake.json", baseline / PACKAGE / "intake.json")
    subprocess.run([sys.executable, "-m", "knowledge_service.blinded_suite", "verify", "--manifest",
                    str(PACKAGE / "intake.json")], cwd=baseline, env=env, check=True)
    return baseline, env


def run(baseline, output, observed_metadata, root=ROOT):
    baseline, env = verify(baseline, root)
    package = root / PACKAGE
    protocol = read(package / "protocol.json")
    observed = read(observed_metadata)
    models = [m for m in observed.get("models", []) if protocol["model"] in (m.get("name"), m.get("model"))]
    if len(models) != 1 or models[0].get("digest") != protocol["model_digest"]:
        raise ValueError("Observed model differs from its predeclared digest")
    output = Path(output).resolve()
    if output.exists():
        raise ValueError("Each inference run requires a new output directory; preserve previous failures")
    output.mkdir(parents=True)
    shutil.copyfile(observed_metadata, output / "observed-model-metadata.json")
    env.update(KEUM_LLM_MODEL=protocol["model"], KEUM_LLM_RETRIES="0")
    began = datetime.now(timezone.utc).isoformat()
    command = [sys.executable, "concept_engine/evaluate_selection.py", "--benchmark", str(PACKAGE / "benchmark.json"),
               "--mode", "live", "--retrieval", protocol["retrieval"], "--k", str(protocol["k"]),
               "--preregistered-gates", "--model-metadata", str(output / "observed-model-metadata.json"),
               "--timeout", str(protocol["evaluation_timeout_seconds"]), "--request-timeout", "60",
               "--out", str(output / "live.json")]
    with (output / "evaluation.log").open("w", encoding="utf-8") as log:
        result = subprocess.run(command, cwd=baseline, env=env, stdout=log, stderr=subprocess.STDOUT)
    report = read(output / "live.json") if (output / "live.json").is_file() else {}
    summary = {"schema": "keum.isolated-rag-run.v1", "started_at": began,
               "finished_at": datetime.now(timezone.utc).isoformat(), "baseline_commit": protocol["baseline_commit"],
               "seal_sha256": sha(package / "seal.json"), "exit_code": result.returncode,
               "status": "passed" if result.returncode == 0 and report.get("gates_passed") is True else "failed",
               "quality_gates_passed": report.get("gates_passed"), "gate_failures": report.get("gate_failures"),
               "case_count": report.get("case_count"), "raw_model": report.get("selection_quality"),
               "pipeline": report.get("end_to_end_quality"), "retrieval": report.get("retrieval"),
               "independent_human_validation": False,
               "scope": "First unseen AI-authored suite against a frozen baseline; subsequent runs are exposed regressions. Registry selection is not page-level source verification.",
               "files_sha256": {p.name: sha(p) for p in sorted(output.iterdir()) if p.is_file()}}
    save_new(output / "summary.json", summary)
    print(json.dumps({k: summary[k] for k in ("status", "case_count", "gate_failures", "raw_model", "pipeline")}))
    return int(summary["status"] != "passed")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("seal", "verify", "run"))
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--observed-metadata", type=Path)
    args = parser.parse_args(argv)
    if args.action == "seal":
        seal(args.baseline)
    elif args.action == "verify":
        verify(args.baseline)
    else:
        if args.output is None or args.observed_metadata is None:
            parser.error("run requires --output and --observed-metadata")
        return run(args.baseline, args.output, args.observed_metadata)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
