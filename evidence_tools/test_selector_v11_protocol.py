"""Protect blinded labels, unchanged controls, and complete repeat accounting."""
import copy
import json
from pathlib import Path
import tempfile
import unittest

from evidence_tools.selector_transition import canonical_sha
from evidence_tools.selector_v11_protocol import (
    GATES, holdout_eligibility, make_plan, prepare_review, validate_attempts, validate_reviews, validate_run_report, write_new,
)
from evidence_tools.test_selector_transition import case
from knowledge_service.runtime_state import audit_ollama_runtime_evidence
from knowledge_service.test_runtime_state import write_runtime_evidence


REGISTRY = [{"id": "a", "label": "Amber", "description": "An amber sketch."},
            {"id": "b", "label": "Beryl", "description": "A beryl sketch."}]


def review_material(priority=False):
    cid = "isolated-20261206-019" if priority else "one"
    benchmark = {"schema": "keum.rag_selection_benchmark.v1",
                 "registry_text_sha256_at_authoring": canonical_sha(REGISTRY),
                 "cases": [{"id": cid, "query": "Quote Amber.", "language": "en", "kind": "single",
                            "candidate_ids": ["b", "a"], "relevant_ids": ["a"],
                            "annotation_rationale": "Secret proposed gold rationale.", "prediction": ["b"]}]}
    return prepare_review(benchmark, REGISTRY)


def completed_review(blank, identity="reviewer-a", ids=None, human=True):
    result = copy.deepcopy(blank)
    result["reviewer"] = {"id": identity, "actor_kind": "human" if human else "ai",
                          "independent_of_authoring_and_implementation": True,
                          "predictions_seen": False, "proposed_gold_seen": False, "other_review_seen": False}
    result["completed_at"] = "2026-12-09T00:00:00+00:00"
    for row in result["cases"]:
        row.update(decision="label", relevant_ids=["a"] if ids is None else ids,
                   scope_interpretation="The named entry is the subject.", rationale="The registry directly defines the requested subject.")
        row["evidence"] = [{"id": cid, "excerpt": next(n["description"] for n in REGISTRY if n["id"] == cid)} for cid in row["relevant_ids"]]
    return result


def reports():
    metadata = {"models": [{"name": "synthetic", "digest": "d" * 64}]}
    before = {"schema": "keum.rag_selection_evaluation.v1", "mode": "live", "status": "evaluated",
              "model_execution": "configured_endpoint", "cases": [case("positive"), case("negative", expected=[], selected=[])],
              "case_count": 2, "benchmark_sha256": "benchmark", "registry_text_sha256": "registry",
              "retrieval_mode": "lexical", "k": 8, "retrieval_configuration": {"version": "synthetic"},
              "context_configuration": {"max_description_characters": 1200}, "evaluation_timeout_seconds": 1800,
              "configured_gates": {key: None for key in GATES}, "input_files_sha256": {"catalog": "catalog"},
              "benchmark_file_sha256": "file", "implementation_sha256": {"selector.py": "old"},
              "pipeline_policy": {"version": "v10"}, "gates_passed": True,
              "model_identity": {"name": "synthetic", "digest": "d" * 64, "metadata_sha256": canonical_sha(metadata)},
              "model_configuration": {"temperature": 0, "max_tokens": 96, "response_format": "json_schema",
                                      "request_timeout_seconds": 60, "retries": 0, "selection_policy_version": "v10"}}
    before["configured_gates"].update(min_exact_match=.75, min_end_to_end_exact_match=.85,
                                      min_correct_abstention_rate=.85, max_false_abstention_rate=.1)
    after = copy.deepcopy(before)
    after.update(mode="offline", implementation_sha256={"selector.py": "new"}, pipeline_policy={"version": "v11"})
    for row in after["cases"]:
        row["selector_request_analysis_sha256"] = "new-hints"
    after["model_configuration"]["selection_policy_version"] = "v11"
    return before, after, metadata


def experiment():
    before, after, metadata = reports()
    plan = make_plan({"suite": before}, {"suite": after}, repeats=2)
    plan["created_at"] = "2026-12-08T00:00:00+00:00"
    return plan, before, after, metadata


