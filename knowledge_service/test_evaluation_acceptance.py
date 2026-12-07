import copy
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from evaluate_selection import check_gates, digest, evaluate, registry_text
from knowledge_service import evaluation_acceptance as acceptance
from knowledge_service.runtime_state import DEFAULT_LLM_DIGEST, DEFAULT_LLM_MODEL
from knowledge_service.test_runtime_state import graph, write_runtime_evidence


class AcceptanceTests(unittest.TestCase):
    def setUp(self):
        self.g = graph("Alpha")
        self.benchmark = {"schema": "keum.rag_selection_benchmark.v1", "version": "synthetic",
                          "registry_text_sha256_at_authoring": digest(registry_text(self.g)),
                          "registry_policy": "require_exact_snapshot", "cases": [
            {"id": "synthetic-positive", "query": "Give the registry description for Alpha", "relevant_ids": ["concept:1"], "candidate_ids": ["concept:1"]},
            {"id": "synthetic-negative", "query": "Does Alpha prove perpetual motion?", "relevant_ids": [], "candidate_ids": ["concept:1"]}],
            "pre_registration": {"thresholds": acceptance.FIXTURE_GATES, "retrieval": "lexical", "k": 8}}
        self.metadata = {"models": [{"name": DEFAULT_LLM_MODEL, "digest": DEFAULT_LLM_DIGEST}]}
        self.env = patch.dict(os.environ, {"KEUM_LLM_MODEL": DEFAULT_LLM_MODEL, "KEUM_LLM_DIGEST": DEFAULT_LLM_DIGEST,
                                          "KEUM_LLM_RETRIES": "0", "KEUM_LLM_RESPONSE_FORMAT": "json_schema"})
        self.env.start()
        self.addCleanup(self.env.stop)

    def report(self, retrieval="fixture", fail=False):
        def selector(context):
            ids = ["concept:1"] if context["query"].startswith("Give") and not fail else []
            return json.dumps({"concept_ids": ids})
        report = evaluate(self.g, self.benchmark, mode="live", retrieval=retrieval, selector=selector,
                          timeout=720, request_timeout=60, model_metadata=self.metadata)
        report["configured_gates"] = dict(acceptance.FIXTURE_GATES)
        report["gate_failures"] = check_gates(report, **acceptance.FIXTURE_GATES)
        report["gates_passed"] = not report["gate_failures"]
        return report

    def test_exact_recorded_replay_keeps_raw_and_pipeline_separate(self):
        report = self.report(fail=True)
        result = acceptance.verify_report(report, self.benchmark, self.g, acceptance.FIXTURE_GATES, "fixture")
        self.assertFalse(result["gates_passed"])
        self.assertEqual(result["raw_exact_count"], 1)
        self.assertEqual(result["false_abstention_rate"], 1)
        self.assertIn("false abstention", " ".join(result["gate_failures"]))

    def test_forged_metrics_response_policy_gold_and_threshold_are_rejected(self):
        original = self.report()
        mutations = [lambda r: r["selection_quality"].update(false_abstention_rate=0.25),
                     lambda r: r["cases"][0].update(selected_ids=[]),
                     lambda r: r["cases"][0]["selector_response"].update(response='{"concept_ids": []}'),
                     lambda r: r["cases"][0]["selection_policy"].update(reason="forged"),
                     lambda r: r["cases"][0].update(expected_ids=[]),
                     lambda r: r["configured_gates"].update(max_false_abstention_rate=1.0),
                     lambda r: r.update(status="budget_exhausted"),
                     lambda r: r["selection_quality"].update(complete_context_evaluated_cases=0),
                     lambda r: r.update(rendered_citation_count=999),
                     lambda r: r["cases"][0].update(valid_registry_citations=999),
                     lambda r: r["cases"].pop(),
                     lambda r: r.update(gates_passed=False),
                     lambda r: r.update(mode="replay")]
        for mutation in mutations:
            bad = copy.deepcopy(original)
            mutation(bad)
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                acceptance.verify_report(bad, self.benchmark, self.g, acceptance.FIXTURE_GATES, "fixture")

    def create_package(self, folder, diagnostic=False):
        root = Path(folder)
        directory = root / "reports"
        directory.mkdir()
        (root / "data").mkdir()
        (root / "concept_engine").mkdir()
        runtime = write_runtime_evidence(root / "runtime")
        metadata_path = runtime / "observed-model-metadata.json"
        metadata_path.write_text(json.dumps(self.metadata))
        for filename in ("catalog.json", "references.json"):
            (root / "data" / filename).write_text("{}")
        for name in acceptance.IMPLEMENTATION_FILES:
            (root / "concept_engine" / name).write_bytes((acceptance.ROOT / "concept_engine" / name).read_bytes())
        outcomes = dict.fromkeys(acceptance.REQUIRED_STEPS, "success")
        for name, (filename, benchmark_path, retrieval, outcome) in acceptance.SUITES.items():
            (root / benchmark_path).write_text(json.dumps(self.benchmark))
            report = self.report(retrieval, fail=diagnostic and name == "challenge")
            report["benchmark_file_sha256"] = acceptance.sha(root / benchmark_path)
            report["input_files_sha256"] = {p: acceptance.sha(root / p) for p in ("data/catalog.json", "data/references.json")}
            report["model_metadata_file_sha256"] = acceptance.sha(metadata_path)
            (directory / filename).write_text(json.dumps(report))
            # Deliberately green/normalized outcome must not hide a failed gate.
            outcomes[outcome] = "success"
        (directory / "workflow-outcomes.json").write_text(json.dumps(outcomes))
        return root, directory

    def test_failed_diagnostic_is_not_hidden_by_green_step_or_job(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(acceptance, "build", return_value=self.g):
            root, directory = self.create_package(folder, diagnostic=True)
            report = acceptance.assess(directory, root)
            self.assertEqual(report["status"], "diagnostic_failure", report)
            self.assertFalse(report["accepted"])
            self.assertFalse(report["independent_holdout"])

    def test_complete_passing_package_and_execution_failure_are_distinct(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(acceptance, "build", return_value=self.g):
            root, directory = self.create_package(folder)
            result = acceptance.assess(directory, root)
            self.assertEqual(result["status"], "accepted", result)
            (directory / "holdout-live.json").unlink()
            self.assertEqual(acceptance.assess(directory, root)["status"], "execution_failure")

    def test_wrong_model_or_current_source_binding_cannot_pass(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(acceptance, "build", return_value=self.g):
            root, directory = self.create_package(folder)
            original = json.loads((directory / "live.json").read_bytes())
            for bad in (dict(original, model_identity={"name": DEFAULT_LLM_MODEL, "digest": "0" * 64}),
                        dict(original, input_files_sha256={})):
                (directory / "live.json").write_text(json.dumps(bad))
                self.assertEqual(acceptance.assess(directory, root)["status"], "execution_failure")

    def test_changed_inference_contract_cannot_pass_original_integration_gate(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(acceptance, "build", return_value=self.g):
            root, directory = self.create_package(folder)
            path = directory / "live.json"
            original = json.loads(path.read_bytes())
            mutations = [lambda r: r["model_configuration"].update(temperature=1),
                         lambda r: r["model_configuration"].update(max_tokens=999),
                         lambda r: r["model_configuration"].update(retries=2),
                         lambda r: r["model_configuration"].update(request_timeout_seconds=120),
                         lambda r: r["model_configuration"].update(response_format="json_object"),
                         lambda r: r.update(evaluation_timeout_seconds=1800),
                         lambda r: r.update(model="other"),
                         lambda r: r.update(model_metadata_file_sha256="0" * 64),
                         lambda r: r["model_identity"].update(metadata_sha256="0" * 64)]
            for mutation in mutations:
                changed = copy.deepcopy(original)
                mutation(changed)
                path.write_text(json.dumps(changed))
                with self.subTest(mutation=mutation):
                    result = acceptance.assess(directory, root)
                    self.assertEqual(result["status"], "execution_failure", result)
                    self.assertFalse(result["accepted"])

    def test_missing_or_changed_runtime_evidence_cannot_be_hidden_by_passing_scores(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(acceptance, "build", return_value=self.g):
            root, directory = self.create_package(folder)
            runtime = root / "runtime"
            original = {path.name: path.read_bytes() for path in runtime.iterdir()}
            for name in original:
                (runtime / name).unlink()
                result = acceptance.assess(directory, root)
                with self.subTest(missing=name):
                    self.assertEqual(result["status"], "execution_failure", result)
                    self.assertIn("runtime_evidence:", " ".join(result["execution_failures"]))
                (runtime / name).write_bytes(original[name])
            (runtime / "ollama-version.json").write_text('{"version": "changed"}')
            result = acceptance.assess(directory, root)
            self.assertEqual(result["status"], "execution_failure", result)

    def test_runtime_bindings_survive_artifact_relocation(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(acceptance, "build", return_value=self.g):
            root, directory = self.create_package(folder)
            original = acceptance.assess(directory, root)
            relocated = root / "artifact-extracted-runtime"
            shutil.copytree(root / "runtime", relocated)
            shutil.rmtree(root / "runtime")
            moved = acceptance.assess(directory, root, runtime_dir=relocated)
            for report in (original, moved):
                report.pop("observed_at_utc")
                self.assertTrue(report["accepted"], report)
                self.assertEqual(len([name for name in report["source_files_sha256"] if name.startswith("runtime/")]), 5)
            self.assertEqual(original, moved)

    def test_invalid_outcome_or_nonfinite_report_preserves_failed_acceptance(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(acceptance, "build", return_value=self.g):
            root, directory = self.create_package(folder)
            (directory / "workflow-outcomes.json").write_text("[]")
            (directory / "live.json").write_text('{"invalid": NaN}')
            result = acceptance.assess(directory, root)
            self.assertEqual(result["status"], "execution_failure", result)
            self.assertEqual(result["suites"]["fixture"]["status"], "unverifiable")

    def test_strict_gate_rechecks_uploaded_summary_without_rewriting_it(self):
        with tempfile.TemporaryDirectory() as folder:
            result = {"status": "accepted", "accepted": True, "execution_failures": [], "diagnostic_failures": [], "source_files_sha256": {"a": "hash"}}
            with patch.object(acceptance, "assess", return_value=result):
                self.assertEqual(acceptance.main(["--directory", folder]), 0)
                before = (Path(folder) / "acceptance.json").read_bytes()
                self.assertEqual(acceptance.main(["--directory", folder, "--strict"]), 0)
                changed = {**result, "source_files_sha256": {"a": "different"}}
            with patch.object(acceptance, "assess", return_value=changed):
                self.assertEqual(acceptance.main(["--directory", folder, "--strict"]), 1)
            self.assertEqual((Path(folder) / "acceptance.json").read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
