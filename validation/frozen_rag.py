"""Prepare, seal and run a new AI-authored suite against an immutable commit.

Preparation exposes registry text only and excludes all previous candidate IDs.
It generates no questions or gold. Author/operator isolation is an attestation,
not an independently verified identity or a human scientific review.
"""
import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

from validation.rag_regression import (MANIFEST, ROOT, digest, read, sha, verify_manifest, write_new,
                                      DEFAULT_LLM_DIGEST, DEFAULT_LLM_MODEL)

HARNESS = Path("validation/frozen_rag.py")
FILES = ("protocol.json", "author-catalog.json", "benchmark.json", "declaration.json", "model-metadata.json")
EXPOSED = ("data/rag_selection_benchmark_current.json", "data/rag_selection_holdout_2026-12-03.json",
           "data/rag_selection_challenge_2026-12-03.json", "data/isolated_rag_2026-12-04/benchmark.json")


def package_path(root, package):
    package = Path(package)
    if package.is_absolute() or ".." in package.parts:
        raise ValueError("Package must be a canonical repository-relative directory")
    resolved = (root / package).resolve()
    if not resolved.is_relative_to(root.resolve()) or package.parts[:1] != ("data",):
        raise ValueError("Suite package must remain in the repository data directory")
    return resolved


def prepare(package, baseline_commit, root=ROOT):
    if not re.fullmatch(r"[0-9a-f]{40}", baseline_commit):
        raise ValueError("A full immutable baseline commit SHA is required")
    verify_manifest(root)
    manifest = read(root / MANIFEST)
    # The committed input must equal the just-verified working bytes. A dirty
    # implementation cannot acquire the identity of an older commit.
    bindings = {**manifest["implementation_files_sha256"], **manifest["canonical_inputs_sha256_at_freeze"],
                MANIFEST.as_posix(): sha(root / MANIFEST), HARNESS.as_posix(): sha(root / HARNESS)}
    for name, expected in bindings.items():
        committed = subprocess.check_output(["git", "show", baseline_commit + ":" + name], cwd=root)
        if hashlib.sha256(committed).hexdigest() != expected:
            raise ValueError("Baseline commit differs from the frozen implementation: " + name)
    output = package_path(root, package)
    if output.exists():
        raise ValueError("A prepared author package must never be replaced")
    excluded = set()
    exposed_files = set(EXPOSED) | {path.relative_to(root).as_posix() for path in root.glob("data/isolated_rag_*/benchmark.json")}
    for name in sorted(exposed_files):
        for case in read(root / name)["cases"]:
            excluded.update(case["candidate_ids"])
            excluded.update(case["relevant_ids"])
    records = sorted(({"id": "concept:" + str(row["id"]), "label": row["name"], "description": row["description"]}
                      for row in read(root / "data/catalog.json")), key=lambda row: row["id"])
    eligible = [row for row in records if row["id"] not in excluded]
    packet = {"schema": "keum.isolated-author-packet.v2", "created_at": datetime.now(timezone.utc).isoformat(),
              "registry_text_sha256": digest(records), "baseline_commit": baseline_commit,
              "excluded_ids": sorted(excluded), "eligible_concepts": eligible,
              "record_sha256": {row["id"]: digest(row) for row in eligible},
              "scope": "Registry-only author input. No implementation, previous questions, answers or model results are included."}
    write_new(output / "author-catalog.json", packet)
    previous_protocol = read(root / "data/isolated_rag_2026-12-04/protocol.json")
    protocol = {"schema": "keum.frozen-rag-protocol.v1", "prepared_at": datetime.now(timezone.utc).isoformat(),
                "baseline_commit": baseline_commit, "implementation_manifest": MANIFEST.as_posix(),
                "implementation_manifest_sha256": sha(root / MANIFEST), "harness_sha256": sha(root / HARNESS),
                "harness_dependencies_sha256": {"validation/rag_regression.py": sha(root / "validation/rag_regression.py")},
                "author_packet_sha256": sha(output / "author-catalog.json"),
                "case_count": 60, "language_counts": {"ru": 30, "en": 30},
                "kind_counts": {"single": 32, "multi": 8, "abstain": 20},
                "minimum_distinct_positive_targets": 48,
                "retrieval": "lexical", "k": 8, "thresholds": previous_protocol["thresholds"],
                "model": DEFAULT_LLM_MODEL, "model_digest": DEFAULT_LLM_DIGEST,
                "evaluation_timeout_seconds": 1800, "request_timeout_seconds": 60,
                "independent_human_validation": False,
                "isolation": "A separately started AI author sees only this protocol and author packet; operator attestation."}
    write_new(output / "protocol.json", protocol)
    write_new(output / "model-metadata.json", {"models": [{"name": DEFAULT_LLM_MODEL, "model": DEFAULT_LLM_MODEL,
                                                           "digest": DEFAULT_LLM_DIGEST}],
                                              "scope": "Expected identity for intake, not observed runtime metadata"})
    return {"status": "prepared_before_authoring", "package": str(package), "baseline_commit": baseline_commit,
            "eligible_concept_count": len(eligible), "excluded_concept_count": len(excluded),
            "protocol_sha256": sha(output / "protocol.json"), "questions_generated": 0}


