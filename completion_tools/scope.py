"""Verify v11.1 composed with the published atmosphere and bibliography work.

Published checkpoints are not edited or re-labelled. Their original verifiers
run in separately reconstructed, Git-tree-pinned directories. This module
independently binds and checks the actual current workspace, including every
new source file and the exact declared workflow transformations.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

from completion_tools import concave_transition, failure_followup_transition, snapshots, workflows

ROOT = snapshots.ROOT
# Keep the published 390-, 438- and 444-source compositions exact.
# Each portability revision receives a separate append-only composition freeze.
EXTENSION = Path(failure_followup_transition.NEW_SCOPE)
SELECTOR_MANIFEST = Path("data/rag_selection_policy_freeze_2026-12-08-selector-v11-1.json")
SELECTOR_MANIFEST_SHA = "b543184e4e1c38e692b48fcaaf6ff2109b5ed5db5edc0bdde2b055a575a2e36e"
MAIN_FIXTURE = "concept_engine/test_replay_source_review.py"
SOURCE_ROOTS = (
    ".github/workflows", "concept_engine", "knowledge_service", "validation", "evidence_tools",
    "bibliography_tools", "ci_support", "research_tools", "completion_tools", "scripts",
    "web_support", "astronomy", "reconstruction", "vector_engine", "formalization", "labs", "demos",
)
SOURCE_SUFFIXES = {".py", ".js", ".mjs", ".cjs", ".ts", ".html", ".css", ".lean", ".toml", ".yml", ".yaml"}
ROOT_SOURCES = {"compose.knowledge.yml"}
HISTORICAL_ONLY_TESTS = {"bibliography_tools.test_ci_extension": "main"}


class HistoricalVerificationError(ValueError):
    def __init__(self, reports):
        super().__init__("Original source-specific verifier failed; diagnostics are retained")
        self.diagnostics = {"historical_execution": reports, "published_sources": snapshots.PINNED}


def require(condition, message):
    if not condition:
        raise ValueError("Composed scope: " + message)


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                    separators=(",", ":")).encode()).hexdigest()


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def file_sha(root, name):
    return snapshots.sha256(snapshots.safe_file(root, name).read_bytes())


def is_source(name):
    path = Path(name)
    if any(part in {"__pycache__", "node_modules", ".pytest_cache", ".mypy_cache", "build"} for part in path.parts):
        return False
    return name in ROOT_SOURCES or (path.suffix in SOURCE_SUFFIXES and
        any(name.startswith(prefix + "/") for prefix in SOURCE_ROOTS))


def source_files(root=ROOT):
    root = Path(root).resolve()
    names = set(ROOT_SOURCES)
    for prefix in SOURCE_ROOTS:
        for path in (root / prefix).rglob("*"):
            name = path.relative_to(root).as_posix()
            if path.is_file() and is_source(name):
                names.add(name)
    return {name: file_sha(root, name) for name in sorted(names)}


def selector_manifest(root=ROOT):
    require(file_sha(root, SELECTOR_MANIFEST.as_posix()) == SELECTOR_MANIFEST_SHA,
            "published selector-v11.1 checkpoint changed")
    return read(Path(root) / SELECTOR_MANIFEST)


def protected_source_files(root=ROOT):
    """Use v11.1 selector sources and main's independent existing extensions."""
    tables = {scope: {row["path"]: row for row in snapshots.inventory(scope, root)["files"]}
              for scope in snapshots.PINNED}
    expected = {name: row["sha256"] for name, row in tables["main"].items() if is_source(name)}
    selector = selector_manifest(root)
    for name in selector["implementation_files_sha256"]:
        if not name.startswith(".github/") and name != MAIN_FIXTURE:
            expected[name] = tables["selector"][name]["sha256"]
    for name in ("scripts/selector_v11_repeats.py", "scripts/test_selector_v11_repeats.py",
                 ".github/workflows/evidence-bundle.yml", ".github/workflows/selector-v11.yml"):
        expected[name] = tables["selector"][name]["sha256"]
    for name in workflows.CHANGED:
        expected[name] = snapshots.sha256(workflows.transformed(name, root).encode())
    # Exact old bytes for these explicitly named repairs are retained and checked
    # by failure_followup_transition; current bytes receive their own new freeze.
    for name in failure_followup_transition.ALLOWED_REPLACEMENTS:
        expected.pop(name, None)
    # Keep each protected demo bound to its exact successor bytes. The old
    # bytes remain replayable against both independent Git inventories.
    for name, row in concave_transition.delta(root)["replaced"].items():
        if name in expected:
            require(expected[name] == row["before"], "different historical demo: " + name)
            expected[name] = row["after"]
    return expected


