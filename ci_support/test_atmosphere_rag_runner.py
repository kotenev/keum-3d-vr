"""Exercise the extended runner's immutable inference and failure contracts."""
import ast
import copy
import inspect
import io
import json
from pathlib import Path
import subprocess
import unittest
from contextlib import redirect_stdout
from unittest import mock

from ci_support import atmosphere_rag_extension as scope
from ci_support import atmosphere_rag_runner as module
from validation import current_rag as frozen
from validation import test_current_rag as fixtures


class FrozenRunnerContractTests(unittest.TestCase):
    def test_only_workspace_verification_and_provenance_extend_the_frozen_runner(self):
        """All subprocess, options, timeout, replay and failure code is identical."""
        for name in ("offline", "run"):
            source = inspect.getsource(getattr(module, name))
            source = source.replace("    attach_scope(report, verified)\n", "")
            source = source.replace("    attach_scope(summary, verified)\n", "")
            source = source.replace("    retain_scope(verified, root, output)\n", "")
            source = source.replace(
                'verification_identity(verify(root)) == verification_identity(verified), "Workspace identity changed during offline evaluation"',
                'verify(root)["manifest_sha256"] == verified["manifest_sha256"], "Inputs changed during offline evaluation"')
            source = source.replace(
                'verification_identity(verify(root)) == verification_identity(verified), "Workspace identity changed during live inference"',
                'verify(root)["manifest_sha256"] == verified["manifest_sha256"], "Freeze changed during live inference"')
            source = source.replace('"keum.extended-exposed-rag-run.v1"', '"keum.current-exposed-rag-run.v1"')
            source = source.replace(',\n            "ci_extension": verified["ci_extension"]}', '}')
            with self.subTest(entrypoint=name):
                self.assertEqual(ast.dump(ast.parse(source)),
                                 ast.dump(ast.parse(inspect.getsource(getattr(frozen, name)))))
        for name in ("audit_report", "audit_ollama_runtime_evidence", "evaluate", "model_identity"):
            self.assertIs(getattr(module, name), getattr(frozen, name))


