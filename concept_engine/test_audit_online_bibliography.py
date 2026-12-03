import copy
import unittest

from concept_engine.audit_online_bibliography import audit, TOPICS


class OnlineAuditTests(unittest.TestCase):
    def setUp(self):
        self.refs = {"count": 1, "records": [{"id": "R", "title": "Paper", "author": "A. Author", "year": "2005", "url": "https://doi.org/10.1234/one", "verification": "editor-reviewed-metadata"}]}
        calls = sum(len(queries) for queries in TOPICS.values())
        self.discovery = {"schema": "keum.discovery.v2", "mode": "online", "candidate_count": 0, "candidates": [], "errors": [], "request_summary": {"provider_calls": {"openalex": calls, "crossref": calls}, "provider_returned_rows": {"openalex": 0, "crossref": 0}, "failed_calls": 0}}
        original = {key: self.refs["records"][0].get(key) for key in ("author", "title", "year", "url", "verification")}
        self.reconciliation = {"mode": "online", "records": [{"reference_id": "R", "original": original, "decision": "high_confidence_candidate_not_verified", "candidates": [{"title": "Paper", "match": {"score": 1.0, "title_similarity": 1.0}}]}]}
        self.csl = [{"id": "R", "DOI": "10.1234/one"}]

    def run_audit(self):
        return audit(self.refs, self.discovery, self.reconciliation, self.csl)

    def test_counts_are_separate_and_inputs_not_promoted(self):
        before = copy.deepcopy(self.refs)
        report = self.run_audit()
        self.assertEqual(report["problems"], [])
        self.assertEqual(report["canonical_unique_dois"], 1)
        self.assertIsNone(report["verified_independent_work_count"])
        self.assertEqual(self.refs, before)

    def test_url_only_doi_missing_from_csl_is_a_failure(self):
        self.csl = [{"id": "R"}]
        self.assertIn("citation_export_doi_mismatch:R", self.run_audit()["problems"])

    def test_nested_api_error_cannot_hide_behind_top_candidate(self):
        self.reconciliation["records"][0]["candidates"] = [{"title": "Paper"}, {"error": "HTTP Error 429"}]
        self.assertIn("reconciliation_provider_errors", self.run_audit()["problems"])
        self.discovery["errors"] = [{"error_type": "timeout"}]
        self.assertEqual(self.run_audit()["provider_errors"], {"discovery": 1, "reconciliation": 1})

    def test_partial_run_and_false_summary_fail(self):
        self.discovery["candidate_count"] = 100
        self.reconciliation["records"][0]["decision"] = "not_queried_limit"
        problems = self.run_audit()["problems"]
        self.assertIn("discovery_candidate_count_mismatch", problems)
        self.assertIn("reconciliation_incomplete", problems)

    def test_missing_canonical_coverage_fails(self):
        self.reconciliation["records"] = []
        self.assertIn("reconciliation_missing_or_duplicate_references", self.run_audit()["problems"])

    def test_request_telemetry_cannot_claim_success_without_all_queries(self):
        self.discovery["request_summary"]["provider_calls"] = {}
        self.discovery["request_summary"]["failed_calls"] = 1
        problems = self.run_audit()["problems"]
        self.assertIn("discovery_incomplete_provider_calls", problems)
        self.assertIn("discovery_failed_call_count_mismatch", problems)

    def test_legacy_or_unknown_decision_is_not_success(self):
        for decision in ("no_candidate_or_lookup_failed", "unrecognized_or_missing_result", None):
            with self.subTest(decision=decision):
                self.reconciliation["records"][0]["decision"] = decision
                self.assertIn("reconciliation_unknown_or_unresolved_decision", self.run_audit()["problems"])

    def test_stale_reconciliation_and_empty_match_are_rejected(self):
        self.reconciliation["records"][0]["original"]["title"] = "Another paper"
        self.reconciliation["records"][0]["candidates"] = []
        problems = self.run_audit()["problems"]
        self.assertIn("reconciliation_stale_original_metadata:R", problems)
        self.assertIn("reconciliation_match_decision_without_candidate:R", problems)

    def test_mixed_malformed_decisions_produce_a_blocked_report(self):
        for value in (None, {}, []):
            with self.subTest(value=value):
                original = copy.deepcopy(self.reconciliation["records"][0])
                self.reconciliation["records"] = [original, {**original, "reference_id": "unexpected", "decision": value}]
                report = self.run_audit()
                self.assertEqual(report["status"], "blocked_or_incomplete")
                self.assertIn("reconciliation_unknown_or_unresolved_decision", report["problems"])


if __name__ == "__main__":
    unittest.main()