class GoldReviewTests(unittest.TestCase):
    def test_packet_hides_all_annotation_and_prediction_hints(self):
        packet, binding, blank = review_material()
        text = json.dumps(packet)
        for forbidden in ('"relevant_ids"', '"candidate_ids"', '"kind"', '"rationale"', '"prediction"', '"original_gold"', "Secret"):
            self.assertNotIn(forbidden, text)
        self.assertIn("original_gold", binding)
        self.assertIsNone(blank["cases"][0]["relevant_ids"])

    def test_blank_or_missing_reviews_never_certify_gold(self):
        packet, binding, blank = review_material()
        with self.assertRaises(ValueError):
            validate_reviews(packet, binding, [blank, blank])
        with self.assertRaisesRegex(ValueError, "Exactly two"):
            validate_reviews(packet, binding, [])

    def test_identical_reviewer_or_seen_predictions_rejected(self):
        packet, binding, blank = review_material()
        left, right = completed_review(blank), completed_review(blank)
        with self.assertRaisesRegex(ValueError, "distinct"):
            validate_reviews(packet, binding, [left, right])
        right["reviewer"]["id"] = "second"
        right["reviewer"]["predictions_seen"] = True
        with self.assertRaisesRegex(ValueError, "not blinded"):
            validate_reviews(packet, binding, [left, right])

    def test_two_ai_reviews_never_claim_human_validation(self):
        packet, binding, blank = review_material()
        result = validate_reviews(packet, binding, [completed_review(blank, "a", human=False), completed_review(blank, "b", human=False)])
        self.assertEqual(result["status"], "completed_ai_assisted")
        self.assertFalse(result["independent_human_validation"])

    def test_complete_human_attestations_have_limited_scope(self):
        packet, binding, blank = review_material()
        result = validate_reviews(packet, binding, [completed_review(blank, "a"), completed_review(blank, "b")])
        self.assertTrue(result["independent_human_validation"])
        self.assertEqual(result["identity_verification"], "attested_not_authenticated")
        self.assertFalse(result["scientific_validation"])
        self.assertFalse(result["historical_gold_changed"])

    def test_published_draft_is_blocked_before_confirmatory_use(self):
        with self.assertRaisesRegex(ValueError, "Draft holdout"):
            holdout_eligibility({"evaluation_status": "blocked_pending_independent_gold_review_and_implementation_freeze"}, {}, {}, {})

    def test_eligible_first_use_never_establishes_blind_authorship(self):
        packet, binding, blank = review_material()
        result = validate_reviews(packet, binding, [completed_review(blank, "a"), completed_review(blank, "b")])
        files = {"selector.py": "a" * 64}
        freeze = {"schema": "keum.rag_implementation_freeze.v1", "implementation_files_sha256": files,
                  "implementation_digest_sha256": canonical_sha(files)}
        benchmark = {"evaluation_status": "reviewed_frozen_for_first_use",
                     "annotation_status": "independently_human_reviewed_registry_relevance", "independent_human_validation": True,
                     "registry_text_sha256_at_authoring": canonical_sha(REGISTRY), "registry_policy": "require_exact_snapshot",
                     "cases": [{"id": "one", "query": "Quote Amber.", "language": "en", "relevant_ids": ["a"], "gold_review": {"status": "reviewed"}}],
                     "gold_review_result_sha256": canonical_sha(result), "gold_review_source_benchmark_sha256": binding["benchmark_sha256"],
                     "pre_registration": {"implementation_digest_sha256": canonical_sha(files)}}
        exposure = {"schema": "keum.selector-holdout-exposure.v1", "benchmark_sha256": canonical_sha(benchmark),
                    "prior_evaluation_count": 0, "selector_outputs_seen": False, "retrieval_outputs_seen": False}
        self.assertFalse(holdout_eligibility(benchmark, result, freeze, exposure)["independent_holdout"])
        benchmark["cases"][0]["gold_review"]["status"] = "pending"
        with self.assertRaisesRegex(ValueError, "completed gold"):
            holdout_eligibility(benchmark, result, freeze, exposure)
        benchmark["cases"][0]["gold_review"]["status"] = "reviewed"
        exposure["prior_evaluation_count"] = 1
        with self.assertRaisesRegex(ValueError, "First-use"):
            holdout_eligibility(benchmark, result, freeze, exposure)
        exposure["prior_evaluation_count"] = 0
        result["independent_human_validation"] = False
        with self.assertRaisesRegex(ValueError, "human"):
            holdout_eligibility(benchmark, result, freeze, exposure)

    def test_reviewed_successor_cannot_change_questions_registry_or_pairing(self):
        packet, binding, blank = review_material()
        result = validate_reviews(packet, binding, [completed_review(blank, "a"), completed_review(blank, "b")])
        files = {"selector.py": "a" * 64}
        freeze = {"schema": "keum.rag_implementation_freeze.v1", "implementation_files_sha256": files,
                  "implementation_digest_sha256": canonical_sha(files)}
        benchmark = {"evaluation_status": "reviewed_frozen_for_first_use",
                     "annotation_status": "independently_human_reviewed_registry_relevance", "independent_human_validation": True,
                     "registry_text_sha256_at_authoring": canonical_sha(REGISTRY), "registry_policy": "require_exact_snapshot",
                     "cases": [{"id": "one", "query": "Quote Amber.", "language": "en", "relevant_ids": ["a"], "gold_review": {"status": "reviewed"}}],
                     "gold_review_result_sha256": canonical_sha(result), "gold_review_source_benchmark_sha256": binding["benchmark_sha256"],
                     "pre_registration": {"implementation_digest_sha256": canonical_sha(files)}}
        exposure = {"schema": "keum.selector-holdout-exposure.v1", "prior_evaluation_count": 0,
                    "selector_outputs_seen": False, "retrieval_outputs_seen": False}
        for field, value in (("query", "Quote Beryl."), ("language", "ru"), ("pair_id", "silently-regrouped")):
            changed = copy.deepcopy(benchmark)
            changed["cases"][0][field] = value
            exposure["benchmark_sha256"] = canonical_sha(changed)
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "new review packet"):
                holdout_eligibility(changed, result, freeze, exposure)
        for field, value in (("registry_text_sha256_at_authoring", "changed"), ("registry_policy", "allow_drift")):
            changed = copy.deepcopy(benchmark)
            changed[field] = value
            exposure["benchmark_sha256"] = canonical_sha(changed)
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "registry snapshot"):
                holdout_eligibility(changed, result, freeze, exposure)

    def test_priority_scope_requires_third_review_even_after_agreement(self):
        packet, binding, blank = review_material(priority=True)
        result = validate_reviews(packet, binding, [completed_review(blank, "a"), completed_review(blank, "b")])
        self.assertEqual(result["status"], "blocked_unresolved")
        self.assertEqual(result["pending_case_ids"], ["isolated-20261206-019"])

    def test_disagreement_preserved_until_bound_adjudication(self):
        packet, binding, blank = review_material()
        reviews = [completed_review(blank, "a"), completed_review(blank, "b", ids=["b"])]
        self.assertEqual(validate_reviews(packet, binding, reviews)["status"], "blocked_unresolved")
        adjudication = completed_review(blank, "third", ids=["b"])
        adjudication.update(schema="keum.selector-gold-adjudication.v1", review_sha256=[canonical_sha(r) for r in reviews])
        result = validate_reviews(packet, binding, reviews, adjudication)
        self.assertEqual(result["changed_gold_case_ids"], ["one"])
        self.assertEqual(binding["original_gold"]["one"], ["a"])
        self.assertFalse(result["historical_gold_changed"])

    def test_adjudicator_cannot_be_a_reviewer_or_change_review_binding(self):
        packet, binding, blank = review_material(priority=True)
        reviews = [completed_review(blank, "a"), completed_review(blank, "b")]
        adjudication = completed_review(blank, "a")
        adjudication.update(schema="keum.selector-gold-adjudication.v1", review_sha256=[canonical_sha(r) for r in reviews])
        with self.assertRaisesRegex(ValueError, "third"):
            validate_reviews(packet, binding, reviews, adjudication)
        adjudication["reviewer"]["id"] = "third"
        adjudication["review_sha256"][0] = "changed"
        with self.assertRaisesRegex(ValueError, "both original"):
            validate_reviews(packet, binding, reviews, adjudication)

    def test_invented_excerpt_or_packet_drift_rejected(self):
        packet, binding, blank = review_material()
        reviews = [completed_review(blank, "a"), completed_review(blank, "b")]
        reviews[0]["cases"][0]["evidence"][0]["excerpt"] = "Invented scientific support"
        with self.assertRaisesRegex(ValueError, "literal"):
            validate_reviews(packet, binding, reviews)
        packet["cases"][0]["query"] = "New wording"
        with self.assertRaisesRegex(ValueError, "changed"):
            validate_reviews(packet, binding, reviews)