def check_package(package, root=ROOT):
    path = package_path(root, package)
    protocol, packet = read(path / "protocol.json"), read(path / "author-catalog.json")
    if protocol.get("schema") != "keum.frozen-rag-protocol.v1" or sha(root / HARNESS) != protocol["harness_sha256"]:
        raise ValueError("Unsupported or changed pre-authoring harness")
    dependencies = protocol.get("harness_dependencies_sha256", {})
    if set(dependencies) != {"validation/rag_regression.py"} or {name: sha(root / name) for name in dependencies} != dependencies:
        raise ValueError("Pre-authoring harness dependency changed")
    if sha(path / "author-catalog.json") != protocol["author_packet_sha256"]:
        raise ValueError("Author packet changed after preparation")
    benchmark = read(path / "benchmark.json")
    registration = benchmark["pre_registration"]
    for key in ("thresholds", "retrieval", "k", "baseline_commit"):
        if registration[key] != protocol[key]:
            raise ValueError("Pre-authoring evaluation contract changed: " + key)
    if registration["protocol_sha256"] != sha(path / "protocol.json"):
        raise ValueError("Benchmark does not bind the original protocol")
    if benchmark.get("registry_text_sha256_at_authoring") != packet["registry_text_sha256"] or \
            benchmark.get("registry_policy") != "require_exact_snapshot":
        raise ValueError("Exact registry snapshot is required")
    if benchmark.get("independent_human_validation") is not False:
        raise ValueError("AI authorship cannot certify human validation")
    cases = benchmark["cases"]
    if any(not isinstance(row.get("id"), str) or not row["id"].strip() or
           not isinstance(row.get("query"), str) or not row["query"].strip() for row in cases) or \
            len({row["id"] for row in cases}) != len(cases):
        raise ValueError("Unique case IDs and nonempty questions are required")
    if len(cases) != protocol["case_count"] or Counter(row["language"] for row in cases) != protocol["language_counts"] or \
            Counter(row["kind"] for row in cases) != protocol["kind_counts"]:
        raise ValueError("The complete predeclared suite composition is required")
    known = {row["id"]: row for row in packet["eligible_concepts"]}
    targets = set()
    for row in cases:
        ids = row["candidate_ids"]
        if not 1 <= len(ids) <= 5 or len(set(ids)) != len(ids) or not set(ids).issubset(known):
            raise ValueError("Previously exposed, repeated or excessive candidates")
        expected = row["relevant_ids"]
        if len(set(expected)) != len(expected) or not set(expected).issubset(ids):
            raise ValueError("Gold must be a unique subset of the eligible candidate pool")
        if len(expected) != {"single": 1, "multi": 2, "abstain": 0}[row["kind"]]:
            raise ValueError("Gold cardinality does not match the predeclared kind")
        if row.get("annotation_source_sha256") != {cid: digest(known[cid]) for cid in ids}:
            raise ValueError("Every candidate must bind its exact source text")
        targets.update(expected)
    if len(targets) < protocol["minimum_distinct_positive_targets"] or \
            len({row["query"].strip().casefold() for row in cases}) != len(cases):
        raise ValueError("Repeated questions or insufficient target diversity")
    return protocol


def _copy_bound(source, destination):
    if source.resolve() == destination.resolve():
        return
    if destination.exists():
        if destination.read_bytes() != source.read_bytes():
            raise ValueError("An existing baseline suite file differs")
        return
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, destination)


def baseline_inputs(package, baseline, root=ROOT):
    protocol = check_package(package, root)
    baseline = Path(baseline).resolve()
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=baseline, text=True).strip()
    if head != protocol["baseline_commit"] or sha(baseline / MANIFEST) != protocol["implementation_manifest_sha256"]:
        raise ValueError("The exact pre-authoring baseline commit and manifest are required")
    verify_manifest(baseline)
    for name in FILES:
        _copy_bound(root / package / name, baseline / package / name)
    return baseline, dict(os.environ, PYTHONPATH=str(baseline / "concept_engine"))


def seal(package, baseline, root=ROOT):
    path = package_path(root, package)
    if (path / "seal.json").exists() or (path / "intake.json").exists():
        raise ValueError("An existing seal or intake cannot be replaced")
    baseline, env = baseline_inputs(package, baseline, root)
    args = [sys.executable, "-m", "knowledge_service.blinded_suite", "freeze", "--policy", str(MANIFEST)]
    for flag, name in (("benchmark", "benchmark.json"), ("declaration", "declaration.json"), ("model-metadata", "model-metadata.json")):
        args += ["--" + flag, str(package / name)]
    args += ["--out", str(package / "intake.json")]
    subprocess.run(args, cwd=baseline, env=env, check=True)
    _copy_bound(baseline / package / "intake.json", root / package / "intake.json")
    result = {"schema": "keum.frozen-rag-seal.v1", "sealed_at": datetime.now(timezone.utc).isoformat(),
              "files_sha256": {name: sha(path / name) for name in FILES + ("intake.json",)},
              "harness_sha256": sha(root / HARNESS), "evaluation_started": False,
              "implementer_had_seen_cases_at_seal": False, "independent_human_validation": False,
              "isolation_verification": "operator_attestation_not_independently_verified"}
    write_new(path / "seal.json", result)
    return {"status": "sealed_before_inference", "suite_sha256": sha(path / "benchmark.json"),
            "case_count": read(path / "protocol.json")["case_count"]}


