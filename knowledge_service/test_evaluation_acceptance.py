import copy
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from evaluate_selection import check_gates, digest, evaluate, registry_text
from knowledge_service import evaluation_acceptance as acceptance
from knowledge_service.runtime_state import DEFAULT_LLM_DIGEST, DEFAULT_LLM_MODEL
from knowledge_service.test_runtime_state import graph


class AcceptanceTests(unittest.TestCase):
    def setUp(self):
        self.g = graph("Alpha")
        self.benchmark = {"schema": "keum.rag_selection_benchmark.v1", "version": "synthetic",
                          "registry_text_sha256_at_authoring": digest(registry_text(self.g)),
                          "registry_policy": "require_exact_snapshot", "cases": [
            {"id": "synthetic-positive", "query": "Give the registry description for Alpha", "relevant_ids": ["concept:1"], "candidate_ids": ["concept:1"]},
            {"id": "synthetic-negative", "query": "Does Alpha prove perpetual motion?", "relevant_ids": [], "candidate_ids": ["concept:1"]}],
            "pre_registration": {"thresholds": acceptance.FIXTURE_GATES, "retrieval": "lexical", "k": 8}}
        self.env = patch.dict(os.environ, {"KEUM_LLM_MODEL": DEFAULT_LLM_MODEL, "KEUM_LLM_DIGEST": DEFAULT_LLM_DIGEST})
        self.env.start()
        self.addCleanup(self.env.stop)

    def report(self, retrieval="fixture", fail=False):
        def selector(context):
            ids = ["concept:1"] if context["query"].startswith("Give") and not fail else []
            return json.dumps({"concept_ids": ids})
        report = evaluate(self.g, self.benchmark, mode="live", retrieval=retrieval, selector=selector,
                          model_metadata={"models": [{"name": DEFAULT_LLM_MODEL, "digest": DEFAULT_LLM_DIGEST}]})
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
        for filename in ("catalog.json", "references.json"):
            (root / "data" / filename).write_text("{}")
        for name in ("grounded_answer.py", "knowledge_platform.py", "knowledge_graph.py", "selection_policy.py", "evaluate_selection.py"):
            (root / "concept_engine" / name).write_bytes((acceptance.ROOT / "concept_engine" / name).read_bytes())
        outcomes = dict.fromkeys(acceptance.REQUIRED_STEPS, "success")
        for name, (filename, benchmark_path, retrieval, outcome) in acceptance.SUITES.items():
            (root / benchmark_path).write_text(json.dumps(self.benchmark))
            report = self.report(retrieval, fail=diagnostic and name == "challenge")
            report["benchmark_file_sha256"] = acceptance.sha(root / benchmark_path)
            report["input_files_sha256"] = {p: acceptance.sha(root / p) for p in ("data/catalog.json", "data/references.json")}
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