def original_input_files(root=ROOT):
    selector = selector_manifest(root)
    files = {SELECTOR_MANIFEST.as_posix(): SELECTOR_MANIFEST_SHA}
    for key in ("historical_failure_files_sha256", "historical_evaluation_files_sha256",
                "historical_manifest_files_sha256", "canonical_inputs_sha256_at_freeze",
                "isolated_suite_files_sha256", "prospective_holdout_files_sha256"):
        for name, expected in selector[key].items():
            require(name not in files or files[name] == expected, "conflicting input declarations")
            files[name] = expected
    main_rows = {row["path"]: row for row in snapshots.inventory("main", root)["files"]}
    for name in ("data/page_attributions.json", "data/bibliography_remediation_2026-12-10/ci-extension.json"):
        files[name] = main_rows[name]["sha256"]
    for source in snapshots.PINNED:
        files[snapshots.inventory_path(source).as_posix()] = snapshots.INVENTORY_SHA256[source]
    # Bind the published PR17 and both previous PR18 compositions in addition
    # to the older exact snapshots. Their source and evidence bytes stay exact.
    # This check lives with the input contract so byte-scope unit fixtures that
    # explicitly replace original_input_files keep their synthetic scope.
    previous, archived = concave_transition.check(root, source_files(root))
    for transition_inputs in (archived, failure_followup_transition.original_input_bindings(root, previous)):
        for name, expected in transition_inputs.items():
            require(name not in files or files[name] == expected, "conflicting prior composition binding")
            files[name] = expected
    for name, expected in failure_followup_transition.followup_input_bindings(root).items():
        require(name not in files or files[name] == expected, "conflicting successor input binding")
        files[name] = expected
    return dict(sorted(files.items()))


def verify_byte_scope(root=ROOT):
    root = Path(root).resolve()
    workflows.verify(root)
    protected = protected_source_files(root)
    current = source_files(root)
    require(all(current.get(name) == expected for name, expected in protected.items()),
            "published implementation or undeclared workflow changed")
    original = original_input_files(root)
    require(all(file_sha(root, name) == expected for name, expected in original.items()),
            "historical evidence, graph inputs, gold, prospective review or freeze changed")
    manifest = read(root / EXTENSION)
    require(manifest.get("schema") == "keum.composed-research-scope.v1" and
            manifest.get("published_sources") == snapshots.PINNED and
            manifest.get("selector_manifest_sha256") == SELECTOR_MANIFEST_SHA,
            "composition source identity changed")
    require(manifest.get("files_sha256") == current and
            manifest.get("source_digest_sha256") == digest(current), "current source inventory or bytes changed")
    require(manifest.get("original_inputs_sha256") == original,
            "composition input set changed")
    require(manifest.get("workflow_transformations") == list(workflows.CHANGED) and
            manifest.get("historical_only_test_modules") == HISTORICAL_ONLY_TESTS,
            "declared execution scopes changed")
    require(manifest.get("new_source_files") == sorted(set(current) - set(protected)),
            "new source additions are not explicitly declared")
    require(manifest.get("new_model_inference") is False and
            manifest.get("model_quality_status") == "not_evaluated" and
            manifest.get("independent_human_validation") is False and
            manifest.get("independent_holdout") is False,
            "source freeze must not assert model quality or independent review")
    combined = {**current, **original, EXTENSION.as_posix(): file_sha(root, EXTENSION.as_posix())}
    return manifest, combined


