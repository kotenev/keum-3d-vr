"""Guard counterfactual replay against historical/raw-data laundering."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from evidence_tools.selector_policy_replay import (
    IMMUTABLE_CASE_FIELDS, ROOT, compare_cases, load_sources, main, replay,
)


class PolicyReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.review, cls.sources = load_sources()

    def test_complete_source_is_bound_to_all_five_original_zips(self):
        self.assertEqual(len(self.sources), 5)
        self.assertEqual(sum(report["case_count"] for report in self.sources.values()), 216)
        self.assertEqual(self.review["totals"]["v10"]["pipeline_exact"], 209)

    def test_input_and_raw_drift_are_rejected_but_policy_changes_are_separate(self):
        original = {"cases": [self.sources["bilingual_2026_12_04"]["cases"][0]]}
        for field in IMMUTABLE_CASE_FIELDS:
            after = copy.deepcopy(original)
            after["cases"][0][field] = "changed"
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "Immutable field changed"):
                compare_cases(original, after)
        after = copy.deepcopy(original)
        after["cases"][0]["effective_selected_ids"] = []
        after["cases"][0].update(returned_ids=[], citation_count=0, valid_registry_citations=0,
                                 returned_evidence_scores={"precision": 0.0, "recall": 0.0, "f1": 0.0, "exact_match": 0.0})
        after["cases"][0]["selector_request_analysis_sha256"] = "new-policy"
        rows = compare_cases(original, after)
        self.assertTrue(rows[0]["raw_exact"])
        self.assertTrue(rows[0]["pipeline_exact_before"])
        self.assertFalse(rows[0]["pipeline_exact_after"])

    def test_inconsistent_rendered_ids_cannot_be_hidden_by_correct_effective_ids(self):
        original = {"cases": [self.sources["bilingual_2026_12_04"]["cases"][0]]}
        after = copy.deepcopy(original)
        after["cases"][0]["returned_ids"] = ["concept:impossible"]
        with self.assertRaisesRegex(ValueError, "Rendered IDs"):
            compare_cases(original, after)

    def test_output_cannot_be_added_to_a_historical_inventory(self):
        with patch("evidence_tools.selector_policy_replay.replay") as execute:
            with self.assertRaisesRegex(ValueError, "frozen inputs"):
                main(["--out", str(ROOT / "data/selector_v10_ci_2026-12-07/new-replay.json")])
            execute.assert_not_called()

    def test_foreign_root_cannot_be_labelled_as_the_executed_implementation(self):
        with self.assertRaisesRegex(ValueError, "this checkout only"):
            replay(Path("/tmp/another-keum-checkout"))

    def test_empty_context_stays_out_of_the_raw_denominator(self):
        source = self.sources["challenge"]
        row = next(case for case in source["cases"] if case["id"] == "n30")
        result = compare_cases({"cases": [row]}, {"cases": [row]})[0]
        self.assertFalse(result["raw_completed"])
        self.assertIsNone(result["raw_exact"])
        self.assertTrue(result["pipeline_exact_after"])

    def test_all_216_original_responses_keep_raw_score_and_fix_seven_pipeline_errors(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary) / "preflights"
            result = replay(reports_dir=directory)
            candidates = {path.stem: json.loads(path.read_text()) for path in directory.glob("*.json")}
            from evidence_tools.selector_v11_protocol import make_plan
            plan = make_plan(self.sources, candidates)
            self.assertEqual(len(plan["schedule"]), 60)
            self.assertEqual(set(candidates), set(self.sources))
        self.assertEqual(result["counts"], {"case_count": 216, "raw_completed": 215,
                         "raw_exact": 205, "pipeline_exact_before": 209, "pipeline_exact_after": 216})
        self.assertEqual(result["residual_fixed_count"], 7)
        self.assertEqual(result["new_pipeline_regressions"], 0)
        self.assertTrue(result["all_original_gates_passed"])
        self.assertFalse(result["new_model_inference"])
        self.assertFalse(result["causal_prompt_effect_established"])
        self.assertEqual(len(result["higher_priority_gold_review"]), 3)


if __name__ == "__main__":
    unittest.main()
