"""Bind bibliography work separately from the unchanged selector-v10 experiment.

Current files are checked against exact, reviewable transformations. The v3
research verifier and its tests execute on an explicitly reconstructed research
scope; that result is labelled historical, never a current-workspace identity.
No live workspace file is hidden, removed, monkeypatched, or relabelled.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from ci_support import atmosphere_rag_extension as predecessor
from validation import current_rag as frozen

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = Path("data/bibliography_remediation_2026-12-10")
EXTENSION = PACKAGE / "ci-extension.json"
BASE = PACKAGE / "baseline/predecessor"
BASE_COMMIT = "521876f6352503f22e0068b35a3ea98ee92d4189"
PREDECESSOR_MANIFEST_SHA = "67f9c835d7f061e405f2ca72ec079701d9f42f814f25e48f156459008e018b74"
NEW_WORKFLOW = ".github/workflows/bibliography-remediation.yml"
CHANGED_WORKFLOWS = (
    ".github/workflows/knowledge-integration.yml",
    ".github/workflows/rag-regression.yml",
    ".github/workflows/bibliography-online.yml",
    ".github/workflows/concepts.yml",
    ".github/workflows/offline-atlas.yml",
)
HISTORICAL_TEST = "concept_engine/test_replay_source_review.py"
TRANSFORMED = (*CHANGED_WORKFLOWS, HISTORICAL_TEST)
BASE_HASHES = {
    ".github/workflows/knowledge-integration.yml": "7362f70fb50330c19310794b779c6a1efbe59559750b6b6e02bf94341d85e9ba",
    ".github/workflows/rag-regression.yml": "d7b535c37ee2f839442744a79882e2d293d2b0d480e1837e4f080e93220ed6e4",
    ".github/workflows/bibliography-online.yml": "5e73f4bbcebfc535592698e3c3731f059855dbc40dbe4e9269ae144a6e3b34a2",
    # The remaining hashes are checked against the immutable v10 manifest.
}
BASE_PASSAGES_SHA = "421cdc4f081ab7e3c1bb0d5e13a8c6c9065e1c789528c01032a0c0ea68f3ca1b"


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError("Bibliography CI: " + message)


def replace_once(text, old, new):
    require(text.count(old) == 1, "unexpected predecessor transformation boundary")
    return text.replace(old, new, 1)


def transform(name, text):
    """Only declared plumbing changes; all model commands and thresholds persist."""
    if name.endswith("knowledge-integration.yml"):
        text = replace_once(text, "Verify immutable selector v10 and explicit atmospheric CI extension",
                            "Verify immutable selector v10 and explicit bibliography CI extension")
        text = replace_once(text,
            "          python -m unittest ci_support.test_atmosphere_rag_extension -v\n"
            "          python -m ci_support.atmosphere_rag_extension --output build/rag-evaluation/challenge-preflight.json\n",
            "          python -m bibliography_tools.ci_extension --historical-tests integration\n"
            "          python -m unittest bibliography_tools.test_ci_extension -v\n"
            "          python -m bibliography_tools.ci_extension --output build/rag-evaluation/challenge-preflight.json\n")
        text = replace_once(text, "python -m concept_engine.replay_source_review > build/research/source-review-replay.json",
                            "python -m bibliography_tools.replay > build/research/source-review-replay.json")
    elif name.endswith("rag-regression.yml"):
        text = replace_once(text, "      - 'ci_support/**'\n",
                            "      - 'ci_support/**'\n      - 'bibliography_tools/**'\n"
                            "      - 'data/bibliography_remediation_2026-12-10/**'\n")
        text = replace_once(text, "Verify frozen selector v10 with explicit atmospheric CI extension",
                            "Verify frozen selector v10 with explicit bibliography CI extension")
        text = replace_once(text,
            "          python -m unittest validation.test_current_rag ci_support.test_atmosphere_rag_extension ci_support.test_atmosphere_rag_runner -v\n",
            "          python -m bibliography_tools.ci_extension --historical-tests regression\n"
            "          python -m unittest bibliography_tools.test_ci_extension -v\n")
        text = replace_once(text, "python -m ci_support.atmosphere_rag_extension --output build/current-rag/preflight.json",
                            "python -m bibliography_tools.ci_extension --output build/current-rag/preflight.json")
        for action in ("offline", "run"):
            text = replace_once(text, "python -m ci_support.atmosphere_rag_runner " + action,
                                "python -m bibliography_tools.rag_runner " + action)
        text = replace_once(text, "            ci_support/\n",
                            "            ci_support/\n            bibliography_tools/\n"
                            "            data/bibliography_remediation_2026-12-10/ci-extension.json\n")
    elif name.endswith("bibliography-online.yml"):
        text = replace_once(text,
            "      - name: Upload editorial candidate queue\n",
            "      - name: Apply reviewed bibliography decisions and report exact current scope\n"
            "        run: >-\n"
            "          python3 -m bibliography_tools.pipeline online\n"
            "          --metadata-report build/bibliography/metadata-conflicts.json\n"
            "          --discovery build/bibliography/discovery.json\n"
            "          --output-dir build/bibliography/remediation\n"
            "      - name: Upload editorial candidate queue\n")
    elif name.endswith("concepts.yml"):
        text = replace_once(text, "python3 -m concept_engine.replay_source_review > build/bibliography/source-review-replay.json",
                            "python3 -m bibliography_tools.replay > build/bibliography/source-review-replay.json")
        text = replace_once(text,
            "          python3 -m concept_engine.review_backlog docs --output mkdocs/current-status.md --check\n",
            "          python3 -m bibliography_tools.pipeline docs --check\n")
    elif name.endswith("offline-atlas.yml"):
        text = replace_once(text, "        run: python -m concept_engine.replay_source_review\n",
                            "        run: python -m bibliography_tools.replay\n")
    elif name == HISTORICAL_TEST:
        text = replace_once(text,
            '        shutil.copytree(module.ROOT / "data", self.root / "data")\n',
            '        shutil.copytree(module.ROOT / "data", self.root / "data")\n'
            '        # This suite exercises the published 93-row checkpoint; the current\n'
            '        # append-only extension is tested by bibliography_tools.test_replay.\n'
            '        historical = module.ROOT / "data/bibliography_remediation_2026-12-10/baseline/predecessor/data/page_attributions.json"\n'
            '        (self.root / "data/page_attributions.json").write_bytes(historical.read_bytes())\n')
    else:
        raise ValueError("Unknown transformation: " + name)
    return text


def workflow_text():
    return """name: KEUM bibliography remediation and independent review packets