class RepeatedExperimentTests(unittest.TestCase):
    def test_balanced_deterministic_order_never_claims_model_seed(self):
        plan, before, after, _ = experiment()
        same = make_plan({"suite": before}, {"suite": after}, repeats=2)
        self.assertEqual(plan["schedule"], same["schedule"])
        self.assertEqual(len(plan["schedule"]), 4)
        self.assertEqual({plan["schedule"][0]["arm"], plan["schedule"][2]["arm"]}, {"baseline", "candidate"})
        self.assertIn("not_supported", plan["model_seed_control"])
        with self.assertRaisesRegex(ValueError, "even"):
            make_plan({"suite": before}, {"suite": after}, repeats=3)

    def test_changed_gold_context_gates_and_order_rejected_before_run(self):
        before, after, _ = reports()
        for field in ("expected_ids", "query", "selector_context_sha256", "visible_ids"):
            changed = copy.deepcopy(after)
            changed["cases"][0][field] = ["b"] if field.endswith("ids") else "changed"
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "changed question"):
                make_plan({"s": before}, {"s": changed}, repeats=2)
        changed = copy.deepcopy(after)
        changed["configured_gates"]["min_exact_match"] = .1
        with self.assertRaisesRegex(ValueError, "contract differs"):
            make_plan({"s": before}, {"s": changed}, repeats=2)
        changed = copy.deepcopy(after)
        changed["cases"].reverse()
        with self.assertRaisesRegex(ValueError, "order/cohort"):
            make_plan({"s": before}, {"s": changed}, repeats=2)

    def test_new_live_candidate_cannot_be_called_preregistration(self):
        before, after, _ = reports()
        after["mode"] = "live"
        with self.assertRaisesRegex(ValueError, "no-inference"):
            make_plan({"s": before}, {"s": after}, repeats=2)

    def test_automatic_retries_are_rejected(self):
        before, after, _ = reports()
        before["model_configuration"]["retries"] = 1
        with self.assertRaisesRegex(ValueError, "zero automatic"):
            make_plan({"s": before}, {"s": after}, repeats=2)

    def test_raw_and_pipeline_recount_remain_separate(self):
        plan, before, _, _ = experiment()
        row = before["cases"][0]
        row.update(selected_ids=["b"], selector_response={"status": "response", "response": '{"concept_ids":["b"]}'},
                   selection_scores={"exact_match": 0.0})
        before["gates_passed"] = False
        result = validate_run_report(before, plan["suites"]["suite"], "baseline")
        self.assertEqual(result["raw_exact"], 1)
        self.assertEqual(result["pipeline_exact"], 2)
        self.assertFalse(result["gates_passed"])

    def test_unregistered_source_model_hints_or_forged_gates_rejected(self):
        plan, before, _, _ = experiment()
        for mutation in (lambda r: r["implementation_sha256"].update({"selector.py": "changed"}),
                         lambda r: r["model_identity"].update(digest="f" * 64),
                         lambda r: r["cases"][0].update(selector_request_analysis_sha256="changed"),
                         lambda r: r.update(gates_passed=False)):
            changed = copy.deepcopy(before)
            mutation(changed)
            with self.assertRaises(ValueError):
                validate_run_report(changed, plan["suites"]["suite"], "baseline")

    def test_denominator_tampering_and_unexplained_no_call_rejected(self):
        plan, before, _, _ = experiment()
        changed = copy.deepcopy(before)
        changed["cases"][0]["selection_attempted"] = False
        with self.assertRaisesRegex(ValueError, "attempt flag"):
            validate_run_report(changed, plan["suites"]["suite"], "baseline")
        row = changed["cases"][0]
        row.update(selection_status="not_attempted", selected_ids=[], effective_selected_ids=[], selection_scores=None,
                   selector_response={"status": "not_attempted"}, end_to_end_scores={"exact_match": 0.0})
        with self.assertRaisesRegex(ValueError, "Unexplained"):
            validate_run_report(changed, plan["suites"]["suite"], "baseline")

    def test_unavailable_and_empty_context_budget_failure_never_get_raw_credit(self):
        from evidence_tools.selector_v11_protocol import _case_counts
        for status, called, visible in (("unavailable", True, ["a"]), ("budget_exhausted", False, [])):
            row = case(expected=[], selected=[], effective=[], called=called)
            row.update(selection_status=status, selection_attempted=called, visible_ids=visible,
                       selector_response={"status": status}, selection_scores=None,
                       end_to_end_scores={"exact_match": 0.0}, answer_status="insufficient_evidence")
            counts = _case_counts(row)
            self.assertEqual(counts["raw_completed"], 0)
            self.assertEqual(counts["pipeline_exact"], 0)
            row["selection_attempted"] = not called
            with self.assertRaisesRegex(ValueError, "attempt flag"):
                _case_counts(row)

    def test_tampered_plan_cannot_drop_an_arm(self):
        plan, _, _, _ = experiment()
        plan["schedule"].pop()
        ledger = {"schema": "keum.selector-repeat-ledger.v1", "plan_sha256": canonical_sha(plan), "attempts": plan["schedule"]}
        with self.assertRaisesRegex(ValueError, "counterbalanced"):
            validate_attempts(plan, ledger, ".")

    def test_missing_duplicate_or_reordered_attempts_fail_closed(self):
        plan, _, _, _ = experiment()
        for rows in ([], plan["schedule"][:-1], list(reversed(plan["schedule"])), plan["schedule"] + plan["schedule"][:1]):
            ledger = {"schema": "keum.selector-repeat-ledger.v1", "plan_sha256": canonical_sha(plan), "attempts": rows}
            with self.assertRaisesRegex(ValueError, "Every registered"):
                validate_attempts(plan, ledger, ".")

    def test_failed_attempts_stay_in_pipeline_denominator(self):
        plan, _, _, _ = experiment()
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "run.log").write_text("Synthetic test failure")
            log = {"path": "run.log", "sha256": __import__("hashlib").sha256((root / "run.log").read_bytes()).hexdigest()}
            attempts = []
            for i, slot in enumerate(plan["schedule"]):
                attempts.append({**slot, "status": "failed", "failure_reason": "synthetic endpoint unavailable",
                                 "started_at": f"2026-12-08T0{i + 1}:00:00+00:00", "finished_at": f"2026-12-08T0{i + 1}:01:00+00:00",
                                 "report": None, "log": log})
            result = validate_attempts(plan, {"schema": "keum.selector-repeat-ledger.v1", "plan_sha256": canonical_sha(plan), "attempts": attempts}, root)
            self.assertEqual(result["totals"]["candidate"]["case_count"], 4)
            self.assertEqual(result["totals"]["candidate"]["pipeline_exact"], 0)
            self.assertEqual(result["totals"]["candidate"]["raw_completed"], 0)
            self.assertFalse(result["totals"]["candidate"]["all_original_gates_passed"])

    def test_complete_live_schedule_checks_artifacts_and_runtime(self):
        plan, before, after, metadata = experiment()
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            runtime = write_runtime_evidence(root / "runtime")
            runtime_sha = audit_ollama_runtime_evidence(runtime)["files_sha256"]
            def bound(name, value):
                write_new(root / name, value)
                from evidence_tools.bundle import sha
                return {"path": name, "sha256": sha((root / name).read_bytes())}
            meta = bound("metadata.json", metadata)
            log = bound("run.log", {"synthetic_test": True})
            attempts = []
            for i, slot in enumerate(plan["schedule"]):
                report = copy.deepcopy(before if slot["arm"] == "baseline" else after)
                report.update(mode="live", model_metadata_file_sha256=meta["sha256"], generated_at=f"2026-12-08T0{i + 1}:00:30+00:00")
                spec = bound(f"report-{i}.json", report)
                attempts.append({**slot, "status": "completed", "started_at": f"2026-12-08T0{i + 1}:00:00+00:00",
                                 "finished_at": f"2026-12-08T0{i + 1}:01:00+00:00", "report": spec, "log": log,
                                 "model_metadata": meta, "runtime_directory": "runtime", "runtime_files_sha256": runtime_sha,
                                 "host_fingerprint": "synthetic-test-host"})
            ledger = {"schema": "keum.selector-repeat-ledger.v1", "plan_sha256": canonical_sha(plan), "attempts": attempts}
            result = validate_attempts(plan, ledger, root)
            self.assertEqual(result["totals"]["candidate"]["pipeline_exact"], 4)
            self.assertTrue(result["totals"]["candidate"]["all_original_gates_passed"])
            attempts[-1]["host_fingerprint"] = "different-host"
            with self.assertRaisesRegex(ValueError, "changed host"):
                validate_attempts(plan, ledger, root)
            attempts[-1]["host_fingerprint"] = "synthetic-test-host"
            old_end = attempts[-1]["finished_at"]
            attempts[-1]["finished_at"] = attempts[-1]["started_at"]
            with self.assertRaisesRegex(ValueError, "timestamp lies outside"):
                validate_attempts(plan, ledger, root)
            attempts[-1]["finished_at"] = old_end
            (root / "report-0.json").write_text("{}")
            with self.assertRaisesRegex(ValueError, "bytes changed"):
                validate_attempts(plan, ledger, root)

    def test_historical_files_cannot_be_overwritten(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "result.json"
            write_new(path, {"old": True})
            with self.assertRaises(FileExistsError):
                write_new(path, {"new": True})
            self.assertEqual(json.loads(path.read_text()), {"old": True})


if __name__ == "__main__":
    unittest.main()
