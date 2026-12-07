"""Freeze and verify a separately authored suite before any evaluation.

This verifies file bindings and explicit operator declarations. It cannot prove
that authors are independent or that no person previously saw the questions.
Existing exposed suites cannot be certified by this intake.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re

from evaluate_selection import build, model_identity, validate_benchmark
from knowledge_service.evaluation_acceptance import FIXTURE_GATES, read
from knowledge_service.runtime_state import digest

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_POLICY = "data/rag_selection_policy_freeze_2026-12-06-retrieval.json"
EXPOSED = ("data/rag_selection_benchmark_current.json", "data/rag_selection_holdout_2026-12-03.json",
           "data/rag_selection_challenge_2026-12-03.json", "data/isolated_rag_2026-12-04/benchmark.json")
DECLARATION_KEYS = {"schema", "suite_author", "implementation_author", "evaluation_operator", "suite_authored_at",
                    "suite_sealed_at", "implementer_had_seen_cases", "evaluation_started", "labels_review_status"}
REQUIRED_IMPLEMENTATION_FILES = {"concept_engine/" + name for name in (
    "selection_policy.py", "grounded_answer.py", "knowledge_graph.py", "lexical_retrieval.py", "knowledge_platform.py", "evaluate_selection.py")}


def bound(root, name):
    relative = Path(name)
    if relative.is_absolute() or ".." in relative.parts or relative.as_posix() != name:
        raise ValueError("Paths must be canonical repository-relative files")
    path = (root / relative).resolve()
    if not path.is_relative_to(root.resolve()) or not path.is_file():
        raise ValueError("Input is missing or escapes the repository")
    return {"path": name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


def timestamp(value):
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("Declaration timestamps need an explicit timezone")
    return parsed


def prepare(root, paths, graph, frozen_at):
    root = Path(root)
    if set(paths) != {"benchmark", "declaration", "policy", "model_metadata"}:
        raise ValueError("Exactly four intake input paths are required")
    bindings = {key: bound(root, value) for key, value in paths.items()}
    canonical_inputs = {name: bound(root, name)["sha256"] for name in ("data/catalog.json", "data/references.json")}
    data = {key: read(root / row["path"]) for key, row in bindings.items()}
    declaration, policy, benchmark = data["declaration"], data["policy"], data["benchmark"]
    if policy.get("schema") != "keum.rag_implementation_freeze.v1":
        raise ValueError("An explicit versioned implementation freeze is required")
    if set(declaration) != DECLARATION_KEYS or declaration["schema"] != "keum.blinded-suite-declaration.v1":
        raise ValueError("Unsupported or incomplete declaration")
    for key in ("suite_author", "implementation_author", "evaluation_operator", "labels_review_status"):
        if not isinstance(declaration[key], str) or not declaration[key].strip():
            raise ValueError("Named actors and label-review status are required")
    if declaration["suite_author"].strip().casefold() == declaration["implementation_author"].strip().casefold():
        raise ValueError("Suite author and implementation author must be distinct declared actors")
    if declaration["implementer_had_seen_cases"] is not False or declaration["evaluation_started"] is not False:
        raise ValueError("Exposed or already evaluated suites require regression labeling")
    if not timestamp(policy["frozen_at"]) < timestamp(declaration["suite_authored_at"]) <= timestamp(declaration["suite_sealed_at"]) <= timestamp(frozen_at):
        raise ValueError("Policy must be frozen before suite authoring, sealing and intake")
    if timestamp(frozen_at) > datetime.now(timezone.utc):
        raise ValueError("Intake time cannot be in the future")
    expected = policy["implementation_files_sha256"]
    if not isinstance(expected, dict) or not REQUIRED_IMPLEMENTATION_FILES.issubset(expected) or any(
            not isinstance(value, str) or re.fullmatch(r"[0-9a-f]{64}", value) is None for value in expected.values()):
        raise ValueError("Policy freeze must bind every required selector implementation file with a SHA-256 digest")
    current = {name: bound(root, name)["sha256"] for name in expected}
    if current != expected or digest(current) != policy["implementation_digest_sha256"]:
        raise ValueError("Implementation differs from the pre-authoring policy freeze")
    validate_benchmark(benchmark, graph)
    if benchmark.get("registry_policy") != "require_exact_snapshot":
        raise ValueError("Blinded intake requires an exact registry snapshot")
    registration = benchmark.get("pre_registration", {})
    thresholds = registration.get("thresholds", {})
    if set(thresholds) != set(FIXTURE_GATES) or any(type(value) not in (int, float) or not 0 <= value <= 1 for value in thresholds.values()):
        raise ValueError("Every gate must be frozen as a numeric threshold")
    if registration.get("retrieval") not in {"lexical", "fixture"} or registration.get("k") != 8:
        raise ValueError("A supported complete retrieval contract is required")
    known_queries = set()
    for name in EXPOSED:
        if (root / name).is_file():
            prior = read(root / name)
            known_queries.update(case["query"].strip().casefold() for case in prior["cases"])
            if bindings["benchmark"]["sha256"] == bound(root, name)["sha256"]:
                raise ValueError("Known exposed benchmark cannot be admitted as blinded")
    if any(case["query"].strip().casefold() in known_queries for case in benchmark["cases"]):
        raise ValueError("Known exposed question reused in proposed suite")
    metadata = data["model_metadata"]
    if not isinstance(metadata.get("models"), list) or len(metadata["models"]) != 1:
        raise ValueError("Intake metadata must identify exactly one chosen model")
    identity = model_identity(metadata, metadata["models"][0].get("name"))
    if len(identity["digest"]) != 64 or any(c not in "0123456789abcdef" for c in identity["digest"]):
        raise ValueError("Chosen model needs an immutable digest")
    return {"schema": "keum.blinded-suite-intake.v1", "frozen_at": frozen_at, "status": "frozen_operator_attestation",
            "inputs": bindings, "canonical_inputs_sha256": canonical_inputs,
            "implementation_digest_sha256": policy["implementation_digest_sha256"],
            "registry_text_sha256": benchmark["registry_text_sha256_at_authoring"],
            "model_identity": identity, "case_count": len(benchmark["cases"]),
            "pre_registration": registration, "declaration": declaration,
            "blinding_independently_verified": False, "independent_human_validation": False,
            "scope": "Exact pre-evaluation file/policy/model bindings and operator declarations only; no empirical generalization or scientific claim"}


def verify(root, manifest, graph):
    expected = read(manifest)
    paths = {key: value["path"] for key, value in expected["inputs"].items()}
    actual = prepare(Path(root), paths, graph, expected["frozen_at"])
    if expected != actual:
        raise ValueError("Frozen intake changed or no longer matches policy, suite, declarations or model")
    return actual


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    create = sub.add_parser("freeze")
    for name in ("benchmark", "declaration", "model-metadata"):
        create.add_argument("--" + name, required=True)
    create.add_argument("--policy", default=DEFAULT_POLICY)
    create.add_argument("--out", type=Path, required=True)
    check = sub.add_parser("verify")
    check.add_argument("--manifest", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.action == "freeze":
        paths = {"benchmark": args.benchmark, "declaration": args.declaration,
                 "model_metadata": args.model_metadata, "policy": args.policy}
        report = prepare(ROOT, paths, build(), datetime.now(timezone.utc).isoformat())
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("x", encoding="utf-8") as handle:
            handle.write(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    else:
        report = verify(ROOT, args.manifest, build())
    print(json.dumps({key: report[key] for key in ("status", "case_count", "blinding_independently_verified", "independent_human_validation")}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