on:
  pull_request:
    paths:
      - 'bibliography_tools/**'
      - 'data/bibliography_remediation_2026-12-10/**'
      - 'data/page_attributions.json'
      - 'mkdocs/current-status.md'
      - 'mkdocs/page-attribution.md'
      - 'mkdocs/bibliography-remediation-2026-12-10.md'
      - '.github/workflows/bibliography-remediation.yml'
  push:
    branches: [main, 'feat/bibliography-remediation-*']
    paths:
      - 'bibliography_tools/**'
      - 'data/bibliography_remediation_2026-12-10/**'
      - 'data/page_attributions.json'
      - 'mkdocs/current-status.md'
      - 'mkdocs/page-attribution.md'
      - 'mkdocs/bibliography-remediation-2026-12-10.md'
      - '.github/workflows/bibliography-remediation.yml'
  workflow_dispatch:
permissions:
  contents: read
jobs:
  review-evidence:
    runs-on: ubuntu-latest
    timeout-minutes: 30
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1
      - uses: actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0
        with:
          python-version: '3.12'
      - name: Install source location tools
        run: sudo apt-get update && sudo apt-get install -y poppler-utils
      - name: Install the declared browser test runtime
        run: |
          python -m pip install playwright==1.62.0
          python -m playwright install --with-deps chromium
      - name: Verify the current scope and preserved research contracts
        env:
          SOURCE_HEAD_SHA: ${{ github.event.pull_request.head.sha || github.sha }}
        run: python -m bibliography_tools.ci_extension --output build/bibliography-remediation/preflight.json
      - name: Test provenance, supersession, identity and human review boundaries
        run: python -m unittest discover -s bibliography_tools -t . -v
      - name: Replay every new decision and source attribution
        run: python -m bibliography_tools.pipeline verify --output build/bibliography-remediation/verification.json
      - name: Reject stale published status
        run: python -m bibliography_tools.pipeline docs --check
      - name: Check desktop and mobile human review flows
        run: >-
          python -m bibliography_tools.smoke_human_review_packets
          --packet-dir data/bibliography_remediation_2026-12-10/review_packets/current
          --output build/bibliography-remediation/human-review-ui-smoke.json
      - name: Recheck all located passages without scientific promotion
        run: >-
          python concept_engine/check_page_sources.py --online --fail-on-error --timeout 60
          --output build/bibliography-remediation/page-source-checks.json
      - name: Preserve complete diagnostics including failures
        if: always()
        uses: actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9
        with:
          name: keum-bibliography-remediation
          path: |
            build/bibliography-remediation/
            data/bibliography_remediation_2026-12-10/
          retention-days: 90
