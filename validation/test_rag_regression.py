"""Tampering and reporting-boundary checks on the archived failed evaluation."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from validation import rag_regression as module


class OriginalEvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with zipfile.ZipFile(module.ROOT / module.ORIGINAL / "artifact.zip") as source:
            cls.report = json.loads(source.read("build/isolated-rag/inference/live.json"))
            cls.benchmark = json.loads(source.read((module.PACKAGE / "benchmark.json").as_posix()))

    def test_original_failure_is_recomputed_and_remains_a_failure(self):
        result = module.audit_original()
        self.assertEqual(result["integrity"], "verified")
        self.assertEqual(result["historical_quality_status"], "failed")
        self.assertEqual(result["raw_exact_count"], 41)
        self.assertEqual(result["false_abstention_count"], 16)
        self.assertEqual(result["complete_positive_context_count"], 29)
        self.assertFalse(result["new_model_inference"])

    def test_modified_raw_gold_context_summary_threshold_or_gate_is_rejected(self):
        for mutate in (
            lambda r: r["cases"][0].update(selected_ids=[]),
            lambda r: r["cases"][0].update(expected_ids=[]),
            lambda r: r["cases"][0].update(context_complete=False),
            lambda r: r["cases"][0]["selector_response"].update(response='{"concept_ids":[]}'),
            lambda r: r["selection_quality"]["quality"].update(exact_match=1.0),
            lambda r: r["selection_quality"].update(false_abstention_rate=0.0),
            lambda r: r["configured_gates"].update(max_false_abstention_rate=1.0),
            lambda r: r.update(gates_passed=True, gate_failures=[]),
            lambda r: r["cases"].pop(),
        ):
            altered = copy.deepcopy(self.report)
            mutate(altered)
            with self.subTest(mutation=mutate), self.assertRaises(ValueError):
                module.audit_recorded_cases(altered, self.benchmark)

    def test_existing_reports_and_manifests_are_never_overwritten(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "report.json"
            module.write_new(path, {"status": "failed"})
            with self.assertRaises(FileExistsError):
                module.write_new(path, {"status": "passed"})
            self.assertEqual(json.loads(path.read_text()), {"status": "failed"})

    def test_one_ulp_aggregate_tolerance_cannot_change_ids_or_large_scores(self):
        self.assertTrue(module._equal_metric(0.6972222222222222, 0.6972222222222223))
        self.assertFalse(module._equal_metric(0.6972, 1.0))
        self.assertFalse(module._equal_metric(0.0, False))
        self.assertFalse(module._equal_metric(float("nan"), float("nan")))
        self.assertFalse(module._equal_metric("concept:a", "concept:b"))

    def test_unexpected_model_stops_before_creating_a_result(self):
        with tempfile.TemporaryDirectory() as folder:
            metadata = Path(folder) / "model.json"
            metadata.write_text(json.dumps({"models": [{"name": "qwen2.5:3b", "digest": "0" * 64}]}))
            output = Path(folder) / "inference"
            with patch.object(module, "verify_manifest", return_value={}), \
                 patch.object(module.subprocess, "run", side_effect=AssertionError("No model call permitted")), \
                 self.assertRaisesRegex(ValueError, "Observed model differs"):
                module.run(output, metadata)
            self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
