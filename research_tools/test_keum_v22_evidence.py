import unittest
from research_tools.keum_v22_evidence import BASELINE_FAILURES, regression_report, metadata_conflicts

class EvidenceTests(unittest.TestCase):
    def test_missing_and_wrong(self):
        expected={k:"a" for k in BASELINE_FAILURES}
        actual=dict(expected); actual.pop("n29")
        actual["isolated-20261206-002"]="b"
        r=regression_report(expected,actual)
        self.assertFalse(r["passed"])
        self.assertEqual(len(r["historical_failures_remaining"]),2)
    def test_no_blind_claim(self):
        r=regression_report({"x":"a"},{"x":"a"})
        self.assertTrue(r["passed"])
        self.assertFalse(r["independent_validation"])
        self.assertEqual(len(r["historical_cases_absent"]),8)
    def test_extra_and_empty(self):
        self.assertFalse(regression_report({}, {})["passed"])
        self.assertFalse(regression_report({"a":"b"},{"a":"b","c":"d"})["passed"])
    def test_conflicts(self):
        rows=[dict(source_id="a",field="year",value=v) for v in ("1900","1901","1900")]
        rows.append(dict(source_id="b",field="year",value="1902"))
        self.assertEqual(metadata_conflicts(rows),[dict(source_id="a",field="year",values=["1900","1901"],status="needs_review")])
    def test_invalid(self):
        with self.assertRaises(ValueError):
            metadata_conflicts([dict(source_id="",field="year",value="1900")])
