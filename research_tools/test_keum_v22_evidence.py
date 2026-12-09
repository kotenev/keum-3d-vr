import copy
import json
from pathlib import Path
import tempfile
import unittest

from research_tools.keum_v22_evidence import (BASELINE_FAILURES, audit_selection_report,
    digest, metadata_conflicts, regression_report, review_queue, save, strict_json)
from research_tools.keum_v22_selector import evaluate


def captured_fixture(response='{"concept_ids": ["entry:a"]}', gold=None, *, candidates=None):
    graph = {"nodes": [{"id": "entry:a", "kind": "concept", "label": "Alpha",
                         "description": "A stored description of the first item."}], "edges": []}
    benchmark = {"schema": "keum.rag_selection_benchmark.v1", "cases": [
        {"id": "case-1", "query": "Find a relevant topic.",
         "candidate_ids": ["entry:a"] if candidates is None else candidates,
         "relevant_ids": ["entry:a"] if gold is None else gold}]}
    report = evaluate(graph, benchmark, mode="replay", retrieval="fixture",
                      responses={"case-1": response})
    return graph, benchmark, report


def metadata_fixture():
    values = [{"value": "2001", "source_url": "https://example.invalid/record",
               "source_kind": "discovery_provider", "qualifier": "issued"},
              {"value": "2002", "source_url": "https://example.invalid/record",
               "source_kind": "discovery_provider", "qualifier": "published-print"}]
    findings = [{"conflict_id": "finding-1", "status": "unresolved", "subject": "doi:example",
                 "field": "year", "classification": "conflict", "observed_values": values,
                 "evidence_sha256": digest(values)},
                {"conflict_id": "finding-2", "status": "documented_variant"}]
    return {"schema": "keum.bibliography.metadata-conflicts.v1", "findings": findings,
            "summary": {"findings": 2, "unresolved_findings": 1, "unresolved_contradictions": 1,
                        "statuses": {"unresolved": 1, "documented_variant": 1}}}