def verify(package, baseline, root=ROOT):
    path = package_path(root, package)
    binding = read(path / "seal.json")
    expected_names = set(FILES + ("intake.json",))
    if binding.get("schema") != "keum.frozen-rag-seal.v1" or set(binding["files_sha256"]) != expected_names or \
            binding["files_sha256"] != {name: sha(path / name) for name in expected_names} or \
            binding["harness_sha256"] != sha(root / HARNESS):
        raise ValueError("Sealed inputs or evaluator changed")
    baseline, env = baseline_inputs(package, baseline, root)
    _copy_bound(path / "intake.json", baseline / package / "intake.json")
    subprocess.run([sys.executable, "-m", "knowledge_service.blinded_suite", "verify", "--manifest", str(package / "intake.json")],
                   cwd=baseline, env=env, check=True)
    return baseline, env


def run(package, baseline, output, observed_metadata, root=ROOT):
    baseline, env = verify(package, baseline, root)
    protocol = read(root / package / "protocol.json")
    observed = read(observed_metadata)
    from evaluate_selection import model_identity
    if model_identity(observed, protocol["model"])["digest"] != protocol["model_digest"]:
        raise ValueError("Observed model differs from its predeclared digest")
    output = Path(output).resolve()
    if output.exists():
        raise ValueError("A new inference requires a new output directory")
    output.mkdir(parents=True)
    shutil.copyfile(observed_metadata, output / "observed-model-metadata.json")
    env.update(KEUM_LLM_MODEL=protocol["model"], KEUM_LLM_RETRIES="0")
    began = datetime.now(timezone.utc).isoformat()
    command = [sys.executable, "concept_engine/evaluate_selection.py", "--benchmark", str(package / "benchmark.json"),
               "--mode", "live", "--retrieval", protocol["retrieval"], "--k", str(protocol["k"]),
               "--preregistered-gates", "--model-metadata", str(output / "observed-model-metadata.json"),
               "--timeout", str(protocol["evaluation_timeout_seconds"]), "--request-timeout", str(protocol["request_timeout_seconds"]),
               "--out", str(output / "live.json")]
    with (output / "evaluation.log").open("w", encoding="utf-8") as log:
        executed = subprocess.run(command, cwd=baseline, env=env, stdout=log, stderr=subprocess.STDOUT)
    report = read(output / "live.json") if (output / "live.json").is_file() else {}
    summary = {"schema": "keum.frozen-rag-run.v1", "started_at": began,
               "finished_at": datetime.now(timezone.utc).isoformat(), "baseline_commit": protocol["baseline_commit"],
               "seal_sha256": sha(root / package / "seal.json"), "exit_code": executed.returncode,
               "status": "passed" if executed.returncode == 0 and report.get("gates_passed") is True else "failed",
               "gate_failures": report.get("gate_failures"), "case_count": report.get("case_count"),
               "raw_model": report.get("selection_quality"), "pipeline": report.get("end_to_end_quality"),
               "retrieval": report.get("retrieval"), "independent_human_validation": False,
               "evaluation_role": "AI_isolated_author_against_pre_authoring_frozen_commit; subsequent runs are exposed regressions",
               "files_sha256": {path.name: sha(path) for path in sorted(output.iterdir()) if path.is_file()}}
    write_new(output / "summary.json", summary)
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "seal", "verify", "run"))
    parser.add_argument("--package", type=Path, required=True)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--baseline-commit")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--observed-metadata", type=Path)
    args = parser.parse_args(argv)
    if args.action == "prepare":
        if not args.baseline_commit:
            parser.error("prepare requires --baseline-commit")
        result = prepare(args.package, args.baseline_commit)
    else:
        if args.baseline is None:
            parser.error("seal/verify/run requires --baseline")
        if args.action == "seal":
            result = seal(args.package, args.baseline)
        elif args.action == "verify":
            verify(args.package, args.baseline)
            result = {"status": "verified", "scope": "byte bindings and declared AI author isolation; no inference"}
        else:
            if args.output is None or args.observed_metadata is None:
                parser.error("run requires --output and --observed-metadata")
            result = run(args.package, args.baseline, args.output, args.observed_metadata)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return int(args.action == "run" and result["status"] != "passed")


if __name__ == "__main__":
    raise SystemExit(main())
