"""Preserve inference semantics, failure gates and explicitly scoped execution."""
import ast
import copy
import io
import json
from contextlib import redirect_stdout
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from completion_tools import policy_replay, rag_runner, scope


class ComposedRunnerTests(unittest.TestCase):
    def test_live_runner_preserves_the_original_control_flow(self):
        original = (scope.ROOT / "bibliography_tools/rag_runner.py").read_text()
        current = (scope.ROOT / "completion_tools/rag_runner.py").read_text()
        current = current.replace("from completion_tools import scope", "from bibliography_tools import ci_extension as scope")
        current = current.replace("for folder in scope.SOURCE_ROOTS", 'for folder in ("ci_support", "bibliography_tools")')
        def body(text):
            tree = ast.parse(text)
            tree.body = tree.body[1:]  # Descriptive module docstring only.
            return ast.dump(tree)
        self.assertEqual(body(current), body(original))

    def test_original_evaluator_and_runtime_auditors_are_executed(self):
        from validation import current_rag
        for name in ("audit_report", "audit_ollama_runtime_evidence", "evaluate", "model_identity"):
            self.assertIs(getattr(rag_runner, name), getattr(current_rag, name))

    def test_output_cannot_overwrite_any_declared_source_root(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for name in scope.SOURCE_ROOTS:
                with self.subTest(name=name), self.assertRaises(ValueError):
                    rag_runner.output_location(root / name / "new-output.json", root)
            self.assertEqual(rag_runner.output_location(root / "build/new.json", root), root / "build/new.json")

    def test_verification_identity_detects_changed_current_source(self):
        before = {"manifest_sha256": "v11", "ci_extension": {"manifest_sha256": "composed",
                  "current_workspace_digest_sha256": "before"}}
        after = copy.deepcopy(before)
        after["ci_extension"]["current_workspace_digest_sha256"] = "after"
        self.assertNotEqual(rag_runner.verification_identity(before), rag_runner.verification_identity(after))

    def test_failed_current_verification_prevents_replay(self):
        with mock.patch.object(scope, "verify", side_effect=ValueError("mutated source")), \
                mock.patch.object(policy_replay, "replay") as execute:
            with self.assertRaisesRegex(ValueError, "mutated source"):
                policy_replay.run()
            execute.assert_not_called()

    def test_replay_rejects_source_changes_during_execution(self):
        def verified(identity):
            return {"ci_extension": {"manifest_sha256": "composed", "current_workspace_digest_sha256": identity}}
        with mock.patch.object(scope, "verify", side_effect=[verified("a"), verified("b")]), \
                mock.patch.object(policy_replay, "replay", return_value={}):
            with self.assertRaisesRegex(ValueError, "changed during"):
                policy_replay.run()

    def test_replay_keeps_both_original_failure_gates_and_preserves_output(self):
        baseline = {"status": "reproduced", "counts": {}, "residual_fixed_count": 7,
                    "original_residual_count": 7, "new_pipeline_regressions": 0,
                    "all_original_gates_passed": True, "new_model_inference": False}
        for change, expected in (({}, 0), ({"residual_fixed_count": 6}, 1),
                                 ({"new_pipeline_regressions": 1}, 1), ({"all_original_gates_passed": False}, 1)):
            for flag in ("--require-seven-fixes", "--require-all-source-errors-fixed"):
                with self.subTest(change=change, flag=flag), tempfile.TemporaryDirectory() as temporary:
                    output = Path(temporary) / "result.json"
                    result = {**baseline, **change}
                    with mock.patch.object(policy_replay, "run", return_value=result), redirect_stdout(io.StringIO()):
                        code = policy_replay.main(["--out", str(output), "--require-composed", flag])
                    self.assertEqual(code, expected)
                    self.assertEqual(json.loads(output.read_text()), result)

    def test_every_bibliography_module_has_an_explicit_execution_scope(self):
        modules = {"bibliography_tools." + p.stem for p in (scope.ROOT / "bibliography_tools").glob("test_*.py")}
        with mock.patch.object(scope, "history", return_value={"status": "passed"}), \
                mock.patch.object(scope.subprocess, "run", return_value=mock.Mock(returncode=0, stdout="synthetic test log")):
            report = scope.bibliography_tests()
        self.assertEqual(set(report["current_modules"]) | set(report["historical_modules"]), modules)
        self.assertFalse(set(report["current_modules"]) & set(report["historical_modules"]))
        self.assertEqual(report["skipped_test_modules"], [])
        self.assertEqual(report["historical_modules"], {"bibliography_tools.test_ci_extension": "main"})

    def test_failed_original_verifier_is_saved_before_nonzero_exit(self):
        reports = {"main": {"status": "failed", "commands": [{"returncode": 1, "log": "original failure"}]}}
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            output = root / "build/failure.json"
            writer = scope.write_report
            with mock.patch.object(scope, "verify", side_effect=scope.HistoricalVerificationError(reports)), \
                    mock.patch.object(scope, "write_report", side_effect=lambda p, r: writer(p, r, root)), \
                    redirect_stdout(io.StringIO()):
                code = scope.main(["verify", "--output", str(output)])
            report = json.loads(output.read_text())
            self.assertEqual(code, 1)
            self.assertEqual(report["status"], "failed")
            self.assertEqual(report["diagnostics"]["historical_execution"], reports)
            self.assertFalse(report["new_model_inference"])


if __name__ == "__main__":
    unittest.main()
