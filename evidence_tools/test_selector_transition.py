"""Protect paired comparisons from altered responses, cohorts and denominators."""
import copy
import json
import unittest

from evidence_tools.selector_transition import canonical_sha, case_index, compare_reports, counted_case


REGISTRY = {cid: {"id": cid, "label": label, "description": text} for cid, label, text in (
    ("a", "Amber", "An amber sketch."), ("b", "Beryl", "A beryl sketch."))}


def case(cid="case", expected=None, selected=None, effective=None, called=True):
    expected = ["a"] if expected is None else expected
    selected = ["a"] if selected is None else selected
    effective = selected if effective is None else effective
    visible = ["a", "b"] if called else []
    evidence = [{"concept_id": rid, "label": REGISTRY[rid]["label"], "excerpt": REGISTRY[rid]["description"],
                 "status": "registry_description_not_independent_evidence"} for rid in visible]
    return {"id": cid, "query": "Quote the named text.", "expected_ids": expected,
            "visible_ids": visible, "retrieved_ids": visible,
            "selector_context_sha256": canonical_sha({"query": "Quote the named text.", "evidence": evidence}),
            "selector_request_analysis_sha256": "hints", "selected_ids": selected,
            "effective_selected_ids": effective,
            "selector_response": {"status": "response", "response": json.dumps({"concept_ids": selected})} if called else {"status": "not_attempted"},
            "selection_status": ("accepted" if selected else "abstained") if called else "not_attempted",
            "selection_attempted": called,
            "selection_scores": {"exact_match": float(set(selected) == set(expected))} if called else None,
            "end_to_end_scores": {"exact_match": float(set(effective) == set(expected))},
            "answer_status": "grounded_selection" if effective else "insufficient_evidence",
            "selection_policy": {"reason": None}}


def report(*rows):
    return {"cases": list(rows), "case_count": len(rows), "benchmark_sha256": "benchmark",
            "registry_text_sha256": "registry", "retrieval_mode": "lexical", "k": 8,
            "context_configuration": {"max_description_characters": 1200},
            "configured_gates": {"min_exact_match": 0.75}, "gate_failures": [], "gates_passed": True,
            "model_identity": {"name": "synthetic", "digest": "unchanged"},
            "model_configuration": {"temperature": 0, "max_tokens": 96, "response_format": "json_schema",
                                    "request_timeout_seconds": 60, "retries": 0},
            "evaluation_timeout_seconds": 1800}


class SelectorTransitionTests(unittest.TestCase):
    def test_correct_no_context_abstention_has_only_pipeline_credit(self):
        counts = counted_case(case(expected=[], selected=[], called=False))
        self.assertEqual(counts["raw_completed"], 0)
        self.assertEqual(counts["raw_exact"], 0)
        self.assertEqual(counts["negative_raw_denominator"], 0)
        self.assertEqual(counts["correct_raw_abstention"], 0)
        self.assertEqual(counts["pipeline_exact"], 1)

    def test_policy_correction_does_not_improve_raw_score(self):
        counts = counted_case(case(expected=[], selected=["a"], effective=[]))
        self.assertEqual(counts["raw_exact"], 0)
        self.assertEqual(counts["pipeline_exact"], 1)
        self.assertEqual(counts["correct_raw_abstention"], 0)

    def test_changed_raw_capture_is_rejected(self):
        row = case()
        row["selector_response"]["response"] = '{"concept_ids":["b"]}'
        with self.assertRaisesRegex(ValueError, "original response"):
            counted_case(row)

    def test_forged_raw_score_is_rejected(self):
        row = case(selected=["b"])
        row["selection_scores"]["exact_match"] = 1.0
        with self.assertRaisesRegex(ValueError, "raw exact score"):
            counted_case(row)

    def test_duplicate_cases_cannot_silently_disappear(self):
        with self.assertRaisesRegex(ValueError, "duplicate case"):
            case_index(report(case(), case()))

    def test_altered_gold_or_context_cannot_be_paired(self):
        before = report(case())
        for field, value in (("expected_ids", ["b"]), ("selector_context_sha256", "altered"),
                             ("query", "A different question")):
            after = copy.deepcopy(before)
            after["cases"][0][field] = value
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "case binding"):
                compare_reports(before, after, REGISTRY)

    def test_changed_gates_or_model_cannot_be_paired(self):
        before = report(case())
        after = copy.deepcopy(before)
        after["configured_gates"]["min_exact_match"] = 0.5
        with self.assertRaisesRegex(ValueError, "contract differs"):
            compare_reports(before, after, REGISTRY)
        after = copy.deepcopy(before)
        after["model_identity"]["digest"] = "different"
        with self.assertRaisesRegex(ValueError, "model identity"):
            compare_reports(before, after, REGISTRY)

    def test_response_order_change_is_not_a_quality_change(self):
        result = compare_reports(report(case(expected=["a", "b"], selected=["a", "b"])),
                                 report(case(expected=["a", "b"], selected=["b", "a"])), REGISTRY)
        self.assertEqual(result["transitions"]["raw_response_bytes_changed"], 1)
        self.assertEqual(result["transitions"]["raw_selected_set_changed"], 0)
        self.assertEqual(result["before"]["raw_exact"], result["after"]["raw_exact"])

    def test_equal_totals_do_not_hide_improvements_and_regressions(self):
        before = report(case("first", selected=["b"]), case("second"))
        after = report(case("first"), case("second", selected=["b"]))
        result = compare_reports(before, after, REGISTRY)
        self.assertEqual(result["before"]["raw_exact"], 1)
        self.assertEqual(result["after"]["raw_exact"], 1)
        self.assertEqual(result["transitions"]["raw_improvements"], 1)
        self.assertEqual(result["transitions"]["raw_regressions"], 1)
        self.assertEqual([row["id"] for row in result["errors"]], ["second"])


if __name__ == "__main__":
    unittest.main()