class EvidenceTests(unittest.TestCase):
    def test_missing_and_wrong(self):
        expected = {k: "a" for k in BASELINE_FAILURES}
        actual = dict(expected)
        actual.pop("n29")
        actual["isolated-20261206-002"] = "b"
        report = regression_report(expected, actual)
        self.assertFalse(report["passed"])
        self.assertEqual(len(report["historical_failures_remaining"]), 2)

    def test_partial_coverage_cannot_claim_all_historic_failures_fixed(self):
        report = regression_report({"x": ["b", "a"]}, {"x": ["a", "b"]})
        self.assertTrue(report["passed"])
        self.assertFalse(report["independent_validation"])
        self.assertFalse(report["all_historical_failures_corrected"])
        self.assertEqual(len(report["historical_cases_absent"]), 8)

    def test_extra_empty_and_duplicates(self):
        self.assertFalse(regression_report({}, {})["passed"])
        self.assertFalse(regression_report({"a": "b"}, {"a": "b", "c": "d"})["passed"])
        with self.assertRaises(ValueError):
            regression_report({"x": ["a", "a"]}, {"x": ["a"]})

    def test_conflicts(self):
        rows = [dict(source_id="a", field="year", value=v) for v in ("1900", "1901", "1900")]
        rows.append(dict(source_id="b", field="year", value="1902"))
        self.assertEqual(metadata_conflicts(rows), [dict(source_id="a", field="year", values=["1900", "1901"], status="needs_review")])
        with self.assertRaises(ValueError):
            metadata_conflicts([dict(source_id="", field="year", value="1900")])

    def test_recounts_actual_engine_schema(self):
        _, benchmark, report = captured_fixture()
        result = audit_selection_report(report, benchmark)
        self.assertEqual((result["raw_exact_count"], result["pipeline_exact_count"]), (1, 1))
        self.assertFalse(result["new_model_inference"])

    def test_question_gold_context_output_and_metric_tampering_are_rejected(self):
        _, benchmark, report = captured_fixture()
        mutations = [
            lambda r: r["cases"][0].update(query="a different question"),
            lambda r: r["cases"][0].update(expected_ids=[]),
            lambda r: r["cases"][0].update(visible_ids=[]),
            lambda r: r["cases"][0].update(selected_ids=[]),
            lambda r: r["cases"][0].update(returned_ids=[]),
            lambda r: r["cases"][0].update(selection_attempted="true"),
            lambda r: r["cases"][0]["selection_scores"].update(exact_match=True),
            lambda r: r["end_to_end_quality"].update(exact_match=0),
            lambda r: r.update(benchmark_sha256="0" * 64),
            lambda r: r.update(mode="offline"),
            lambda r: r.update(cases=[]),
        ]
        for mutate in mutations:
            with self.subTest(mutation=mutate):
                changed = copy.deepcopy(report)
                mutate(changed)
                with self.assertRaises(ValueError):
                    audit_selection_report(changed, benchmark)

    def test_invalid_and_transport_failures_are_never_correct_abstentions(self):
        for response, expected_raw_count in [("invalid", 1), ({"status": "unavailable"}, 0),
                                               ({"status": "budget_exhausted"}, 0),
                                               ({"status": "not_attempted"}, 0)]:
            with self.subTest(response=response):
                _, benchmark, report = captured_fixture(response, gold=[])
                result = audit_selection_report(report, benchmark)
                self.assertEqual(result["pipeline_exact_count"], 0)
                self.assertEqual(result["raw_exact_count"], 0)
                self.assertEqual(result["raw_evaluated_count"], expected_raw_count)

    def test_empty_context_counts_only_as_pipeline_abstention(self):
        _, benchmark, report = captured_fixture(gold=[], candidates=[])
        result = audit_selection_report(report, benchmark)
        self.assertEqual(result["pipeline_exact_count"], 1)
        self.assertEqual(result["raw_evaluated_count"], 0)
        self.assertEqual(result["without_model_call"], 1)

    def test_valid_response_cannot_be_relabeled_invalid(self):
        _, benchmark, report = captured_fixture("invalid", gold=[])
        report["cases"][0]["selector_response"]["response"] = '{"concept_ids": []}'
        with self.assertRaisesRegex(ValueError, "valid raw response mislabeled"):
            audit_selection_report(report, benchmark)

    def test_review_packet_preserves_every_original_assertion_and_disposition(self):
        original = metadata_fixture()
        saved = copy.deepcopy(original)
        result = review_queue(original)
        self.assertEqual(result["queue_count"], 1)
        self.assertEqual(result["accounted_findings"], 2)
        self.assertEqual(result["queue"][0]["observed_values"], original["findings"][0]["observed_values"])
        self.assertEqual(result["queue"][0]["source_urls"], ["https://example.invalid/record"])
        self.assertEqual(result["resolutions_applied"], 0)
        self.assertIsNone(result["queue"][0]["selected_value"])
        self.assertEqual(original, saved)

    def test_review_packet_rejects_lost_contradictions_duplicate_ids_and_bad_summary(self):
        mutations = [lambda a: a["summary"].update(unresolved_contradictions=0),
                     lambda a: a["findings"][1].update(conflict_id="finding-1"),
                     lambda a: a["findings"][0].update(status="resolved"),
                     lambda a: a["findings"][0].update(observed_values=[]),
                     lambda a: a["findings"][0].update(field="unknown")]
        for mutate in mutations:
            changed = metadata_fixture()
            mutate(changed)
            with self.assertRaises(ValueError):
                review_queue(changed)

    def test_strict_reader_and_write_once(self):
        for text in ['{"x": 1, "x": 2}', '{"x": NaN}', '{"x": Infinity}', '{"x": 1e309}']:
            with self.assertRaises(ValueError):
                strict_json(text)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "report.json"
            save(path, {"ok": True})
            with self.assertRaises(ValueError):
                save(path, {"ok": False})
            self.assertEqual(json.loads(path.read_text()), {"ok": True})


if __name__ == "__main__":
    unittest.main()