def freeze(root=ROOT):
    root = Path(root).resolve()
    require(not (root / EXTENSION).exists(), "never overwrite a published composition freeze")
    workflows.verify(root)
    protected = protected_source_files(root)
    current = source_files(root)
    require(all(current.get(name) == expected for name, expected in protected.items()),
            "proposed source changes exceed explicit composition")
    inputs = original_input_files(root)
    require(all(file_sha(root, name) == expected for name, expected in inputs.items()), "original input bytes changed")
    manifest = {"schema": "keum.composed-research-scope.v1",
        "prepared_at": datetime.now(timezone.utc).isoformat(), "published_sources": snapshots.PINNED,
        "selector_manifest": SELECTOR_MANIFEST.as_posix(), "selector_manifest_sha256": SELECTOR_MANIFEST_SHA,
        "files_sha256": current, "source_digest_sha256": digest(current), "original_inputs_sha256": inputs,
        "new_source_files": sorted(set(current) - set(protected)),
        "workflow_transformations": list(workflows.CHANGED),
        "historical_only_test_modules": HISTORICAL_ONLY_TESTS,
        "new_model_inference": False, "model_quality_status": "not_evaluated",
        "independent_human_validation": False, "independent_holdout": False,
        "scope": "Current v11.1 selector with published main atmosphere and bibliography; original checkpoints verified in separate exact source snapshots. New code additions are bound here; historical quality and reviews retain their original scope."}
    path = root / EXTENSION
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as handle:
        json.dump(manifest, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    verify_byte_scope(root)
    return {"status": "frozen", "manifest": EXTENSION.as_posix(), "sha256": file_sha(root, EXTENSION.as_posix()),
            "source_files": len(current), "new_source_files": len(manifest["new_source_files"])}


def historical_commands(source, tests="none"):
    require(source in snapshots.PINNED, "unknown historical checkpoint")
    if source == "main":
        # The original CLI also asks Git for HEAD, which a source-only snapshot
        # deliberately does not pretend to have. Execute the unmodified verifier
        # itself; its source identity is proven separately by the pinned tree.
        commands = [["-c", "import json; from bibliography_tools.ci_extension import verify; print(json.dumps(verify(), ensure_ascii=False))"]]
        if tests in {"integration", "regression"}:
            commands.append(["-m", "bibliography_tools.ci_extension", "--historical-tests", tests])
            commands.append(["-m", "unittest", "bibliography_tools.test_ci_extension", "-v"])
        elif tests == "bibliography":
            commands.append(["-m", "unittest", "bibliography_tools.test_ci_extension", "-v"])
        else:
            require(tests == "none", "unsupported main historical test scope")
    else:
        commands = [["-m", "validation.current_rag", "verify"]]
        if tests == "contracts":
            commands.append(["-m", "unittest", "validation.test_current_rag", "-v"])
        else:
            require(tests == "none", "unsupported selector historical test scope")
    return commands


def history(source, tests="none", root=ROOT, output=None):
    return snapshots.run_historical(source, historical_commands(source, tests), root, output)


def verify(root=ROOT):
    """Run both original verifiers and validate the actual composed scope."""
    root = Path(root).resolve()
    manifest, files = verify_byte_scope(root)
    historical = {source: history(source, root=root) for source in snapshots.PINNED}
    if not all(report["status"] == "passed" for report in historical.values()):
        raise HistoricalVerificationError(historical)
    # Detect accidental writes or mutation while reconstructing historical inputs.
    require(verify_byte_scope(root)[1] == files, "current workspace changed during historical verification")
    from validation import current_rag as frozen
    selector = selector_manifest(root)
    require(selector["runtime_identity"] == frozen.runtime_identity() and
            selector["policy_version"] == frozen.POLICY_VERSION and
            selector["context_version"] == frozen.CONTEXT_VERSION,
            "executed selector or runtime differs from its source checkpoint")
    contracts = {name: frozen.suite_contract(name, root) for name in frozen.SUITES}
    require(contracts == selector["suites"], "original benchmark or acceptance contracts changed")
    retained = {"status": "verified", "manifest": SELECTOR_MANIFEST.as_posix(),
                "manifest_sha256": SELECTOR_MANIFEST_SHA,
                "implementation_digest_sha256": selector["implementation_digest_sha256"],
                "evaluation_role": frozen.ROLE, "suites": contracts,
                "independent_holdout": False, "independent_human_validation": False}
    extension = {"status": "verified", "manifest": EXTENSION.as_posix(),
                 "manifest_sha256": file_sha(root, EXTENSION.as_posix()),
                 "current_workspace_digest_sha256": digest(files),
                 "current_workspace_files_sha256": files,
                 "historical_implementation_digest_sha256": selector["implementation_digest_sha256"],
                 "historical_sources": snapshots.PINNED,
                 "historical_verification": historical,
                 "new_model_inference": False, "model_quality_status": "not_evaluated"}
    return {"schema": "keum.composed-research-preflight.v1", "status": "passed",
            "frozen_research_contracts": retained, "ci_extension": extension,
            "scope": manifest["scope"], "new_model_inference": False, "model_quality_status": "not_evaluated",
            "independent_holdout": False, "independent_human_validation": False}


def bibliography_tests(root=ROOT):
    """Execute every module, stating which exact source its tests exercise."""
    root = Path(root).resolve()
    current = sorted("bibliography_tools." + p.stem for p in (root / "bibliography_tools").glob("test_*.py")
                     if "bibliography_tools." + p.stem not in HISTORICAL_ONLY_TESTS)
    require(current, "no current bibliography tests discovered")
    historical = history("main", "bibliography", root)
    env = dict(os.environ)
    env.pop("PYTHONPATH", None)
    process = subprocess.run([sys.executable, "-m", "unittest", *current, "-v"], cwd=root, env=env,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    print(process.stdout, end="", file=sys.stderr)
    return {"schema": "keum.scoped-test-execution.v1",
            "status": "passed" if historical["status"] == "passed" and process.returncode == 0 else "failed",
            "current_modules": current, "current_returncode": process.returncode, "current_log": process.stdout,
            "historical_modules": HISTORICAL_ONLY_TESTS, "historical_execution": historical,
            "skipped_test_modules": [], "independent_human_validation": False}


def write_report(path, report, root=ROOT):
    path, root = Path(path).resolve(), Path(root).resolve()
    require(path.is_relative_to(root / "build"), "write execution reports under build/")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as handle:
        json.dump(report, handle, ensure_ascii=False, indent=2)
        handle.write("\n")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("freeze", "verify", "history", "bibliography-tests"))
    parser.add_argument("--scope", choices=tuple(snapshots.PINNED))
    parser.add_argument("--tests", choices=("none", "integration", "regression", "contracts", "bibliography"), default="none")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.action == "freeze":
            result = freeze()
        elif args.action == "history":
            require(args.scope is not None, "history requires an explicit source scope")
            result = history(args.scope, args.tests)
        elif args.action == "bibliography-tests":
            result = bibliography_tests()
        else:
            result = verify()
            from validation.current_rag import checkout_sha
            result["checkout_sha"] = checkout_sha(ROOT)
            result["workflow_head_sha"] = os.environ.get("SOURCE_HEAD_SHA", result["checkout_sha"])
    except (OSError, ValueError, KeyError, TypeError) as error:
        result = {"schema": "keum.composed-verification-failure.v1", "status": "failed",
                  "error": type(error).__name__ + ": " + str(error),
                  "diagnostics": getattr(error, "diagnostics", {}),
                  "new_model_inference": False, "model_quality_status": "not_evaluated"}
    if args.output is not None:
        write_report(args.output, result)
    print(json.dumps({key: value for key, value in result.items()
                      if key not in {"ci_extension", "commands", "current_log", "historical_execution"}}, ensure_ascii=False))
    return int(result.get("status") == "failed")


if __name__ == "__main__":
    raise SystemExit(main())
