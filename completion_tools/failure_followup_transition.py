"""Bind the explicit successor to PR18 without rewriting any published freeze.

Earlier transition verifiers are evaluated against the pinned PR18 inventory.
Their historical scope is retained; this module separately checks every current
replacement, addition, archive, and inherited input. No acceptance flag is inferred
from a source composition or from a successful software check.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re

from completion_tools import snapshots

ROOT = snapshots.ROOT
BASELINE_COMMIT = "db03a1751dad9d577c416131dfd8ae49ea2f6205"
BASELINE_SCOPE = "data/completion_2026-12-10/research-scope-2026-12-11-portability-v2.json"
BASELINE_SCOPE_SHA256 = "e77dd3a237d10969e0ccc269bb25ca8c87687d04e74a501aba71a1178325b71b"
BASELINE_SOURCE_DIGEST = "e9359d043b462a5c0f3268fb7f39537695b5fa239323e720975a92f8fb1d47b1"
ARCHIVE = "data/research_followup_2026-12-11/baseline"
FOLLOWUP_SCOPE = "data/completion_2026-12-10/research-scope-2026-12-11-failure-followup.json"
NEW_SCOPE = "data/completion_2026-12-10/research-scope-2026-12-27-metadata.json"
FOLLOWUP_DIRECTORY = "data/research_followup_2026-12-11"
INPUT_MANIFEST = "data/completion_2026-12-10/research-followup-inputs-2026-12-11.json"
INPUT_SCHEMA = "keum.failure-followup-input-seal.v1"
# Only diagnostics made after sealing may grow without changing the new freeze.
# In particular, ordinary validation/ directories and failed attempts are inputs.
POST_SEAL_DIRECTORIES = (
    FOLLOWUP_DIRECTORY + "/post-seal-validation",
    FOLLOWUP_DIRECTORY + "/post-seal-ci",
)
RUNTIME_EXCLUSIONS = ("**/__pycache__/**", "**/*.pyc", "**/*.pyo", "**/*.tmp", "**/*.partial")
PUBLICATION_INPUTS = (
    "mkdocs/assets/ozone-knot-alignment.png",
    "mkdocs/assets/ozone-knot-alignment.svg",
)
OZONE_TASKS = (
    "r1_height", "r2_height", "r3_height", "r4_height",
    "r3_time-control", "r4_time-control", "r3_ode-control", "r4_ode-control",
)
BUNDLE_INDEXES = tuple(FOLLOWUP_DIRECTORY + "/" + name for name in (
    "selector/artifact-index.json", "selector/retained-replay/manifest.json",
    "selector-second-challenge/manifest.json", "selector-v4-development/final/artifact-index.json",
))
REQUIRED_FOLLOWUP_INPUTS = tuple(FOLLOWUP_DIRECTORY + "/" + name for name in (
    "bibliography/metadata-revision/review.json",
    "bibliography/metadata-revision/active-resolutions.json",
    "bibliography/metadata-revision/remediation-ledger.json",
    "bibliography/github-run-48818009145/receipt.json",
    "bibliography/github-run-48818009145/metadata-conflicts.json.gz",
    "bibliography/github-run-48818009145/remediation-metadata-after.json.gz",
    "primary-passages/manifest.json", "primary-passages/supplement.json",
    "primary-passages/source-checks.json", "primary-passages/source-receipts.json",
    "primary-passages/report.json", "primary-passages/combined-attributions.json",
    "selector/challenge-sealed.json", "selector/seal.json",
    "selector/baseline-evaluation.json", "selector/development-retest.json",
    "selector-second-challenge/evaluate.py", "selector-second-challenge/evaluate_initial.py",
    "selector-second-challenge/suite.json", "selector-second-challenge/seal.json",
    "selector-second-challenge/source_hashes_before.json",
    "selector-second-challenge/runtime_source_hashes_before.json",
    "selector-second-challenge/results.json", "selector-second-challenge/results-compatible.json",
    "selector-v4-development/final/registration.json", "selector-v4-development/final/summary.json",
    "selector-v4-development/final/artifact-index.json",
    "selector-v4-development/final/first-challenge-results.json.gz",
    "selector-v4-development/final/second-challenge-results.json.gz",
    "selector-v4-development/final/retained-replay/report.json",
    "selector-v4-development/final/retained-replay/case-results.json.gz",
    "ozone-knot-diagnosis/report.json", "ozone-knot-aligned/plan.json",
    "ozone-knot-aligned/independent-implementation-seal.json",
    "ozone-knot-aligned/independent-implementation-seal-v2.json",
    "ozone-knot-aligned/independent-implementation-seal-v3.json",
    "ozone-knot-aligned/report.json", "ozone-knot-aligned/independent-audit.json",
    "ozone-change-diagnostic/plan.json", "ozone-change-diagnostic/executed-source.py",
    "ozone-change-diagnostic/report.json", "ozone-figure/manifest.json",
    "ozone-figure/ozone-knot-alignment.csv", "ozone-figure/ozone-knot-alignment.png",
    "ozone-figure/ozone-knot-alignment.svg",
)) + PUBLICATION_INPUTS + BUNDLE_INDEXES
ALLOWED_REPLACEMENTS = (
    ".github/workflows/bibliography-online.yml",
    ".github/workflows/research-evidence-2026-12-11.yml",
    "bibliography_tools/pipeline.py",
    "bibliography_tools/test_pipeline.py",
    "completion_tools/scope.py",
    "completion_tools/snapshots.py",
    "completion_tools/test_portability_scope_transition.py",
    "concept_engine/audit_online_bibliography.py",
    "concept_engine/discover_bibliography.py",
    "concept_engine/reconcile_sources.py",
)
ALLOWED_ADDITIONS = (
    "bibliography_tools/live_metadata_revisions.py",
    "bibliography_tools/passage_followup.py",
    "bibliography_tools/test_live_metadata_revisions.py",
    "bibliography_tools/test_passage_followup.py",
    "completion_tools/failure_followup_transition.py",
    "completion_tools/test_failure_followup_transition.py",
    "concept_engine/bibliography_http.py",
    "concept_engine/test_bibliography_http.py",
    "research_tools/atmosphere_knot_aligned.py",
    "research_tools/diagnose_ozone_knots.py",
    "research_tools/independent_ozone_knot_audit.py",
    "research_tools/ozone_knot_change_diagnostic.py",
    "research_tools/plot_ozone_knots.py",
    "research_tools/selector_explicit_constraints.py",
    "research_tools/selector_literal_fields.py",
    "research_tools/test_atmosphere_knot_aligned.py",
    "research_tools/test_selector_explicit_constraints.py",
    "research_tools/test_selector_independent_challenge.py",
    "research_tools/test_selector_literal_fields.py",
    "scripts/selector_independent_challenge.py",
    "scripts/selector_independent_retest.py",
    "scripts/selector_explicit_constraints_replay.py",
    "scripts/selector_literal_fields_replay.py",
)


def require(condition, message):
    if not condition:
        raise ValueError("Failure follow-up transition: " + message)


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                    separators=(",", ":")).encode()).hexdigest()


def excluded_followup_input(name):
    path = snapshots.safe_name(name)
    return (any(name == prefix or name.startswith(prefix + "/") for prefix in POST_SEAL_DIRECTORIES)
            or "__pycache__" in path.parts or path.suffix in {".pyc", ".pyo", ".tmp", ".partial"})


def followup_input_names(root=ROOT):
    """Inventory every new payload, including Python evaluators under data/."""
    root = Path(root).resolve()
    directory = root / FOLLOWUP_DIRECTORY
    require(directory.is_dir() and not directory.is_symlink(), "missing regular follow-up directory")
    names = set(PUBLICATION_INPUTS)
    for parent, directories, filenames in os.walk(directory, followlinks=False):
        for child in list(directories):
            path = Path(parent) / child
            name = path.relative_to(root).as_posix()
            if excluded_followup_input(name):
                directories.remove(child)
            else:
                require(not path.is_symlink(), "symlinked follow-up directory: " + name)
        for child in filenames:
            path = Path(parent) / child
            name = path.relative_to(root).as_posix()
            if not excluded_followup_input(name):
                snapshots.safe_file(root, name)
                names.add(name)
    for name in names:
        snapshots.safe_file(root, name)
    return sorted(names)


def input_file_binding(root, name):
    path = snapshots.safe_file(root, name)
    before = path.stat()
    hasher = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            hasher.update(chunk)
    after = path.stat()
    require((before.st_ino, before.st_size, before.st_mtime_ns) ==
            (after.st_ino, after.st_size, after.st_mtime_ns), "input changed while hashing: " + name)
    return {"sha256": hasher.hexdigest(), "bytes": after.st_size}


def validate_required_followup_inputs(root, files):
    """A seal cannot call an incomplete campaign or a missing gold set complete.

    These are completeness/provenance checks; the scientific auditors still run
    separately and their original criteria may correctly remain negative.
    """
    missing = sorted(set(REQUIRED_FOLLOWUP_INPUTS) - set(files))
    require(not missing, "critical follow-up inputs missing: " + ", ".join(missing))
    root = Path(root)
    required = set(REQUIRED_FOLLOWUP_INPUTS)
    for index_name in BUNDLE_INDEXES:
        index = json.loads(snapshots.safe_file(root, index_name).read_bytes()).get("files")
        require(type(index) is dict and bool(index), "empty retained selector artifact index")
        for relative, expected in index.items():
            snapshots.safe_name(relative)
            name = (Path(index_name).parent / relative).as_posix()
            require(name in files and files[name] == {"sha256": expected.get("sha256"), "bytes": expected.get("bytes")},
                    "indexed selector evidence missing or changed: " + name)
            required.add(name)
    receipt_name = FOLLOWUP_DIRECTORY + "/bibliography/github-run-48818009145/receipt.json"
    archive = json.loads(snapshots.safe_file(root, receipt_name).read_bytes())
    require(type(archive.get("parts")) is list and bool(archive["parts"]), "complete failed bibliography archive required")
    for part in [*archive["parts"], archive["job_log"]]:
        name = part.get("path")
        snapshots.safe_name(name)
        require(name in files and files[name] == {"sha256": part.get("sha256"), "bytes": part.get("bytes")},
                "failed bibliography archive part or log missing or changed: " + name)
        required.add(name)
    for member in archive.get("files", {}).values():
        name = member.get("path")
        snapshots.safe_name(name)
        require(name in files and files[name]["sha256"] == member.get("stored_sha256"),
                "failed bibliography diagnostic member missing or changed: " + name)
        required.add(name)
    campaign = FOLLOWUP_DIRECTORY + "/ozone-knot-aligned"
    plan = json.loads(snapshots.safe_file(root, campaign + "/plan.json").read_bytes())
    require(plan.get("schema") == "keum.ozone-knot-aligned.v1" and
            plan.get("plan_sha256") == digest({name: value for name, value in plan.items() if name != "plan_sha256"}),
            "ozone plan identity differs")
    require(type(plan.get("sources_sha256")) is dict and bool(plan["sources_sha256"]), "ozone sources must be archived")
    require(set(plan.get("tasks", {})) == set(OZONE_TASKS), "eight preregistered ozone tasks required")
    expected_receipts = {campaign + "/receipts/" + name + ".json" for name in OZONE_TASKS}
    present_receipts = {name for name in files if name.startswith(campaign + "/receipts/") and name.endswith(".json")}
    require(present_receipts == expected_receipts, "ozone receipt set is incomplete or extended")
    referenced_parts = set()
    for task in OZONE_TASKS:
        receipt = json.loads(snapshots.safe_file(root, campaign + "/receipts/" + task + ".json").read_bytes())
        require(receipt.get("task") == task and receipt.get("plan_sha256") == plan.get("plan_sha256"),
                "ozone receipt identity differs: " + task)
        parts = receipt.get("parts")
        require(type(parts) is list and bool(parts), "full ozone payload parts required: " + task)
        for index, part in enumerate(parts):
            relative = "results/" + task + ".json.gz.part" + f"{index:03d}"
            require(part.get("path") == relative, "ozone payload parts are missing, reordered, or external")
            name = campaign + "/" + relative
            require(name in files and files[name] == {"sha256": part.get("sha256"), "bytes": part.get("bytes")},
                    "ozone payload part is missing or changed: " + name)
            referenced_parts.add(name)
        require(sum(part["bytes"] for part in parts) == receipt.get("compressed_bytes"),
                "incomplete compressed ozone payload: " + task)
        require(campaign + "/summaries/" + task + ".json" in files, "ozone summary missing: " + task)
    require({name for name in files if name.startswith(campaign + "/results/")} == referenced_parts,
            "unreceipted ozone result payload")
    for relative, expected in plan.get("sources_sha256", {}).items():
        snapshots.safe_name(relative)
        name = campaign + "/executed-sources/" + relative
        require(name in files and files[name]["sha256"] == expected, "archived ozone source missing or changed: " + relative)
    report = json.loads(snapshots.safe_file(root, campaign + "/report.json").read_bytes())
    require(report.get("completed_runs") == len(OZONE_TASKS) and report.get("plan_sha256") == plan.get("plan_sha256"),
            "complete ozone report required before sealing")
    return sorted(required | expected_receipts | referenced_parts |
                  {campaign + "/summaries/" + name + ".json" for name in OZONE_TASKS} |
                  {campaign + "/executed-sources/" + name for name in plan.get("sources_sha256", {})})


def followup_input_inventory(root=ROOT):
    names = followup_input_names(root)
    # Check critical names before hashing potentially large, unfinished outputs.
    missing = sorted(set(REQUIRED_FOLLOWUP_INPUTS) - set(names))
    require(not missing, "critical follow-up inputs missing: " + ", ".join(missing))
    files = {name: input_file_binding(root, name) for name in names}
    required = validate_required_followup_inputs(root, files)
    require(followup_input_names(root) == names, "follow-up input set changed while hashing")
    return files, required


def followup_input_bindings(root=ROOT):
    """Bind the seal itself and reject changed, missing, or extra new inputs."""
    raw = snapshots.safe_file(root, INPUT_MANIFEST).read_bytes()
    manifest = json.loads(raw)
    require(manifest.get("schema") == INPUT_SCHEMA and
            manifest.get("baseline_scope_sha256") == BASELINE_SCOPE_SHA256 and
            manifest.get("input_roots") == [FOLLOWUP_DIRECTORY] and
            manifest.get("publication_inputs") == list(PUBLICATION_INPUTS) and
            manifest.get("post_seal_directories") == list(POST_SEAL_DIRECTORIES) and
            manifest.get("runtime_exclusions") == list(RUNTIME_EXCLUSIONS), "follow-up input seal scope changed")
    files, required = followup_input_inventory(root)
    require(manifest.get("files") == files, "sealed follow-up input set or bytes changed")
    require(manifest.get("required_inputs") == required and
            manifest.get("input_digest_sha256") == digest(files), "follow-up input completeness or digest changed")
    require(manifest.get("scientific_acceptance_asserted") is False and
            manifest.get("independent_human_validation") is False, "input seal cannot assert scientific acceptance")
    return {INPUT_MANIFEST: hashlib.sha256(raw).hexdigest(),
            **{name: binding["sha256"] for name, binding in files.items()}}


def seal_inputs(root=ROOT):
    """Create the one-time input seal after all result writers have finished."""
    root = Path(root).resolve()
    target = root / INPUT_MANIFEST
    require(not target.exists(), "never overwrite a follow-up input seal")
    require(not any((root / path).exists() for path in (FOLLOWUP_SCOPE, NEW_SCOPE)),
            "input seal must precede the successor source freeze")
    files, required = followup_input_inventory(root)
    manifest = {"schema": INPUT_SCHEMA, "sealed_at_utc": datetime.now(timezone.utc).isoformat(),
                "baseline_scope_sha256": BASELINE_SCOPE_SHA256, "input_roots": [FOLLOWUP_DIRECTORY],
                "publication_inputs": list(PUBLICATION_INPUTS), "post_seal_directories": list(POST_SEAL_DIRECTORIES),
                "runtime_exclusions": list(RUNTIME_EXCLUSIONS), "required_inputs": required,
                "files": files, "input_digest_sha256": digest(files),
                "scientific_acceptance_asserted": False, "independent_human_validation": False}
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("x", encoding="utf-8") as stream:
        json.dump(manifest, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write("\n")
    bindings = followup_input_bindings(root)
    return {"status": "sealed", "input_manifest": INPUT_MANIFEST, "input_manifest_sha256": bindings[INPUT_MANIFEST],
            "new_input_count": len(files), "required_input_count": len(required),
            "post_seal_directories": list(POST_SEAL_DIRECTORIES), "scientific_acceptance_asserted": False}


def baseline(root=ROOT):
    raw = snapshots.safe_file(root, BASELINE_SCOPE).read_bytes()
    require(hashlib.sha256(raw).hexdigest() == BASELINE_SCOPE_SHA256,
            "published PR18 freeze changed")
    frozen = json.loads(raw)
    require(frozen.get("schema") == "keum.composed-research-scope.v1"
            and len(frozen.get("files_sha256", {})) == 445
            and frozen.get("source_digest_sha256") == digest(frozen["files_sha256"]) == BASELINE_SOURCE_DIGEST,
            "published PR18 source identity changed")
    return frozen


def historical_transitions(root=ROOT):
    from completion_tools import research_scope_transition, portability_scope_transition, portability_revision_transition

    sources = baseline(root)["files_sha256"]
    return {
        "pr17_to_research": research_scope_transition.compare_current(root, sources),
        "portability": portability_scope_transition.compare_current(root, sources),
        "portability_revision": portability_revision_transition.compare_current(root, sources),
    }


def original_input_bindings(root, current_sources):
    require(type(current_sources) is dict and current_sources, "missing current inventory")
    for name, value in current_sources.items():
        snapshots.safe_name(name)
        require(type(value) is str and re.fullmatch(r"[0-9a-f]{64}", value), "malformed source hash")
    previous = baseline(root)
    before = previous["files_sha256"]
    require(not (set(before) - set(current_sources)), "published source removed")
    changed = sorted(name for name, old in before.items() if current_sources.get(name) != old)
    require(set(changed).issubset(ALLOWED_REPLACEMENTS),
            "undeclared source replacement: " + ", ".join(sorted(set(changed) - set(ALLOWED_REPLACEMENTS))))
    added = sorted(set(current_sources) - set(before))
    require(added == sorted(ALLOWED_ADDITIONS),
            "source additions differ from explicit follow-up: " + ", ".join(added))
    bindings = dict(previous["original_inputs_sha256"])
    bindings[BASELINE_SCOPE] = BASELINE_SCOPE_SHA256
    bindings[ARCHIVE + "/research-scope-2026-12-11-portability-v2.json"] = BASELINE_SCOPE_SHA256
    for name in ALLOWED_REPLACEMENTS:
        require(name in before, "replacement missing from baseline")
        bindings[ARCHIVE + "/source/" + name] = before[name]
    # scope.verify_byte_scope checks every inherited payload against these
    # returned bindings. Check the new archives here without rehashing the large
    # inherited evidence multiple times during one preflight.
    for name, expected in bindings.items():
        if not (name == BASELINE_SCOPE or name.startswith(ARCHIVE + "/")):
            continue
        require(hashlib.sha256(snapshots.safe_file(root, name).read_bytes()).hexdigest() == expected,
                "archived or inherited input changed: " + name)
    historical_transitions(root)
    return dict(sorted(bindings.items()))


def compare_current(root, current_sources):
    previous = baseline(root)
    bindings = original_input_bindings(root, current_sources)
    before = previous["files_sha256"]
    changed = sorted(name for name, expected in before.items() if current_sources[name] != expected)
    return {
        "schema": "keum.failure-followup-source-transition.v1",
        "status": "permitted_transition",
        "baseline_commit": BASELINE_COMMIT,
        "baseline_scope": BASELINE_SCOPE,
        "baseline_scope_sha256": BASELINE_SCOPE_SHA256,
        "previous_source_count": len(before),
        "current_source_count": len(current_sources),
        "unchanged_previous_source_count": len(before) - len(changed),
        "replaced_sources": {name: {"previous_sha256": before[name], "current_sha256": current_sources[name],
                                    "archive": ARCHIVE + "/source/" + name} for name in changed},
        "added_sources_sha256": {name: current_sources[name] for name in sorted(set(current_sources) - set(before))},
        "original_input_count": len(previous["original_inputs_sha256"]),
        "original_input_bindings_preserved": True,
        "bound_input_count": len(bindings),
        "historical_transition_scope": "exact published PR18 inventory, not current successor sources",
        "historical_transitions": historical_transitions(root),
        "current_source_digest_sha256": digest(current_sources),
        "historical_scientific_evidence_modified": False,
        "new_model_inference": False,
        "solver_calls_by_this_verifier": 0,
        "scientific_acceptance_asserted": False,
    }


def verify(root=ROOT):
    from completion_tools import concave_transition, scope

    require(scope.EXTENSION.as_posix() == NEW_SCOPE, "a separate successor freeze is required")
    manifest, _ = scope.verify_byte_scope(root)
    current = scope.source_files(root)
    previous, bindings = concave_transition.check(root, current)
    report = compare_current(root, previous)
    report["historical_transition_scope"] = FOLLOWUP_SCOPE
    report["live_source_count"] = len(current)
    report["live_source_digest_sha256"] = digest(current)
    bindings.update(original_input_bindings(root, previous))
    followup = followup_input_bindings(root)
    for name, expected in followup.items():
        require(name not in bindings or bindings[name] == expected, "conflicting successor input binding")
        bindings[name] = expected
    require(all(manifest["original_inputs_sha256"].get(name) == expected for name, expected in bindings.items()),
            "successor freeze omits an archived or inherited binding")
    report.update(status="verified", successor_scope=NEW_SCOPE,
                  successor_scope_sha256=scope.file_sha(root, NEW_SCOPE),
                  successor_input_manifest=INPUT_MANIFEST, successor_input_manifest_sha256=followup[INPUT_MANIFEST],
                  new_input_count=len(followup) - 1, bound_input_count=len(bindings))
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("verify", "preflight", "seal-inputs", "verify-inputs"))
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args(argv)
    try:
        if args.action == "seal-inputs":
            report = seal_inputs(args.root)
        elif args.action == "verify-inputs":
            bindings = followup_input_bindings(args.root)
            report = {"status": "verified", "input_manifest": INPUT_MANIFEST,
                      "input_manifest_sha256": bindings[INPUT_MANIFEST], "new_input_count": len(bindings) - 1}
        elif args.action == "preflight":
            from completion_tools import concave_transition, scope
            current = scope.source_files(args.root)
            previous, _ = concave_transition.check(args.root, current)
            report = compare_current(args.root, previous)
            report.update(historical_transition_scope=FOLLOWUP_SCOPE, live_source_count=len(current),
                          live_source_digest_sha256=digest(current))
        else:
            report = verify(args.root)
    except (OSError, ValueError, KeyError, TypeError) as error:
        report = {"schema": "keum.failure-followup-source-transition.v1", "status": "failed", "error": str(error)}
    print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))
    return int(report["status"] == "failed")


if __name__ == "__main__":
    raise SystemExit(main())
