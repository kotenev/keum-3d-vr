"""Reject scope changes even when someone recalculates a manifest hash."""
import ast
import json
from pathlib import Path
import shutil
import tempfile
import unittest

from bibliography_tools import ci_extension as module


class CurrentScopeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temporary.cleanup)
        cls.root = Path(cls.temporary.name)
        manifest = module.frozen.read(module.ROOT / module.frozen.MANIFEST)
        previous = module.frozen.read(module.ROOT / module.frozen.PREVIOUS)
        names = {module.frozen.MANIFEST.as_posix(), module.frozen.PREVIOUS.as_posix(),
                 module.frozen.V8_MANIFEST.as_posix(), module.predecessor.ATMOSPHERE,
                 module.NEW_WORKFLOW, previous["challenge_path"]}
        names.update(manifest["implementation_files_sha256"])
        names.update(module.predecessor.HELPERS)
        names.add(module.predecessor.EXTENSION.as_posix())
        for field in ("historical_manifest_files_sha256", "canonical_inputs_sha256_at_freeze"):
            names.update(previous[field])
        names.update(p.relative_to(module.ROOT).as_posix() for p in (module.ROOT / module.BASE).rglob("*") if p.is_file())
        for name in names:
            target = cls.root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(module.ROOT / name, target)

    def reject_mutation(self, name, mutate, message):
        path = self.root / name
        before = path.read_bytes() if path.exists() else None
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            path.write_bytes(mutate(before or b""))
            with self.assertRaisesRegex(ValueError, message):
                module.verify_transformations(self.root)
        finally:
            if before is None:
                path.unlink()
            else:
                path.write_bytes(before)

    def test_exact_transforms_preserve_research_inventory(self):
        checked = module.verify_transformations(self.root)
        self.assertIn(module.NEW_WORKFLOW, checked)
        self.assertIn("concept_engine/selection_policy.py", checked)

    def test_new_workflow_cannot_remove_strict_source_check(self):
        self.reject_mutation(module.NEW_WORKFLOW,
            lambda b: b.replace(b"--online --fail-on-error", b"--online"), "required gates")

    def test_new_workflow_cannot_ignore_failures(self):
        self.reject_mutation(module.NEW_WORKFLOW,
            lambda b: b.replace(b"      - name: Replay every new decision", b"      - continue-on-error: true\n        name: Replay every new decision"),
            "required gates")

    def test_model_and_threshold_changes_are_outside_bibliography_scope(self):
        self.reject_mutation(".github/workflows/knowledge-integration.yml",
            lambda b: b + b"\n# undeclared relaxation\n", "declared transformation")
        self.reject_mutation("concept_engine/selection_policy.py",
            lambda b: b + b"\n# undeclared selector change\n", "unrelated frozen")

    def test_windows_replay_cannot_revert_to_the_historical_only_canonical_check(self):
        self.reject_mutation(".github/workflows/offline-atlas.yml",
            lambda b: b.replace(b"python -m bibliography_tools.replay", b"python -m concept_engine.replay_source_review"),
            "declared transformation")

    def test_unbound_workflow_cannot_escape_inventory(self):
        self.reject_mutation(".github/workflows/unbound.yml", lambda _: b"name: hidden\n", "inventory")

    def test_unbound_ci_helper_cannot_be_hidden_by_historical_reconstruction(self):
        self.reject_mutation("ci_support/unbound.py", lambda _: b"unbound = True\n", "helper inventory")

    def test_rebound_manifest_cannot_inject_an_outside_historical_path(self):
        self.reject_mutation(module.frozen.MANIFEST.as_posix(),
            lambda b: json.dumps({**json.loads(b), "challenge_path": "../outside"}).encode(), "manifest changed")

    def test_historical_replay_cannot_silently_drop_old_rows(self):
        self.reject_mutation(str(module.BASE / "data/page_attributions.json"),
            lambda b: b.replace(b'"reviews": [', b'"reviews_changed": [', 1), "checkpoint changed")

    def test_historical_test_fixture_change_is_exactly_limited(self):
        self.reject_mutation(module.HISTORICAL_TEST,
            lambda b: b.replace(b"self.assertEqual(report", b"self.assertNotEqual(report", 1), "declared transformation")

    def test_predecessor_bytes_cannot_be_relabelled(self):
        self.reject_mutation(str(module.BASE / module.CHANGED_WORKFLOWS[0]), lambda b: b + b"\n", "predecessor bytes")


class RunnerCompatibilityTests(unittest.TestCase):
    def test_historical_copy_is_write_isolated_from_live_source(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            source = directory / "source"
            target = directory / "target"
            source.write_bytes(b"original")
            module.copy_input(source, target)
            target.write_bytes(b"changed")
            self.assertEqual(source.read_bytes(), b"original")

    def test_model_execution_is_the_predecessor_runner_with_only_scope_and_output_guard_changes(self):
        original = (module.ROOT / "ci_support/atmosphere_rag_runner.py").read_text()
        current = (module.ROOT / "bibliography_tools/rag_runner.py").read_text()
        restored = current.replace("from bibliography_tools import ci_extension as scope",
                                   "from ci_support import atmosphere_rag_extension as scope")
        restored = restored.replace(
            'require(not any(output.is_relative_to(Path(root).resolve() / folder) for folder in ("ci_support", "bibliography_tools")),',
            'require(not output.is_relative_to(Path(root).resolve() / "ci_support"),')
        self.assertEqual(ast.dump(ast.parse(restored)), ast.dump(ast.parse(original)))

    def test_same_evaluator_and_model_identity_functions_are_used(self):
        from bibliography_tools import rag_runner
        from ci_support import atmosphere_rag_runner
        for name in ("evaluate", "model_identity", "audit_report", "audit_ollama_runtime_evidence"):
            self.assertIs(getattr(rag_runner, name), getattr(atmosphere_rag_runner, name))


if __name__ == "__main__":
    unittest.main()