class ExtendedRunnerTests(unittest.TestCase):
    def setUp(self):
        # Reuse the original clearly synthetic model/runtime fixture; no real calls.
        self.fixture = fixtures.SyntheticLiveAuditTests("test_successful_run_retains_complete_raw_responses_and_strict_replay")
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.root = self.fixture.root
        self.verified = copy.deepcopy(self.fixture.verified)
        self.verified["ci_extension"] = {
            "manifest": scope.EXTENSION.as_posix(),
            "manifest_sha256": frozen.sha(scope.ROOT / scope.EXTENSION),
            "current_workspace_digest_sha256": "f" * 64,
        }
        self.verified["scope"] = "Synthetic runner guard fixture; not a model-quality result"
        target = self.root / scope.EXTENSION
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((scope.ROOT / scope.EXTENSION).read_bytes())
        self.builder = mock.patch.object(module, "build", return_value=self.fixture.graph)
        self.builder.start()
        self.addCleanup(self.builder.stop)

    def execute(self, report, *, exit_code=0, missing=False, error=None,
                changed_scope=False, changed_runtime=False):
        output = self.root / "build" / ("run-" + str(len(list(self.root.glob("build/run-*")))))

        def process(command, **kwargs):
            self.assertIn("--preregistered-gates", command)
            self.assertEqual(command[command.index("--k") + 1], "8")
            self.assertEqual(command[command.index("--retrieval") + 1], "lexical")
            self.assertEqual(command[command.index("--timeout") + 1], "1800")
            self.assertEqual(command[command.index("--request-timeout") + 1], "60")
            self.assertEqual(kwargs["timeout"], 1920)
            self.assertEqual(kwargs["env"]["KEUM_LLM_RETRIES"], "0")
            self.assertEqual(kwargs["env"]["KEUM_LLM_RESPONSE_FORMAT"], "json_schema")
            self.assertEqual(kwargs["env"]["KEUM_LLM_MODEL"], self.fixture.contract["model"])
            if error is not None:
                raise error
            if not missing:
                fixtures.write(output / "live.json", report)
                (output / "live.md").write_text("Synthetic full report fixture\n")
            if changed_runtime:
                fixtures.write(self.root / "ollama-version.json", {"version": "changed-mid-run"})
            return subprocess.CompletedProcess(command, exit_code)

        after = copy.deepcopy(self.verified)
        if changed_scope:
            after["ci_extension"]["current_workspace_digest_sha256"] = "d" * 64
        with mock.patch.object(module, "verify", side_effect=[self.verified, after]), \
             mock.patch.object(module, "checkout_sha", return_value="e" * 40), \
             mock.patch.object(module.subprocess, "run", side_effect=process):
            result = module.run("bilingual_2026_12_04", output, self.fixture.metadata_file,
                                self.root, runtime_dir=self.root)
        self.assertEqual(frozen.read(output / "summary.json"), result)
        self.assertEqual(result["files_sha256"][scope.EXTENSION.name],
                         self.verified["ci_extension"]["manifest_sha256"])
        self.assertEqual(result["ci_extension"], self.verified["ci_extension"])
        self.assertFalse(result["independent_holdout"])
        return result, output

    def test_full_response_and_runtime_audit_are_preserved_with_honest_workspace_identity(self):
        result, output = self.execute(self.fixture.report())
        self.assertEqual(result["status"], "passed", result)
        self.assertEqual(result["schema"], "keum.extended-exposed-rag-run.v1")
        self.assertEqual(result["recorded_response_audit"]["raw_completed_count"], 2)
        self.assertTrue(result["new_model_inference"])
        self.assertTrue(frozen.audit_run_runtime(result, output / "runtime")["audit"]["current"])

    def test_raw_quality_failure_remains_failed_after_pipeline_repair_and_zero_exit(self):
        result, _ = self.execute(self.fixture.report(raw_error=True), exit_code=0)
        self.assertEqual(result["status"], "failed")
        self.assertFalse(result["recorded_response_audit"]["gates_passed"])
        self.assertEqual(result["recorded_response_audit"]["raw_exact_count"], 1)
        self.assertEqual(result["recorded_response_audit"]["pipeline_exact_count"], 2)

    def test_failure_diagnostics_survive_missing_reports_timeout_and_process_error(self):
        for kwargs in ({"missing": True}, {"error": subprocess.TimeoutExpired("synthetic", 1)}, {"exit_code": 2}):
            with self.subTest(case=kwargs):
                result, output = self.execute(self.fixture.report(), **kwargs)
                self.assertEqual(result["status"], "failed")
                self.assertTrue((output / "evaluation.log").exists())

    def test_extension_change_during_inference_fails_even_with_unchanged_historical_manifest(self):
        result, _ = self.execute(self.fixture.report(), changed_scope=True)
        self.assertEqual(result["status"], "failed")
        self.assertIn("Workspace identity changed", result["audit_error"])

    def test_observed_runtime_change_preserves_a_failed_result(self):
        result, output = self.execute(self.fixture.report(), changed_runtime=True)
        self.assertEqual(result["status"], "failed")
        self.assertEqual(frozen.read(output / "runtime/ollama-version.json"), {"version": "synthetic-runtime-1"})

    def test_substituted_model_or_missing_runtime_cannot_start_model_execution(self):
        original = self.fixture.metadata_file.read_bytes()
        fixtures.write(self.fixture.metadata_file,
                       {"models": [{"name": frozen.DEFAULT_LLM_MODEL, "digest": "0" * 64}]})
        output = self.root / "build/must-not-run"
        with mock.patch.object(module, "verify", return_value=self.verified), \
             mock.patch.object(module.subprocess, "run") as execute, self.assertRaisesRegex(ValueError, "Observed model differs"):
            module.run("bilingual_2026_12_04", output, self.fixture.metadata_file, self.root)
        execute.assert_not_called()
        self.assertFalse(output.exists())
        self.fixture.metadata_file.write_bytes(original)
        (self.root / "runtime-audit.json").unlink()
        with mock.patch.object(module, "verify", return_value=self.verified), \
             mock.patch.object(module.subprocess, "run") as execute, self.assertRaises((OSError, ValueError)):
            module.run("bilingual_2026_12_04", output, self.fixture.metadata_file, self.root)
        execute.assert_not_called()
        self.assertFalse(output.exists())

    def test_recorded_report_or_model_configuration_substitution_cannot_pass(self):
        for mutate in (
            lambda value: value["model_configuration"].update(retries=1),
            lambda value: value["model_configuration"].update(max_tokens=999),
            lambda value: value["configured_gates"].update(min_exact_match=0),
            lambda value: value["cases"][0]["selector_response"].update(response='{"concept_ids":[]}'),
            lambda value: value["cases"].pop(),
        ):
            report = self.fixture.report()
            mutate(report)
            result, _ = self.execute(report)
            self.assertEqual(result["status"], "failed")
            self.assertFalse(result["new_model_inference"])

    def test_report_changed_after_replay_cannot_be_bound_as_success(self):
        real_audit = module.audit_report

        def mutate_after_audit(report, contract, metadata, metadata_file, root):
            replay = real_audit(report, contract, metadata, metadata_file, root)
            altered = copy.deepcopy(report)
            altered["cases"][0]["selector_response"]["response"] = '{"concept_ids":[]}'
            fixtures.write(metadata_file.parent / "live.json", altered)
            return replay

        with mock.patch.object(module, "audit_report", side_effect=mutate_after_audit):
            result, _ = self.execute(self.fixture.report())
        self.assertEqual(result["status"], "failed")
        self.assertIn("Captured live report changed", result["audit_error"])

    def test_offline_never_calls_model_or_claims_model_quality(self):
        output = self.root / "build/offline.json"
        with mock.patch.object(module, "verify", return_value=self.verified), \
             mock.patch("evaluate_selection.select_evidence", side_effect=AssertionError("Offline cannot call a model")):
            result = module.offline("bilingual_2026_12_04", output, self.root)
        self.assertFalse(result["new_model_inference"])
        self.assertEqual(result["model_quality_status"], "not_evaluated")
        self.assertIsNone(frozen.read(output)["selection_quality"])
        self.assertEqual(frozen.read(output)["ci_extension"], self.verified["ci_extension"])

    def test_output_guard_protects_extension_sources_and_existing_evidence(self):
        for path in (self.fixture.metadata_file, self.root / "ci_support/new.json", self.root / "data/new.json"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                module.output_location(path, self.root)

    def test_cli_returns_nonzero_for_preserved_failure(self):
        with mock.patch.object(module, "run", return_value={"status": "failed"}), redirect_stdout(io.StringIO()):
            self.assertEqual(module.main(["run", "--suite", "bilingual_2026_12_04", "--output", "build/inference",
                                          "--observed-metadata", "observed.json", "--runtime-dir", "build/runtime"]), 1)


if __name__ == "__main__":
    unittest.main()
