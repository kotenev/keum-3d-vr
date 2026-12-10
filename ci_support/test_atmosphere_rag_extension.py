"""Fail-closed regressions for the separately versioned atmospheric CI scope."""
import copy
import json
from pathlib import Path
import shutil
import tempfile
import unittest

from ci_support import atmosphere_rag_extension as module
from validation.test_current_rag import copy_inputs


class WorkflowExtensionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temporary.cleanup)
        cls.root = Path(cls.temporary.name)
        copy_inputs(cls.root)
        for name in (module.frozen.MANIFEST.as_posix(), module.EXTENSION.as_posix(),
                     module.PREVIOUS_EXTENSION.as_posix(), module.ORIGINAL_EXTENSION.as_posix(), *module.HELPERS):
            target = cls.root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(module.ROOT / name, target)

    def changed_file_rejected(self, name, content, match=None):
        path = self.root / name
        before = path.read_bytes() if path.exists() else None
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            path.write_bytes(content)
            with self.assertRaisesRegex(ValueError, match or "."):
                module.verify(self.root)
        finally:
            if before is None:
                path.unlink()
            else:
                path.write_bytes(before)

    def test_explicit_extension_verifies_without_relabelling_the_old_workspace(self):
        with self.assertRaisesRegex(ValueError, "differs from freeze"):
            module.frozen.verify(self.root)
        report = module.verify(self.root)
        self.assertEqual(report["status"], "passed")
        self.assertEqual(report["frozen_research_contracts"]["status"], "verified")
        self.assertEqual(report["ci_extension"]["workflow_additions"], [module.ATMOSPHERE])
        self.assertEqual(report["ci_extension"]["workflow_transformations"],
                         [module.INTEGRATION, module.REGRESSION])
        self.assertEqual(report["ci_extension"]["unchanged_frozen_file_count"], 154)
        self.assertNotEqual(report["ci_extension"]["historical_implementation_digest_sha256"],
                            report["ci_extension"]["current_workspace_digest_sha256"])
        self.assertFalse(report["new_model_inference"])
        self.assertEqual(report["model_quality_status"], "not_evaluated")
        self.assertEqual(report["schema"], "keum.rag-atmosphere-preflight.v3")
        self.assertEqual(report["ci_extension"]["previous_extension_manifest_sha256"],
                         module.PREVIOUS_EXTENSION_SHA256)
        self.assertEqual(report["ci_extension"]["original_extension_manifest_sha256"],
                         module.ORIGINAL_EXTENSION_SHA256)
        self.assertEqual(report["ci_extension"]["atmosphere_workflow_sha256"],
                         module.ATMOSPHERE_WORKFLOW_SHA256)

    def test_published_freeze_cannot_be_replaced_or_relabelled(self):
        value = module.frozen.read(self.root / module.frozen.MANIFEST)
        value["independent_holdout"] = True
        self.changed_file_rejected(module.frozen.MANIFEST, json.dumps(value).encode(), "Published selector-v10 freeze changed")

    def test_model_evaluator_acceptance_guards_and_frozen_verifier_cannot_change(self):
        for name in ("concept_engine/selection_policy.py", "concept_engine/evaluate_selection.py",
                     "knowledge_service/evaluation_acceptance.py", "validation/current_rag.py"):
            with self.subTest(path=name):
                self.changed_file_rejected(name, (self.root / name).read_bytes() + b"\n# changed\n", "frozen selector")

    def test_new_workflow_or_python_helper_cannot_escape_inventory(self):
        for name in (".github/workflows/unbound.yml", "knowledge_service/unbound.py",
                     "ci_support/unbound.py"):
            with self.subTest(path=name):
                self.changed_file_rejected(name, b"unbound = True\n")

    def test_new_atmospheric_workflow_is_independently_byte_bound(self):
        self.changed_file_rejected(module.ATMOSPHERE, (self.root / module.ATMOSPHERE).read_bytes() + b"\n",
                                   "Atmosphere workflow differs")

    def test_atmospheric_gates_cannot_change_even_with_rebound_extension(self):
        path, manifest_path = self.root / module.ATMOSPHERE, self.root / module.EXTENSION
        original, original_manifest = path.read_bytes(), manifest_path.read_bytes()
        changes = (
            (b"python -m unittest discover -s labs/concave/advanced", b"true # removed numerical tests"),
            (b"python -m research_tools.independent_time_height_audit", b"true # removed independent audit"),
            (b"      - name: Build and verify the complete standalone study package\n",
             b"      - name: Build and verify the complete standalone study package\n        continue-on-error: true\n"),
        )
        try:
            for before, after in changes:
                changed = original.replace(before, after)
                self.assertNotEqual(changed, original)
                path.write_bytes(changed)
                extension = json.loads(original_manifest)
                extension["extension_files_sha256"][module.ATMOSPHERE] = module.frozen.sha(path)
                manifest_path.write_text(json.dumps(extension))
                with self.subTest(change=before), self.assertRaisesRegex(ValueError, "Atmosphere workflow differs"):
                    module.verify(self.root)
        finally:
            path.write_bytes(original)
            manifest_path.write_bytes(original_manifest)

    def test_reviewed_atmosphere_workflow_identity_cannot_be_relabelled(self):
        for field, value in (("atmosphere_workflow_sha256", "0" * 64),
                             ("atmosphere_workflow_source_commit", "0" * 40)):
            extension = module.frozen.read(self.root / module.EXTENSION)
            extension[field] = value
            with self.subTest(field=field):
                self.changed_file_rejected(module.EXTENSION, json.dumps(extension).encode(),
                                           "Atmosphere workflow review identity changed")

    def test_missing_bound_source_cannot_pass(self):
        path = self.root / "concept_engine/selection_policy.py"
        original = path.read_bytes()
        try:
            path.unlink()
            with self.assertRaises((ValueError, FileNotFoundError)):
                module.verify(self.root)
        finally:
            path.write_bytes(original)

    def test_integration_threshold_change_is_rejected_even_with_rebound_extension(self):
        path, manifest_path = self.root / module.INTEGRATION, self.root / module.EXTENSION
        original, original_manifest = path.read_bytes(), manifest_path.read_bytes()
        try:
            text = original.decode().replace("--timeout 720", "--timeout 900")
            self.assertNotEqual(text.encode(), original)
            path.write_text(text)
            extension = module.frozen.read(manifest_path)
            extension["extension_files_sha256"][module.INTEGRATION] = module.frozen.sha(path)
            manifest_path.write_text(json.dumps(extension))
            with self.assertRaisesRegex(ValueError, "exceed the explicit"):
                module.verify(self.root)
        finally:
            path.write_bytes(original)
            manifest_path.write_bytes(original_manifest)

    def test_original_workflow_snapshot_must_match_historical_hash(self):
        value = module.frozen.read(self.root / module.EXTENSION)
        value["original_regression_workflow_utf8"] += "\n"
        self.changed_file_rejected(module.EXTENSION, json.dumps(value).encode(), "Archived regression workflow")

    def test_previous_extension_manifest_and_commit_are_not_relabelled(self):
        self.changed_file_rejected(module.PREVIOUS_EXTENSION,
                                   (self.root / module.PREVIOUS_EXTENSION).read_bytes() + b"\n",
                                   "Published atmospheric extension v2")
        value = module.frozen.read(self.root / module.EXTENSION)
        value["previous_extension_commit"] = "0" * 40
        self.changed_file_rejected(module.EXTENSION, json.dumps(value).encode(), "Published atmospheric extension v2")

    def test_original_extension_v1_manifest_and_commit_are_not_relabelled(self):
        self.changed_file_rejected(module.ORIGINAL_EXTENSION,
                                   (self.root / module.ORIGINAL_EXTENSION).read_bytes() + b"\n",
                                   "Published atmospheric extension v1")
        value = module.frozen.read(self.root / module.EXTENSION)
        value["original_extension_commit"] = "0" * 40
        self.changed_file_rejected(module.EXTENSION, json.dumps(value).encode(), "Published atmospheric extension v1")

    def test_regression_runtime_budget_options_and_failure_handling_cannot_change(self):
        path, manifest_path = self.root / module.REGRESSION, self.root / module.EXTENSION
        original, original_manifest = path.read_bytes(), manifest_path.read_bytes()
        changes = (
            ("timeout-minutes: 50", "timeout-minutes: 60"),
            ("KEUM_LLM_RETRIES: '0'", "KEUM_LLM_RETRIES: '1'"),
            ("qwen2.5:3b", "substitute-model"),
            ("        run: >-", "        continue-on-error: true\n        run: >-"),
        )
        try:
            for before, after in changes:
                path.write_bytes(original.replace(before.encode(), after.encode()))
                extension = json.loads(original_manifest)
                extension["extension_files_sha256"][module.REGRESSION] = module.frozen.sha(path)
                manifest_path.write_text(json.dumps(extension))
                with self.subTest(change=before), self.assertRaisesRegex(ValueError, "Regression changes exceed"):
                    module.verify(self.root)
        finally:
            path.write_bytes(original)
            manifest_path.write_bytes(original_manifest)

    def test_suite_gates_gold_and_original_failure_archive_are_immutable(self):
        for name in ("data/isolated_rag_2026-12-04/protocol.json", "data/isolated_rag_2026-12-04/benchmark.json",
                     "data/rag_evaluation_runs/2026-12-04-isolated-original/artifact.zip"):
            with self.subTest(path=name):
                self.changed_file_rejected(name, (self.root / name).read_bytes() + b" ")

    def test_extension_cannot_claim_new_model_inference(self):
        value = module.frozen.read(self.root / module.EXTENSION)
        value["new_model_inference"] = True
        self.changed_file_rejected(module.EXTENSION, json.dumps(value).encode(), "Invalid extension scope")


if __name__ == "__main__":
    unittest.main()
