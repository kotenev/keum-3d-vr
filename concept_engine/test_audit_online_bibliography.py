import copy
import unittest

from concept_engine.audit_online_bibliography import audit, audit_metadata_conflicts, TOPICS
from concept_engine.metadata_conflicts import digest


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

    def conflict_report(self):
        return {
            "schema": "keum.bibliography.metadata-conflicts.v1",
            "references_input": {"sha256": "a" * 64, "record_count": 1},
            "discovery_input": {"sha256": "b" * 64},
            "resolution_registry": {"mode": "checked", "sha256": "d" * 64},
            "findings": [{"conflict_id": "C1", "status": "unresolved", "classification": "conflict"}],
            "resolution_audit": [], "input_errors": [],
            "summary": {"findings": 1, "statuses": {"unresolved": 1}, "unresolved_findings": 1,
                        "unresolved_contradictions": 1, "stale_resolutions": 0, "input_errors": 0,
                        "canonical_records_changed": 0, "claims_promoted": 0},
        }

    def check_conflicts(self, value, expected_resolution_ids=()):
        return audit_metadata_conflicts(value, references_sha256="a" * 64,
                                       discovery_sha256="b" * 64,
                                       resolution_registry_sha256="d" * 64,
                                       expected_resolution_ids=expected_resolution_ids, record_count=1)

    def test_unresolved_metadata_is_an_editorial_queue_not_an_api_failure(self):
        report, problems = self.check_conflicts(self.conflict_report())
        self.assertEqual(problems, [])
        self.assertEqual(report["unresolved_contradictions"], 1)
        self.assertFalse(report["unresolved_findings_are_provider_errors"])

    def test_conflict_report_from_another_run_or_catalog_cannot_pass(self):
        value = self.conflict_report()
        value["references_input"]["record_count"] = 2
        value["discovery_input"]["sha256"] = "c" * 64
        _, problems = self.check_conflicts(value)
        self.assertIn("metadata_conflict_reference_binding_mismatch", problems)
        self.assertIn("metadata_conflict_discovery_binding_mismatch", problems)

    def test_false_conflict_summary_and_hidden_stale_decision_fail(self):
        value = self.conflict_report()
        value["summary"]["unresolved_findings"] = 0
        value["resolution_audit"].append({"conflict_id": "C1", "status": "stale"})
        _, problems = self.check_conflicts(value)
        self.assertIn("metadata_conflict_summary_count_mismatch", problems)
        self.assertIn("metadata_conflict_stale_resolutions", problems)

    def test_resolved_finding_requires_matching_audit_and_verified_detail(self):
        value = self.conflict_report()
        value["findings"][0]["status"] = "resolved"
        value["summary"].update(statuses={"resolved": 1}, unresolved_findings=0,
                                unresolved_contradictions=0)
        _, problems = self.check_conflicts(value)
        self.assertIn("metadata_conflict_missing_or_inconsistent_resolution", problems)
        value["resolution_audit"] = [{"conflict_id": "C1", "status": "resolved"}]
        _, problems = self.check_conflicts(value)
        self.assertIn("metadata_conflict_missing_or_inconsistent_resolution", problems)
        value["findings"][0]["resolution"] = {"status": "verified"}
        report, problems = self.check_conflicts(value, expected_resolution_ids=("C1",))
        self.assertEqual(problems, [])
        self.assertEqual(report["status"], "checked_editorial_queue")

    def test_resolution_status_ids_and_presence_are_checked(self):
        cases = [
            ([{"conflict_id": "C1", "status": "pending_or_failed"}],
             "metadata_conflict_unknown_resolution_status"),
            ([{"conflict_id": "C2", "status": "resolved"}],
             "metadata_conflict_resolution_finding_mismatch"),
            ([{"conflict_id": "C1", "status": "not_observed_in_this_input"}],
             "metadata_conflict_resolution_finding_mismatch"),
            ([{"conflict_id": "C2", "status": "not_observed_in_this_input"}] * 2,
             "metadata_conflict_duplicate_resolution_id"),
        ]
        for rows, expected in cases:
            with self.subTest(rows=rows):
                value = self.conflict_report()
                value["resolution_audit"] = rows
                _, problems = self.check_conflicts(value)
                self.assertIn(expected, problems)

    def test_malformed_conflict_reports_remain_blocked(self):
        for value in (None, [], {"schema": "unknown"}):
            report, problems = self.check_conflicts(value)
            self.assertEqual(report["status"], "blocked_or_incomplete")
            self.assertTrue(problems)
        value = self.conflict_report()
        value["resolution_audit"] = [{"conflict_id": [], "status": "stale"}]
        report, problems = self.check_conflicts(value)
        self.assertEqual(report["status"], "blocked_or_incomplete")
        self.assertIn("metadata_conflict_report_malformed", problems)

    def test_missing_disabled_or_stale_resolution_registry_cannot_pass(self):
        for binding in (None, {"mode": "disabled_explicitly"},
                        {"mode": "checked", "sha256": "e" * 64}):
            with self.subTest(binding=binding):
                value = self.conflict_report()
                value["resolution_registry"] = binding
                _, problems = self.check_conflicts(value)
                self.assertIn("metadata_conflict_resolution_registry_binding_mismatch", problems)

    def test_every_registry_decision_requires_an_audit_row_even_when_unobserved(self):
        value = self.conflict_report()
        value["resolution_audit"] = [{"conflict_id": "C2", "status": "not_observed_in_this_input"}]
        _, problems = self.check_conflicts(value, expected_resolution_ids=("C2", "C3"))
        self.assertIn("metadata_conflict_resolution_audit_coverage_mismatch", problems)
        value["resolution_audit"].append({"conflict_id": "C3", "status": "not_observed_in_this_input"})
        report, problems = self.check_conflicts(value, expected_resolution_ids=("C2", "C3"))
        self.assertEqual(problems, [])
        self.assertEqual(report["status"], "checked_editorial_queue")



    def test_additional_registry_requires_exact_binding_and_complete_union(self):
        value = self.conflict_report()
        binding = {"path": "data/followup.json", "sha256": "e" * 64}
        value["additional_resolution_registries"] = [binding]
        value["resolution_audit"] = [
            {"conflict_id": "BASE", "status": "not_observed_in_this_input"},
            {"conflict_id": "EXTRA", "status": "not_observed_in_this_input"},
        ]
        def check(ids, bindings):
            return audit_metadata_conflicts(
                value, references_sha256="a" * 64, discovery_sha256="b" * 64,
                resolution_registry_sha256="d" * 64, expected_resolution_ids=ids,
                record_count=1, additional_registry_bindings=bindings)[1]
        self.assertEqual(check(["BASE", "EXTRA"], [binding]), [])
        self.assertIn("metadata_conflict_resolution_audit_coverage_mismatch",
                      check(["BASE"], [binding]))
        self.assertIn("metadata_conflict_additional_registry_binding_mismatch",
                      check(["BASE", "EXTRA"], []))
        self.assertIn("metadata_conflict_additional_registry_binding_mismatch",
                      check(["BASE", "EXTRA"], [{**binding, "sha256": "f" * 64}]))
        self.assertIn("metadata_conflict_resolution_registry_invalid",
                      check(["BASE", "BASE"], [binding]))

    def withdrawal_fixture(self):
        value = self.conflict_report()
        subject, field = "doi:10.1234/one", "year"
        cid = "metadata-conflict-" + digest({"subject": subject, "field": field})
        decision = {"resolution_id": "R-1", "conflict_id": cid, "evidence_sha256": "1" * 64}
        withdrawal = {"withdrawal_id": "WITHDRAW-1", "conflict_id": cid,
                      "resolution_id": "R-1", "decision_sha256": digest(decision),
                      "field_evidence_sha256": decision["evidence_sha256"],
                      "subject": subject, "field": field, "reviewer": "Test reviewer",
                      "reviewed_at": "2026-12-04T08:00:00Z",
                      "rationale": "Previous date-role decision did not explain conflicting print dates"}
        registry = {"schema": "keum.bibliography.metadata-conflict-resolutions.v1",
                    "decisions": [decision], "withdrawals": [withdrawal]}
        value["findings"][0].update(conflict_id=cid, subject=subject, field=field,
                                    resolution={"resolution_id": "R-1", "status": "withdrawn",
                                                "withdrawal": copy.deepcopy(withdrawal)})
        value["resolution_audit"] = [{"conflict_id": cid, "status": "withdrawn",
                                      "withdrawal": copy.deepcopy(withdrawal)}]
        value["resolution_withdrawals"] = [copy.deepcopy(withdrawal)]
        value["summary"]["withdrawn_resolutions"] = 1
        return value, registry

    def check_withdrawal(self, report, registry):
        return audit_metadata_conflicts(
            report, references_sha256="a" * 64, discovery_sha256="b" * 64,
            resolution_registry_sha256="d" * 64,
            expected_resolution_ids=[row["conflict_id"] for row in registry["decisions"]],
            record_count=1, resolution_document=registry)

    def test_explicit_withdrawal_keeps_the_finding_unresolved(self):
        report, registry = self.withdrawal_fixture()
        counts, problems = self.check_withdrawal(report, registry)
        self.assertEqual(problems, [])
        self.assertEqual(counts["unresolved_contradictions"], 1)
        self.assertEqual(counts["withdrawn_resolutions"], 1)
        self.assertEqual(counts["stale_resolutions"], 0)

    def test_report_cannot_invent_a_withdrawal_to_hide_staleness(self):
        report, registry = self.withdrawal_fixture()
        registry["withdrawals"] = []
        _, problems = self.check_withdrawal(report, registry)
        self.assertIn("metadata_conflict_unregistered_withdrawal", problems)
        self.assertIn("metadata_conflict_withdrawal_registry_binding_mismatch", problems)

    def test_withdrawal_requires_exact_historical_decision_and_field(self):
        for field in ("decision_sha256", "field_evidence_sha256", "resolution_id", "subject"):
            report, registry = self.withdrawal_fixture()
            registry["withdrawals"][0][field] = "altered"
            with self.subTest(field=field):
                _, problems = self.check_withdrawal(report, registry)
                self.assertIn("metadata_conflict_withdrawal_registry_invalid", problems)

    def test_registered_withdrawal_cannot_leave_finding_resolved(self):
        report, registry = self.withdrawal_fixture()
        report["findings"][0]["status"] = "resolved"
        report["resolution_audit"][0]["status"] = "resolved"
        _, problems = self.check_withdrawal(report, registry)
        self.assertIn("metadata_conflict_withdrawal_audit_mismatch", problems)
        self.assertIn("metadata_conflict_withdrawal_finding_mismatch", problems)

    def test_withdrawal_must_appear_in_both_audit_and_finding(self):
        for container in ("resolution_audit", "findings"):
            report, registry = self.withdrawal_fixture()
            target = report[container][0]
            if container == "findings":
                target = target["resolution"]
            target.pop("withdrawal")
            with self.subTest(container=container):
                _, problems = self.check_withdrawal(report, registry)
                self.assertTrue(any("withdrawal" in p for p in problems))

    def test_withdrawal_cannot_keep_a_selected_metadata_value(self):
        report, registry = self.withdrawal_fixture()
        report["findings"][0]["selected_value"] = 2013
        self.assertIn("metadata_conflict_withdrawal_finding_mismatch",
                      self.check_withdrawal(report, registry)[1])

    def test_unobserved_withdrawal_does_not_inflate_resolved_or_withdrawn_findings(self):
        report, registry = self.withdrawal_fixture()
        report["findings"] = []
        report["resolution_audit"][0]["status"] = "not_observed_in_this_input"
        report["summary"].update(findings=0, statuses={}, unresolved_findings=0,
                                  unresolved_contradictions=0, withdrawn_resolutions=0)
        counts, problems = self.check_withdrawal(report, registry)
        self.assertEqual(problems, [])
        self.assertEqual(counts["withdrawn_resolutions"], 0)
        report["resolution_audit"][0].pop("withdrawal")
        self.assertIn("metadata_conflict_withdrawal_audit_mismatch", self.check_withdrawal(report, registry)[1])


if __name__ == "__main__":
    unittest.main()