"""


def predecessor_bytes(root, name, frozen_manifest):
    path = root / BASE / name
    raw = path.read_bytes()
    expected = BASE_HASHES.get(name) or frozen_manifest["implementation_files_sha256"][name]
    require(sha(raw) == expected, "published predecessor bytes changed: " + name)
    return raw


def verify_transformations(root=ROOT):
    root = Path(root).resolve()
    require(frozen.sha(root / frozen.MANIFEST) == predecessor.FROZEN_MANIFEST_SHA256,
            "published selector-v10 manifest changed")
    require(frozen.sha(root / predecessor.EXTENSION) == PREDECESSOR_MANIFEST_SHA,
            "published atmospheric predecessor manifest changed")
    manifest = frozen.read(root / frozen.MANIFEST)
    for name in TRANSFORMED:
        raw = predecessor_bytes(root, name, manifest)
        require((root / name).read_bytes() == transform(name, raw.decode()).encode(),
                "changes exceed declared transformation: " + name)
    require((root / NEW_WORKFLOW).read_text() == workflow_text(),
            "bibliography workflow differs from its required gates")
    actual = frozen.implementation_files(root, frozen.previous_manifest(root))
    expected = manifest["implementation_files_sha256"]
    require(set(actual) == set(expected) | {predecessor.ATMOSPHERE, NEW_WORKFLOW},
            "unexpected implementation or workflow inventory")
    require(all(actual[name] == value for name, value in expected.items() if name not in TRANSFORMED),
            "unrelated frozen selector, evaluator or quality gate changed")
    require(sha((root / BASE / "data/page_attributions.json").read_bytes()) == BASE_PASSAGES_SHA,
            "historical source attribution checkpoint changed")
    helpers = {p.relative_to(root).as_posix() for p in (root / "ci_support").rglob("*")
               if p.is_file() and "__pycache__" not in p.parts and p.suffix not in {".pyc", ".pyo"}}
    require(helpers == set(predecessor.HELPERS), "unexpected current CI support helper inventory")
    v3 = frozen.read(root / predecessor.EXTENSION)
    require(all(frozen.sha(root / name) == v3["extension_files_sha256"][name] for name in predecessor.HELPERS),
            "published atmospheric CI helper bytes changed")
    return actual


def copy_input(source, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    # Independent inodes ensure even an accidental write in a historical test
    # cannot alter the live checkout or the retained evidence.
    shutil.copyfile(source, target)


@contextmanager
def historical_scope(root=ROOT):
    """Reconstruct only the published v3 research inputs in a fresh directory."""
    root = Path(root).resolve()
    require(frozen.sha(root / frozen.MANIFEST) == predecessor.FROZEN_MANIFEST_SHA256,
            "published selector-v10 manifest changed before reconstructing scope")
    manifest = frozen.read(root / frozen.MANIFEST)
    names = {frozen.MANIFEST.as_posix(), predecessor.EXTENSION.as_posix(),
             predecessor.PREVIOUS_EXTENSION.as_posix(), predecessor.ORIGINAL_EXTENSION.as_posix(),
             *predecessor.HELPERS, predecessor.ATMOSPHERE, "data/page_attributions.json",
             manifest["challenge_path"]}
    for key in ("implementation_files_sha256", "historical_failure_files_sha256",
                "historical_evaluation_files_sha256", "historical_manifest_files_sha256",
                "isolated_suite_files_sha256", "canonical_inputs_sha256_at_freeze"):
        names.update(manifest[key])
    for path in (root / "data").glob("rag_selection_policy_freeze_*.json"):
        names.add(path.relative_to(root).as_posix())
    with tempfile.TemporaryDirectory(prefix="keum-historical-v3-") as temporary:
        target = Path(temporary)
        for name in sorted(names):
            require(isinstance(name, str) and not Path(name).is_absolute() and
                    ".." not in Path(name).parts and "\\" not in name, "invalid historical input path")
            source = (root / BASE / name if name in TRANSFORMED or name == "data/page_attributions.json" else root / name).resolve()
            require(source.is_relative_to(root) and (target / name).resolve().is_relative_to(target),
                    "historical input escapes declared roots")
            require(source.is_file() and not source.is_symlink(), "missing historical scope input: " + name)
            # Test fixtures are allowed to write their own copies, never these sources.
            copy_input(source, target / name)
        yield target


def scoped_files(root):
    names = {p.relative_to(root).as_posix() for p in (root / "bibliography_tools").rglob("*")
             if p.is_file() and "__pycache__" not in p.parts and p.suffix not in {".pyc", ".pyo"}}
    names.update(p.relative_to(root).as_posix() for p in (root / PACKAGE).rglob("*")
                 if p.is_file() and p != root / EXTENSION and "__pycache__" not in p.parts)
    names.update(TRANSFORMED)
    names.update({NEW_WORKFLOW, "data/page_attributions.json", "mkdocs/current-status.md",
                  "mkdocs/labs/bibliography-review.html", "mkdocs/bibliography-remediation-2026-12-10.md",
                  "mkdocs/bibliography-expanded.md", "mkdocs/bibliography-coverage-audit.md",
                  "mkdocs/references-by-concept.md", "mkdocs/page-attribution.md", "mkdocs.yml", "README.md"})
    return {name: frozen.sha(root / name) for name in sorted(names)}


def freeze(root=ROOT):
    """Create the explicit feature binding after validation; no quality claim."""
    root = Path(root).resolve()
    verify_transformations(root)
    result = {"schema": "keum.bibliography-ci-extension.v1", "predecessor_commit": BASE_COMMIT,
              "predecessor_manifest": predecessor.EXTENSION.as_posix(),
              "predecessor_manifest_sha256": frozen.sha(root / predecessor.EXTENSION),
              "frozen_manifest": frozen.MANIFEST.as_posix(),
              "frozen_manifest_sha256": predecessor.FROZEN_MANIFEST_SHA256,
              "files_sha256": scoped_files(root), "workflow_additions": [NEW_WORKFLOW],
              "workflow_transformations": list(CHANGED_WORKFLOWS),
              "test_fixture_transformations": [HISTORICAL_TEST],
              "new_model_inference": False, "model_quality_status": "not_evaluated",
              "independent_human_validation": False,
              "scope": "Explicit bibliography implementation and data extension; original selector, benchmark and thresholds unchanged"}
    path = root / EXTENSION
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    return {"status": "bound", "path": EXTENSION.as_posix(), "files": len(result["files_sha256"]),
            "sha256": frozen.sha(path), "model_quality_status": "not_evaluated"}


def verify(root=ROOT):
    root = Path(root).resolve()
    current = verify_transformations(root)
    extension = frozen.read(root / EXTENSION)
    require(extension.get("schema") == "keum.bibliography-ci-extension.v1" and
            extension.get("predecessor_commit") == BASE_COMMIT and
            extension.get("predecessor_manifest") == predecessor.EXTENSION.as_posix() and
            extension.get("predecessor_manifest_sha256") == frozen.sha(root / predecessor.EXTENSION) and
            extension.get("frozen_manifest_sha256") == predecessor.FROZEN_MANIFEST_SHA256,
            "predecessor identity differs")
    require(extension.get("new_model_inference") is False and
            extension.get("model_quality_status") == "not_evaluated" and
            extension.get("independent_human_validation") is False, "invalid quality or human-review claim")
    require(extension.get("files_sha256") == scoped_files(root), "feature inventory or bytes changed")
    require(extension.get("workflow_additions") == [NEW_WORKFLOW] and
            extension.get("workflow_transformations") == list(CHANGED_WORKFLOWS) and
            extension.get("test_fixture_transformations") == [HISTORICAL_TEST], "declared scope differs")
    with historical_scope(root) as snapshot:
        retained = predecessor.verify(snapshot)
    workspace_files = dict(current)
    workspace_files.update(extension["files_sha256"])
    workspace_files.update({name: frozen.sha(root / name) for name in predecessor.HELPERS})
    for name in (EXTENSION, predecessor.EXTENSION, predecessor.PREVIOUS_EXTENSION,
                 predecessor.ORIGINAL_EXTENSION, frozen.MANIFEST):
        workspace_files[name.as_posix()] = frozen.sha(root / name)
    scope = {"status": "verified", "manifest": EXTENSION.as_posix(),
        "manifest_sha256": frozen.sha(root / EXTENSION),
        "extension_digest_sha256": frozen.digest(extension["files_sha256"]),
        "historical_implementation_digest_sha256": retained["frozen_research_contracts"]["implementation_digest_sha256"],
        "current_workspace_files_sha256": workspace_files,
        "current_workspace_digest_sha256": frozen.digest(workspace_files),
        "workspace_digest_scope": "Declared current bibliography extension plus unchanged historical research inputs; no full-tree identity claim",
        "predecessor_manifest_sha256": extension["predecessor_manifest_sha256"],
        "workflow_additions": [predecessor.ATMOSPHERE, NEW_WORKFLOW],
        "workflow_transformations": list(CHANGED_WORKFLOWS),
        "test_fixture_transformations": [HISTORICAL_TEST],
        "historical_scope_verification": {"status": retained["status"], "schema": retained["schema"],
            "scope": "Reconstructed declared v3 research inputs, not the current workspace"},
        "new_model_inference": False, "model_quality_status": "not_evaluated"}
    return {"schema": "keum.bibliography-rag-preflight.v1", "status": "passed",
        "verified_at": datetime.now(timezone.utc).isoformat(),
        "frozen_research_contracts": retained["frozen_research_contracts"], "ci_extension": scope,
        "new_model_inference": False, "model_quality_status": "not_evaluated",
        "independent_holdout": False, "independent_human_validation": False,
        "scope": extension["scope"]}


def historical_tests(which, root=ROOT):
    require(which in {"integration", "regression"}, "unknown historical test suite")
    suites = ["ci_support.test_atmosphere_rag_extension"]
    if which == "regression":
        suites = ["validation.test_current_rag", *suites, "ci_support.test_atmosphere_rag_runner"]
    with historical_scope(root) as snapshot:
        process = subprocess.run([sys.executable, "-m", "unittest", *suites, "-v"], cwd=snapshot)
    require(process.returncode == 0, "published v3 compatibility tests failed")
    return {"status": "passed", "scope": "published_v3_research_scope", "tests": suites,
            "current_workspace_test_claim": False, "new_model_inference": False}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--freeze", action="store_true")
    parser.add_argument("--historical-tests", choices=("integration", "regression"))
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    require(sum((args.freeze, bool(args.historical_tests), bool(args.output))) == 1,
            "choose exactly one freeze, historical test or current verification action")
    if args.freeze:
        report = freeze()
    elif args.historical_tests:
        report = historical_tests(args.historical_tests)
    else:
        output = args.output.resolve()
        require(output.is_relative_to(ROOT / "build"), "write verification outputs under build/")
        report = verify()
        report["checkout_sha"] = frozen.checkout_sha(ROOT)
        report["workflow_head_sha"] = os.environ.get("SOURCE_HEAD_SHA", report["checkout_sha"])
        output.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / EXTENSION, output.parent / EXTENSION.name)
        output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({k: v for k, v in report.items() if k != "ci_extension"}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
