import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from evaluate_selection import (QUALITY_GATES, authorize_benchmark_evaluation, check_gates, digest, evaluate,
                                governed_evaluation_controls, load_benchmark, markdown_report,
                                model_identity, new_evaluation_output, registry_text, score_ids)
from knowledge_graph import ROOT, build
from knowledge_platform import LLMUnavailable


class SelectionEvaluationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.graph = {"nodes": [
            {"id": "concept:1", "kind": "concept", "label": "Wrong", "description": "Unrelated alpha."},
            {"id": "concept:2", "kind": "concept", "label": "Target", "description": "Target beta."},
            {"id": "concept:3", "kind": "concept", "label": "Third", "description": "Third gamma."},
        ], "edges": []}

    def benchmark(self, cases=None):
        return {"schema": "keum.rag_selection_benchmark.v1", "version": "test", "cases": cases or [
            {"id": "positive", "query": "Target", "relevant_ids": ["concept:2"],
             "candidate_ids": ["concept:1", "concept:2", "concept:3"], "suites": ["full"]},
            {"id": "negative", "query": "Missing measurement for Target", "relevant_ids": [],
             "candidate_ids": ["concept:1", "concept:2", "concept:3"], "suites": ["full"]},
        ]}

    def test_offline_has_no_llm_quality_even_if_fallback_is_correct(self):
        report = evaluate(self.graph, self.benchmark(), mode="offline", retrieval="lexical")
        self.assertEqual(report["status"], "baseline_only")
        self.assertIsNone(report["selection_quality"])
        self.assertEqual(report["cases"][0]["returned_evidence_scores"]["exact_match"], 1)
        self.assertIsNone(report["cases"][0]["selection_scores"])

    def test_proposed_holdout_cannot_reach_retrieval_or_inference(self):
        benchmark = self.benchmark()
        benchmark.update(version="v11-prospective-bilingual-synthetic", annotation_status="proposed_draft",
                         evaluation_status="blocked_pending_independent_review")
        for status in (benchmark["evaluation_status"], "reviewed_frozen_for_first_use", ""):
            benchmark["evaluation_status"] = status
            for mode in ("offline", "live", "replay"):
                with self.subTest(status=status, mode=mode), patch("evaluate_selection.retrieve") as retrieval, \
                     patch("evaluate_selection.select_evidence") as selector, self.assertRaisesRegex(ValueError, "blocked"):
                    evaluate(self.graph, benchmark, mode=mode)
                retrieval.assert_not_called()
                selector.assert_not_called()

    def test_reviewed_successor_needs_bound_preflight_and_current_freeze(self):
        benchmark = self.benchmark()
        benchmark.update(version="v11-prospective-bilingual-reviewed-synthetic",
                         evaluation_status="reviewed_frozen_for_first_use",
                         annotation_status="independently_human_reviewed_registry_relevance",
                         independent_human_validation=True, gold_review_result_sha256="a" * 64,
                         pre_registration={"implementation_digest_sha256": "b" * 64})
        for case in benchmark["cases"]:
            case["gold_review"] = {"status": "reviewed", "requires_blinded_independent_review": True}
        authorization = {"status": "eligible_for_first_scoring_by_attestation",
                         "benchmark_sha256": digest(benchmark), "review_result_sha256": "a" * 64,
                         "implementation_digest_sha256": "b" * 64}
        with self.assertRaisesRegex(ValueError, "authorization"):
            authorize_benchmark_evaluation(benchmark)
        with patch("validation.current_rag.verify", return_value={"implementation_digest_sha256": "changed"}), \
             self.assertRaisesRegex(ValueError, "current frozen implementation"):
            authorize_benchmark_evaluation(benchmark, authorization)
        with patch("validation.current_rag.verify", return_value={"implementation_digest_sha256": "b" * 64}):
            authorize_benchmark_evaluation(benchmark, authorization)
        authorization["benchmark_sha256"] = "different"
        with self.assertRaisesRegex(ValueError, "authorization"):
            authorize_benchmark_evaluation(benchmark, authorization)

    def test_governed_scoring_rejects_subset_retrieval_and_budget_overrides(self):
        benchmark = self.benchmark()
        benchmark["pre_registration"] = {"case_count": 2, "retrieval": "lexical", "k": 8,
            "evaluation_timeout_seconds": 1800, "request_timeout_seconds": 60,
            "thresholds": {name: 0.5 for name in QUALITY_GATES}}
        valid = dict(mode="offline", retrieval="lexical", k=8, suite="full", limit=None,
                     timeout=1800, request_timeout=60)
        for field, value in (("limit", 1), ("suite", "subset"), ("retrieval", "fixture"),
                             ("k", 1), ("timeout", None), ("request_timeout", 120)):
            with self.subTest(field=field), patch("evaluate_selection.authorize_benchmark_evaluation", return_value=True), \
                 patch("evaluate_selection.retrieve") as retrieval, self.assertRaisesRegex(ValueError, "complete preregistered"):
                evaluate(self.graph, benchmark, **{**valid, field: value})
            retrieval.assert_not_called()
        governed_evaluation_controls(benchmark, **valid, metadata=None)
        benchmark["cases"][0]["suites"] = ["excluded"]
        with self.assertRaisesRegex(ValueError, "complete preregistered"):
            governed_evaluation_controls(benchmark, **valid, metadata=None)
        benchmark["cases"][0]["suites"] = ["full"]
        benchmark["pre_registration"]["thresholds"].pop("min_exact_match")
        with self.assertRaisesRegex(ValueError, "quality gates"):
            governed_evaluation_controls(benchmark, **valid, metadata=None)

    def test_governed_live_uses_original_format_model_and_real_selector_path(self):
        benchmark = self.benchmark()
        benchmark["pre_registration"] = {"case_count": 2, "retrieval": "lexical", "k": 8,
            "evaluation_timeout_seconds": 1800, "request_timeout_seconds": 60,
            "thresholds": {name: 0.5 for name in QUALITY_GATES}, "model": "synthetic", "model_digest": "d" * 64}
        valid = dict(mode="live", retrieval="lexical", k=8, suite="full", limit=None,
                     timeout=1800, request_timeout=60)
        metadata = {"models": [{"name": "synthetic", "digest": "d" * 64}]}
        with patch.dict(os.environ, {"KEUM_LLM_MODEL": "synthetic", "KEUM_LLM_RETRIES": "0",
                                     "KEUM_LLM_RESPONSE_FORMAT": "json_object"}):
            with self.assertRaisesRegex(ValueError, "JSON schema"):
                governed_evaluation_controls(benchmark, **valid, metadata=metadata)
        with patch("evaluate_selection.authorize_benchmark_evaluation", return_value=True), \
             patch("evaluate_selection.governed_evaluation_controls"), \
             patch("evaluate_selection.retrieve") as retrieval, self.assertRaisesRegex(ValueError, "custom selector"):
            evaluate(self.graph, benchmark, **valid, selector=lambda _: '{"concept_ids":[]}')
        retrieval.assert_not_called()

    def test_new_reports_cannot_overwrite_json_markdown_or_historical_inputs(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "run.json"
            self.assertEqual(new_evaluation_output(output), output)
            for existing in (output, output.with_suffix(".md")):
                existing.write_text("retained result")
                with self.assertRaisesRegex(ValueError, "Preserve existing evaluation"):
                    new_evaluation_output(output)
                self.assertEqual(existing.read_text(), "retained result")
                existing.unlink()
        with self.assertRaisesRegex(ValueError, "preserving frozen inputs"):
            new_evaluation_output(ROOT / "data/selector_v10_ci_2026-12-07/new-result.json")

    def test_valid_selection_and_abstention_score_perfectly(self):
        responses = {"positive": '{"concept_ids":["concept:2"]}', "negative": '{"concept_ids":[]}'}
        report = evaluate(self.graph, self.benchmark(), mode="replay", retrieval="fixture", responses=responses)
        self.assertEqual(report["selection_quality"]["quality"]["exact_match"], 1)
        self.assertEqual(report["selection_quality"]["correct_abstention_rate"], 1)
        self.assertEqual(report["fallback_rate"], 0)
        self.assertEqual(report["registry_citation_coverage"], 1)
        self.assertEqual(report["model_execution"], "recorded_responses_not_live")
        self.assertEqual(check_gates(report, min_correct_abstention_rate=0.75,
                                    max_false_abstention_rate=0.10), [])

    def test_fallback_never_rescues_invalid_model_score(self):
        one = self.benchmark()["cases"][:1]
        one[0]["candidate_ids"] = ["concept:2", "concept:1", "concept:3"]
        report = evaluate(self.graph, self.benchmark(one), mode="replay", retrieval="fixture", responses={"positive": "invented facts"})
        self.assertEqual(report["returned_evidence_quality"]["exact_match"], 1)
        self.assertEqual(report["selection_quality"]["quality"]["exact_match"], 0)
        self.assertEqual(report["selection_quality"]["invalid_output_rate"], 1)
        self.assertEqual(report["fallback_rate"], 1)

    def test_invalid_empty_gold_is_not_successful_abstention(self):
        negative = self.benchmark()["cases"][1:]
        report = evaluate(self.graph, self.benchmark(negative), mode="replay", retrieval="fixture", responses={"negative": 'garbage'})
        self.assertEqual(report["selection_quality"]["quality"]["exact_match"], 0)
        self.assertEqual(report["selection_quality"]["correct_abstention_rate"], 0)

    def test_all_unavailable_has_no_semantic_quality_score(self):
        def fail(_):
            raise LLMUnavailable("timeout")
        report = evaluate(self.graph, self.benchmark(), mode="live", retrieval="fixture", selector=fail)
        self.assertEqual(report["status"], "model_unavailable")
        self.assertIsNone(report["selection_quality"]["quality"])
        self.assertEqual(report["selection_quality"]["unavailable_rate"], 1)
        self.assertTrue(check_gates(report, min_exact_match=0.1))

    def test_retrieval_miss_is_separate_from_conditional_selection_quality(self):
        cases = self.benchmark()["cases"][:1]
        cases[0]["query"] = "Wrong"
        report = evaluate(self.graph, self.benchmark(cases), mode="replay", retrieval="lexical", responses={"positive": '{"concept_ids":[]}'})
        self.assertEqual(report["retrieval"]["mean_recall_at_k"], 0)
        self.assertEqual(report["selection_quality"]["quality"]["exact_match"], 0)
        self.assertIsNone(report["selection_quality"]["quality_given_complete_context"])

    def test_visible_recall_includes_the_eighth_retrieved_record(self):
        nodes = [{"id": f"concept:{n}", "kind": "concept", "label": "match", "description": "same"} for n in range(1, 9)]
        graph = {"nodes": nodes, "edges": []}
        cases = [{"id": "last", "query": "match", "relevant_ids": ["concept:8"], "candidate_ids": ["concept:8"]}]
        report = evaluate(graph, self.benchmark(cases), mode="offline", k=8)
        self.assertEqual(report["retrieval"]["mean_recall_at_k"], 1)
        self.assertEqual(report["retrieval"]["visible_context_recall"], 1)
        self.assertEqual(report["context_configuration"]["max_records"], 8)

    def test_visible_recall_still_exposes_truncation_above_the_bounded_window(self):
        nodes = [{"id": f"concept:{n:02d}", "kind": "concept", "label": "match", "description": "same"} for n in range(1, 10)]
        graph = {"nodes": nodes, "edges": []}
        cases = [{"id": "last", "query": "match", "relevant_ids": ["concept:09"], "candidate_ids": ["concept:09"]}]
        report = evaluate(graph, self.benchmark(cases), mode="offline", k=9)
        self.assertEqual(report["retrieval"]["mean_recall_at_k"], 1)
        self.assertEqual(report["retrieval"]["visible_context_recall"], 0)

    def test_missing_replay_is_a_configuration_error(self):
        with self.assertRaisesRegex(ValueError, "missing cases"):
            evaluate(self.graph, self.benchmark(), mode="replay", responses={"positive": '{"concept_ids":[]}'})

    def test_captured_live_report_round_trip_preserves_selection_outcomes(self):
        cases = self.benchmark()["cases"]
        cases += [dict(cases[0], id="invalid"), dict(cases[0], id="down"),
                  dict(cases[0], id="wrong_type"),
                  {"id": "empty_context", "query": "No context", "relevant_ids": [],
                   "candidate_ids": [], "suites": ["full"]}]
        benchmark = self.benchmark(cases)
        raw_invalid = 'unparseable model response with a trailing { bracket'
        outputs = iter(['{"concept_ids":["concept:2"]}', '{"concept_ids":[]}', raw_invalid,
                        LLMUnavailable("Do not log https://user:transport-secret@example.test or secret-key"),
                        {"wrong": "response type"}])

        def fake_endpoint(_):
            output = next(outputs)
            if isinstance(output, Exception):
                raise output
            return output

        with patch.dict("os.environ", {"KEUM_LLM_API_KEY": "secret-key"}):
            live = evaluate(self.graph, benchmark, mode="live", retrieval="fixture", selector=fake_endpoint)
        saved = json.loads(json.dumps(live))  # The same JSON persisted by the CLI.
        self.assertEqual(saved["cases"][2]["selector_response"]["response"], raw_invalid)
        self.assertEqual(saved["cases"][3]["selector_response"], {"status": "unavailable"})
        self.assertEqual(saved["cases"][4]["selector_response"], {"status": "invalid_response_type"})
        self.assertEqual(saved["cases"][5]["selector_response"], {"status": "not_attempted"})
        self.assertNotIn("transport-secret", json.dumps(saved))
        self.assertNotIn("secret-key", json.dumps(saved))
        with patch("evaluate_selection.select_evidence", side_effect=AssertionError("Replay must not call a model")):
            replay = evaluate(self.graph, benchmark, mode="replay", retrieval="fixture", responses=saved)
        for field in ("selection_status_counts", "fallback_rate", "returned_evidence_quality", "status"):
            self.assertEqual(live[field], replay[field])
        for key, value in live["selection_quality"].items():
            if not key.startswith("latency_"):
                self.assertEqual(value, replay["selection_quality"][key], key)
        for original, reproduced in zip(live["cases"], replay["cases"]):
            for field in ("selection_attempted", "selection_status", "selector_response", "selected_ids",
                          "selection_scores", "answer_status", "fallback_reason", "returned_ids"):
                self.assertEqual(original[field], reproduced[field], (original["id"], field))
        self.assertEqual(replay["replay_source_report_sha256"], digest(saved))
        self.assertEqual(replay["model_execution"], "recorded_responses_not_live")

    def test_report_replay_rejects_context_drift_or_missing_raw_capture(self):
        benchmark = self.benchmark()
        live = evaluate(self.graph, benchmark, mode="live", retrieval="fixture",
                        selector=lambda _: '{"concept_ids":[]}')
        changed_graph = json.loads(json.dumps(self.graph))
        changed_graph["nodes"][0]["description"] = "Changed source text"
        with self.assertRaisesRegex(ValueError, "registry text differs"):
            evaluate(changed_graph, benchmark, mode="replay", retrieval="fixture", responses=live)
        changed_benchmark = json.loads(json.dumps(benchmark))
        changed_benchmark["cases"][0]["query"] = "Different question"
        with self.assertRaisesRegex(ValueError, "benchmark differs"):
            evaluate(self.graph, changed_benchmark, mode="replay", retrieval="fixture", responses=live)
        with self.assertRaisesRegex(ValueError, "candidate mode/k differs"):
            evaluate(self.graph, benchmark, mode="replay", retrieval="lexical", responses=live)
        live["cases"][0].pop("selector_response")
        with self.assertRaisesRegex(ValueError, "raw response capture"):
            evaluate(self.graph, benchmark, mode="replay", retrieval="fixture", responses=live)

    def test_quality_gate_cannot_pass_on_offline_baseline(self):
        report = evaluate(self.graph, self.benchmark())
        self.assertEqual(check_gates(report, min_exact_match=0), ["selection exact match is not measured"])

    def test_correct_positive_answers_cannot_hide_failed_abstention(self):
        graph = build()
        benchmark = load_benchmark(ROOT / "data/rag_selection_benchmark.json", graph)
        responses = {c["id"]: json.dumps({"concept_ids": c["relevant_ids"] or [c["candidate_ids"][0]]})
                     for c in benchmark["cases"]}
        report = evaluate(graph, benchmark, mode="replay", retrieval="fixture", responses=responses)
        previous = dict(min_exact_match=0.50, max_invalid_rate=0.10,
                        max_unavailable_rate=0.10, max_fallback_rate=0.10)
        self.assertEqual(report["selection_quality"]["quality"]["exact_match"], 0.75)
        self.assertEqual(report["selection_quality"]["correct_abstention_rate"], 0)
        self.assertEqual(check_gates(report, **previous), [])
        failures = check_gates(report, **previous, min_correct_abstention_rate=0.75,
                               max_false_abstention_rate=0.10)
        self.assertEqual(len(failures), 1)
        self.assertIn("correct abstention rate = 0.0000", failures[0])

    def test_high_exact_match_cannot_hide_excessive_false_abstention(self):
        graph = build()
        benchmark = load_benchmark(ROOT / "data/rag_selection_benchmark.json", graph)
        false_refusals = {c["id"] for c in benchmark["cases"] if c["relevant_ids"]}
        false_refusals = set(sorted(false_refusals)[:3])
        responses = {c["id"]: json.dumps({"concept_ids": [] if c["id"] in false_refusals else c["relevant_ids"]})
                     for c in benchmark["cases"]}
        report = evaluate(graph, benchmark, mode="replay", retrieval="fixture", responses=responses)
        previous = dict(min_exact_match=0.50, max_invalid_rate=0.10,
                        max_unavailable_rate=0.10, max_fallback_rate=0.10)
        self.assertEqual(report["selection_quality"]["quality"]["exact_match"], 29 / 32)
        self.assertEqual(report["selection_quality"]["correct_abstention_rate"], 1)
        self.assertEqual(report["selection_quality"]["false_abstention_rate"], 3 / 24)
        self.assertEqual(check_gates(report, **previous), [])
        failures = check_gates(report, **previous, min_correct_abstention_rate=0.75,
                               max_false_abstention_rate=0.10)
        self.assertEqual(len(failures), 1)
        self.assertIn("false abstention rate = 0.1250", failures[0])

    def test_abstention_gates_fail_when_their_rate_is_not_measured(self):
        offline = evaluate(self.graph, self.benchmark())
        failures = check_gates(offline, min_correct_abstention_rate=0.75,
                               max_false_abstention_rate=0.10)
        self.assertEqual(failures, ["correct abstention rate is not measured",
                                    "false abstention rate is not measured"])
        positive = self.benchmark()["cases"][:1]
        negative = self.benchmark()["cases"][1:]
        for cases, responses, gate, expected in (
            (positive, {"positive": '{"concept_ids":["concept:2"]}'},
             {"min_correct_abstention_rate": 0.75}, "correct abstention rate is not measured"),
            (negative, {"negative": '{"concept_ids":[]}'},
             {"max_false_abstention_rate": 0.10}, "false abstention rate is not measured"),
        ):
            with self.subTest(gate=gate):
                report = evaluate(self.graph, self.benchmark(cases), mode="replay",
                                  retrieval="fixture", responses=responses)
                self.assertEqual(check_gates(report, **gate), [expected])
        unavailable = evaluate(self.graph, self.benchmark(), mode="replay", retrieval="fixture",
                               responses={"positive": {"status": "unavailable"},
                                          "negative": {"status": "unavailable"}})
        self.assertEqual(check_gates(unavailable, min_correct_abstention_rate=0.75,
                                     max_false_abstention_rate=0.10), failures)

    def test_cli_wires_both_abstention_thresholds(self):
        import contextlib
        import io
        from evaluate_selection import main
        responses = {"positive": '{"concept_ids":[]}', "negative": '{"concept_ids":["concept:1"]}'}
        with tempfile.TemporaryDirectory() as directory:
            directory = Path(directory)
            benchmark_path = directory / "benchmark.json"
            responses_path = directory / "responses.json"
            output_path = directory / "report.json"
            benchmark_path.write_text(json.dumps(self.benchmark()), encoding="utf-8")
            responses_path.write_text(json.dumps(responses), encoding="utf-8")
            with patch("evaluate_selection.build", return_value=self.graph), contextlib.redirect_stdout(io.StringIO()):
                code = main(["--benchmark", str(benchmark_path), "--mode", "replay", "--retrieval", "fixture",
                             "--responses", str(responses_path), "--out", str(output_path),
                             "--min-correct-abstention-rate", "0.75", "--max-false-abstention-rate", "0.10"])
            report = json.loads(output_path.read_text(encoding="utf-8"))
        self.assertEqual(code, 1)
        self.assertEqual(len(report["gate_failures"]), 2)
        self.assertTrue(any("correct abstention rate" in x for x in report["gate_failures"]))
        self.assertTrue(any("false abstention rate" in x for x in report["gate_failures"]))

    def test_total_budget_skips_further_calls_and_restores_environment(self):
        with patch("evaluate_selection.time.monotonic", side_effect=[10, 11, 12, 13, 14]), \
             patch.dict("os.environ", {"KEUM_LLM_TIMEOUT": "77"}):
            report = evaluate(self.graph, self.benchmark(), mode="live", retrieval="fixture", timeout=0.5,
                              selector=lambda _: self.fail("No request should run after budget exhaustion"))
            import os
            self.assertEqual(os.environ["KEUM_LLM_TIMEOUT"], "77")
        self.assertEqual(report["status"], "budget_exhausted")
        self.assertEqual(report["budget_exhausted_cases"], 2)
        self.assertEqual(report["selection_quality"]["attempted_cases"], 0)
        replay = evaluate(self.graph, self.benchmark(), mode="replay", retrieval="fixture",
                          responses=json.loads(json.dumps(report)))
        self.assertEqual(replay["status"], "budget_exhausted")
        self.assertEqual(replay["budget_exhausted_cases"], 2)
        self.assertEqual(replay["selection_quality"]["attempted_cases"], 0)

    def test_fixed_benchmark_has_real_ids_and_nontrivial_order(self):
        graph = build()
        benchmark = load_benchmark(ROOT / "data/rag_selection_benchmark.json", graph)
        self.assertEqual(len(benchmark["cases"]), 32)
        positives = [c for c in benchmark["cases"] if c["relevant_ids"]]
        self.assertTrue(any(c["candidate_ids"][0] not in c["relevant_ids"] for c in positives))
        self.assertGreaterEqual(sum(not c["relevant_ids"] for c in benchmark["cases"]), 6)
        self.assertTrue(any(len(c["relevant_ids"]) > 1 for c in positives))

    def test_label_drift_invalidates_gold_instead_of_silently_relabeling(self):
        benchmark = self.benchmark()
        benchmark["cases"][0]["relevant_labels"] = ["Stale label"]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "benchmark.json"
            path.write_text(json.dumps(benchmark))
            with self.assertRaisesRegex(ValueError, "label drift"):
                load_benchmark(path, self.graph)

    def test_precision_and_recall_penalize_extraneous_ids(self):
        scores = score_ids(["a", "b"], ["a", "c"])
        self.assertEqual(scores["precision"], 0.5)
        self.assertEqual(scores["recall"], 0.5)
        self.assertEqual(scores["exact_match"], 0)

    def test_markdown_exposes_not_measured_in_offline_mode(self):
        text = markdown_report(evaluate(self.graph, self.benchmark()))
        self.assertIn("LLM selection exact match | not measured", text)
        self.assertIn("Fallback results do not contribute", text)

    def test_pinned_registry_cannot_be_bypassed_by_direct_evaluate(self):
        benchmark = self.benchmark()
        benchmark["registry_policy"] = "require_exact_snapshot"
        benchmark["registry_text_sha256_at_authoring"] = digest(registry_text(self.graph))
        self.assertFalse(evaluate(self.graph, benchmark)["registry_drift"])
        changed = json.loads(json.dumps(self.graph))
        changed["nodes"][1]["description"] = "Target no longer has the old meaning."
        with self.assertRaisesRegex(ValueError, "Pinned registry text differs"):
            evaluate(changed, benchmark)

    def test_reviewed_snapshot_preserves_development_questions_and_history(self):
        import hashlib
        graph = build()
        old_path = ROOT / "data/rag_selection_benchmark.json"
        old = load_benchmark(old_path, graph)
        reviewed = load_benchmark(ROOT / "data/rag_selection_benchmark_current.json", graph)
        self.assertEqual(old["cases"], reviewed["cases"])
        self.assertEqual(reviewed["review"]["predecessor_file_sha256"], hashlib.sha256(old_path.read_bytes()).hexdigest())
        self.assertEqual(reviewed["review"]["predecessor_benchmark_sha256"], digest(old))
        self.assertFalse(evaluate(graph, reviewed)["registry_drift"])
        self.assertTrue(evaluate(graph, old)["registry_drift"])
        saved = json.loads((ROOT / "data/rag_evaluation_runs/2026-12-03-qwen3b-live.json").read_text())
        replay = evaluate(graph, old, mode="replay", retrieval="fixture", responses=saved)
        self.assertEqual(replay["selection_quality"]["quality"]["exact_match"], 30 / 32)

    def test_holdout_has_disjoint_gold_and_explicit_annotation_limits(self):
        graph = build()
        development = load_benchmark(ROOT / "data/rag_selection_benchmark.json", graph)
        holdout = load_benchmark(ROOT / "data/rag_selection_holdout_2026-12-03.json", graph)
        used = {cid for case in development["cases"] for cid in case["candidate_ids"]}
        positives = {cid for case in holdout["cases"] for cid in case["relevant_ids"]}
        self.assertFalse(used & positives)
        self.assertFalse({c["query"] for c in development["cases"]} & {c["query"] for c in holdout["cases"]})
        self.assertEqual(len(holdout["cases"]), 28)
        self.assertEqual(sum(not c["relevant_ids"] for c in holdout["cases"]), 8)
        self.assertIn("not_independently_human_validated", holdout["annotation_status"])
        self.assertEqual(holdout["pre_registration"]["retrieval"], "lexical")
        self.assertEqual(holdout["pre_registration"]["thresholds"]["min_end_to_end_exact_match"], 0.5)
        self.assertTrue(all(c["annotation_rationale"] and c["annotation_source_sha256"] for c in holdout["cases"]))

    def test_annotation_source_hash_is_verified(self):
        benchmark = self.benchmark()
        benchmark["cases"][0]["annotation_source_sha256"] = {"concept:2": "changed"}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "benchmark.json"
            path.write_text(json.dumps(benchmark))
            with self.assertRaisesRegex(ValueError, "Annotation source text changed"):
                load_benchmark(path, self.graph)

    def test_direct_evaluate_rejects_bad_annotations_and_duplicate_cases_before_model_call(self):
        scenarios = [
            ("duplicate", lambda b: b["cases"].append(dict(b["cases"][0])), "Case IDs must be unique"),
            ("labels", lambda b: b["cases"][0].update(relevant_labels=["Incorrect label"]), "Relevant label drift"),
            ("hash", lambda b: b["cases"][0].update(annotation_source_sha256={"concept:2": "tampered"}),
             "Annotation source text changed"),
            ("unknown", lambda b: b["cases"][0].update(candidate_ids=["concept:999"]), "Duplicate or unknown ID"),
        ]
        for name, tamper, message in scenarios:
            with self.subTest(name=name):
                benchmark = self.benchmark()
                benchmark["registry_policy"] = "require_exact_snapshot"
                benchmark["registry_text_sha256_at_authoring"] = digest(registry_text(self.graph))
                tamper(benchmark)
                with patch("evaluate_selection.retrieve", side_effect=AssertionError("No retrieval before validation")), \
                        patch("evaluate_selection.select_evidence", side_effect=AssertionError("No model before validation")), \
                        self.assertRaisesRegex(ValueError, message):
                    evaluate(self.graph, benchmark, mode="live", retrieval="lexical")

    def test_end_to_end_denominator_includes_positive_empty_retrieval(self):
        cases = self.benchmark()["cases"][:1]
        cases.append(dict(cases[0], id="miss", query="zzzxqv987654"))
        benchmark = self.benchmark(cases)
        report = evaluate(self.graph, benchmark, mode="live", retrieval="lexical",
                          selector=lambda _: '{"concept_ids":["concept:2"]}')
        self.assertEqual(report["selection_quality"]["quality"]["exact_match"], 1)
        self.assertEqual(report["no_context_cases"], 1)
        self.assertEqual(report["end_to_end_quality"]["exact_match"], 0.5)
        self.assertTrue(check_gates(report, min_end_to_end_exact_match=0.75))
        replay = evaluate(self.graph, benchmark, mode="replay", retrieval="lexical", responses=report)
        self.assertEqual(replay["end_to_end_quality"], report["end_to_end_quality"])

    def test_empty_negative_context_is_not_a_model_abstention(self):
        cases = self.benchmark()["cases"][1:]
        cases[0]["query"] = "zzzxqv987654"
        report = evaluate(self.graph, self.benchmark(cases), mode="live", retrieval="lexical",
                          selector=lambda _: self.fail("No context must not call a model"))
        self.assertEqual(report["end_to_end_quality"]["exact_match"], 1)
        self.assertIsNone(report["selection_quality"]["correct_abstention_rate"])
        self.assertEqual(report["status"], "no_model_calls")
        self.assertIsNone(evaluate(self.graph, self.benchmark(cases))["end_to_end_quality"])

    def test_fallback_and_unavailable_never_raise_pipeline_score(self):
        cases = self.benchmark()["cases"][:1]
        cases[0]["candidate_ids"] = ["concept:2", "concept:1"]
        report = evaluate(self.graph, self.benchmark(cases), mode="replay", retrieval="fixture",
                          responses={"positive": {"status": "unavailable"}})
        self.assertEqual(report["returned_evidence_quality"]["exact_match"], 1)
        self.assertEqual(report["end_to_end_quality"]["exact_match"], 0)
        self.assertTrue(check_gates(report, min_end_to_end_exact_match=0.1))

    def test_policy_completion_does_not_rescue_raw_model_quality_or_abstention_gate(self):
        cases = self.benchmark()["cases"][:1]
        report = evaluate(self.graph, self.benchmark(cases), mode="replay", retrieval="fixture",
                          responses={"positive": '{"concept_ids":[]}'})
        case = report["cases"][0]
        self.assertEqual(case["selected_ids"], [])
        self.assertEqual(case["effective_selected_ids"], ["concept:2"])
        self.assertEqual(case["selector_response"]["response"], '{"concept_ids":[]}')
        self.assertEqual(report["selection_quality"]["quality"]["exact_match"], 0)
        self.assertEqual(report["selection_quality"]["false_abstention_rate"], 1)
        self.assertEqual(report["end_to_end_quality"]["exact_match"], 1)
        self.assertEqual(report["pipeline_policy"]["corrected_cases"], 1)
        self.assertEqual(len(check_gates(report, min_exact_match=0.5, max_false_abstention_rate=0.1)), 2)

    def test_policy_unit_refusal_is_not_a_correct_model_abstention(self):
        cases = self.benchmark()["cases"][1:]
        cases[0]["query"] = "Convert Target into SI coulombs."
        report = evaluate(self.graph, self.benchmark(cases), mode="replay", retrieval="fixture",
                          responses={"negative": '{"concept_ids":["concept:2"]}'})
        self.assertEqual(report["selection_quality"]["correct_abstention_rate"], 0)
        self.assertEqual(report["selection_quality"]["quality"]["exact_match"], 0)
        self.assertEqual(report["end_to_end_quality"]["exact_match"], 1)
        self.assertEqual(report["cases"][0]["answer_status"], "policy_abstention")
        self.assertTrue(check_gates(report, min_correct_abstention_rate=0.75))

    def test_raw_and_effective_outputs_replay_separately_and_bind_request_analysis(self):
        benchmark = self.benchmark()
        live = evaluate(self.graph, benchmark, mode="live", retrieval="fixture",
                        selector=lambda _: '{"concept_ids":[]}')
        replay = evaluate(self.graph, benchmark, mode="replay", retrieval="fixture", responses=live)
        self.assertEqual(replay["pipeline_policy"], live["pipeline_policy"])
        self.assertEqual(replay["end_to_end_quality"], live["end_to_end_quality"])
        self.assertEqual(replay["replay_source_implementation_sha256"], live["implementation_sha256"])
        for original, reproduced in zip(live["cases"], replay["cases"]):
            for key in ("selection_scores", "selected_ids", "effective_selected_ids", "selection_policy"):
                self.assertEqual(original[key], reproduced[key])
        live["cases"][0]["selector_request_analysis_sha256"] = "tampered"
        with self.assertRaisesRegex(ValueError, "Replay request analysis differs"):
            evaluate(self.graph, benchmark, mode="replay", retrieval="fixture", responses=live)

    def test_request_analysis_digest_binds_actual_http_input_and_keeps_full_policy_audit(self):
        import io
        from unittest.mock import MagicMock
        cases = [{"id": "missing_page", "query": "Give the exact printed page number for Target.",
                  "relevant_ids": [], "candidate_ids": ["concept:2", "concept:1", "concept:3"]}]
        raw = '{"concept_ids":["concept:2"]}'
        response = MagicMock()
        response.__enter__.return_value = io.StringIO(json.dumps({
            "choices": [{"message": {"content": raw}}]}))
        with patch.dict("os.environ", {"KEUM_LLM_BASE_URL": "http://localhost:11434/v1",
                                       "KEUM_LLM_MODEL": "test", "KEUM_LLM_RETRIES": "0"}), \
             patch("knowledge_platform.urllib.request.urlopen", return_value=response) as call:
            report = evaluate(self.graph, self.benchmark(cases), mode="live", retrieval="fixture")
        call.assert_called_once()
        transmitted = json.loads(call.call_args.args[0].data)
        actual_analysis = json.loads(transmitted["messages"][1]["content"])["request_analysis"]
        row = report["cases"][0]
        self.assertEqual(row["selector_request_analysis_sha256"], digest(actual_analysis))
        self.assertNotIn("record_field_support", actual_analysis)
        self.assertIn("record_field_support", row["selection_policy"]["contract"])
        self.assertNotEqual(digest(row["selection_policy"]["contract"]), digest(actual_analysis))
        self.assertEqual(row["selector_response"]["response"], raw)
        self.assertEqual(row["selected_ids"], ["concept:2"])
        self.assertEqual(row["effective_selected_ids"], [])

    def test_replay_rejects_retrieval_algorithm_drift_without_text_changes(self):
        benchmark = self.benchmark()
        report = evaluate(self.graph, benchmark, mode="live", retrieval="lexical",
                          selector=lambda _: '{"concept_ids":[]}')
        with patch("evaluate_selection.retrieve", return_value={"results": [], "query": "Target"}):
            with self.assertRaisesRegex(ValueError, "Replay retrieval/visible context differs"):
                evaluate(self.graph, benchmark, mode="replay", retrieval="lexical", responses=report)

    def test_live_and_replay_bind_captured_model_digest(self):
        metadata = {"models": [{"name": "test:3b", "digest": "sha256:test-digest"}]}
        with patch.dict("os.environ", {"KEUM_LLM_MODEL": "test:3b"}):
            live = evaluate(self.graph, self.benchmark(), mode="live", retrieval="fixture",
                            selector=lambda _: '{"concept_ids":[]}', model_metadata=metadata)
        self.assertEqual(live["model_identity"]["digest"], "sha256:test-digest")
        self.assertEqual(live["model_identity"]["metadata_sha256"], digest(metadata))
        replay = evaluate(self.graph, self.benchmark(), mode="replay", retrieval="fixture", responses=live)
        self.assertEqual(replay["model_identity"], live["model_identity"])
        with self.assertRaisesRegex(ValueError, "one digest"):
            model_identity(metadata, "other:3b")
        with self.assertRaisesRegex(ValueError, "one digest"):
            model_identity({"models": metadata["models"] * 2}, "test:3b")

    def test_preregistered_gates_reject_changed_threshold_or_subset(self):
        import contextlib
        import io
        from evaluate_selection import main
        benchmark = self.benchmark()
        benchmark["pre_registration"] = {"retrieval": "lexical", "k": 8, "thresholds": {
            "min_exact_match": 0.5, "max_invalid_rate": 0.1, "max_fallback_rate": 0.1,
            "max_unavailable_rate": 0.1, "min_correct_abstention_rate": 0.75,
            "max_false_abstention_rate": 0.1, "min_end_to_end_exact_match": 0.5}}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "benchmark.json"
            path.write_text(json.dumps(benchmark))
            for overrides in (["--min-exact-match", "0.1"], ["--limit", "1"],
                              ["--retrieval", "fixture"], ["--suite", "ci"], ["--k", "3"]):
                with self.subTest(overrides=overrides), patch("evaluate_selection.build", return_value=self.graph), \
                        patch("evaluate_selection.select_evidence", side_effect=AssertionError("No model call before validation")), \
                        contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as caught:
                    main(["--benchmark", str(path), "--mode", "live", "--preregistered-gates", *overrides])
                self.assertEqual(caught.exception.code, 2)

    def test_holdout_lexical_report_replays_every_pipeline_case(self):
        graph = build()
        benchmark = load_benchmark(ROOT / "data/rag_selection_holdout_2026-12-03.json", graph)
        # A deterministic stub checks capture/replay plumbing, not model quality.
        live = evaluate(graph, benchmark, mode="live", retrieval="lexical",
                        selector=lambda _: '{"concept_ids":[]}')
        replay = evaluate(graph, benchmark, mode="replay", retrieval="lexical", responses=live)
        self.assertEqual(live["case_count"], 28)
        self.assertEqual(live["retrieval"], replay["retrieval"])
        self.assertEqual(live["end_to_end_quality"], replay["end_to_end_quality"])
        self.assertEqual(live["selection_status_counts"], replay["selection_status_counts"])
