import json
import contextlib
import io
from pathlib import Path
import tempfile
import unittest
from knowledge_service.claims import audit_claims, contradictions, main
from knowledge_service.extract_claims import candidates

ROOT = Path(__file__).resolve().parents[1]


def passage():
    # Use the maintained real source schema, without inferring claim approval.
    return json.loads((ROOT / "data/page_attributions.json").read_text())["reviews"][0]


def claim():
    p = passage()
    return dict(id="C1", subject="X", predicate="has", object="Y", scope="same",
                concept_id=p["concept_id"], source_id=p["reference_id"], evidence_ids=[p["id"]],
                claim_kind="source_statement", review_status="approved", polarity="affirm",
                reviewer="Test editorial reviewer", reviewed_at="2026-12-03T12:00:00Z")


class ClaimsTests(unittest.TestCase):
    def test_opposition_requires_matching_scope_and_kind(self):
        a = claim(); b = dict(a, id="C2", polarity="deny")
        self.assertEqual(len(contradictions([a, b], [passage()])), 1)
        self.assertEqual(contradictions([a, dict(b, scope="other")], [passage()]), [])
        self.assertEqual(contradictions([a, dict(b, review_status="pending")], [passage()]), [])

    def test_bare_approved_string_cannot_authorize_claim(self):
        a = claim(); b = dict(a, id="C2", polarity="deny")
        self.assertEqual(contradictions([a, b]), [])
        report = audit_claims([a, b])
        self.assertEqual(report["approved_claims"], 0)
        self.assertEqual(len(report["invalid_claims"]), 2)

    def test_wrong_source_and_comparison_as_science_rejected(self):
        for fields in [dict(source_id="wrong"), dict(concept_id=999), dict(scope=[]),
                       dict(evidence_ids=[passage()["id"], passage()["id"]]),
                       dict(claim_kind="scientific_assertion")]:
            with self.subTest(fields=fields):
                report = audit_claims([dict(claim(), **fields)], [passage()])
                self.assertEqual(report["approved_claims"], 0)
                self.assertEqual(len(report["invalid_claims"]), 1)

    def test_duplicate_claim_id_is_invalid(self):
        a = claim(); b = dict(a, polarity="deny")
        report = audit_claims([a, b], [passage()])
        self.assertEqual(report["conflicts"], [])
        self.assertEqual(report["approved_claims"], 0)
        self.assertEqual(len(report["invalid_claims"]), 2)

    def test_duplicate_approval_cannot_survive_by_appearing_first(self):
        a = claim(); duplicate = dict(a, polarity="deny")
        other = dict(a, id="C2", polarity="deny")
        for rows in ([a, duplicate, other], [duplicate, other, a]):
            report = audit_claims(rows, [passage()])
            self.assertEqual(report["approved_claims"], 1)
            self.assertEqual(report["conflicts"], [])

    def test_different_sources_are_disagreements_not_attribution_contradictions(self):
        p = passage()
        other = dict(p, id="PASSAGE-OTHER", reference_id="REFERENCE-OTHER")
        a = claim()
        b = dict(a, id="C2", polarity="deny", source_id=other["reference_id"],
                 evidence_ids=[other["id"]])
        report = audit_claims([a, b], [p, other])
        self.assertEqual(report["approved_claims"], 2)
        self.assertEqual(report["conflicts"], [])
        self.assertEqual(len(report["source_disagreements"]), 1)
        self.assertFalse(report["source_disagreements"][0]["truth_determined"])

    def test_scientific_assertions_can_oppose_across_sources_with_separate_appraisals(self):
        p = dict(passage(), relation="supports_claim")
        other = dict(p, id="PASSAGE-OTHER", reference_id="REFERENCE-OTHER", relation="contradicts_claim")
        appraisal = dict(method="Explicit test fixture only", scope="same",
                         limitations="Synthetic approval declarations, no empirical result",
                         reviewer="Test reviewer", reviewed_at="2026-12-03T12:00:00Z")
        a = dict(claim(), claim_kind="scientific_assertion", scientific_appraisal=appraisal)
        b = dict(a, id="C2", polarity="deny", source_id=other["reference_id"], evidence_ids=[other["id"]])
        report = audit_claims([a, b], [p, other])
        self.assertEqual(report["source_disagreements"], [])
        self.assertEqual(report["conflicts"][0]["kind"], "scientific_assertion_opposition")
        self.assertFalse(report["conflicts"][0]["scientific_support_inferred"])

    def test_finding_identity_is_order_independent_and_proposition_bound(self):
        a = claim(); b = dict(a, id="C2", polarity="deny")
        baseline = contradictions([a, b], [passage()])[0]["id"]
        self.assertEqual(contradictions([b, a], [passage()])[0]["id"], baseline)
        self.assertNotEqual(contradictions([dict(a, object="Z"), dict(b, object="Z")], [passage()])[0]["id"], baseline)

    def test_scientific_approval_cannot_expand_the_appraised_scope(self):
        p = dict(passage(), relation="supports_claim")
        a = dict(claim(), scope="all organisms", claim_kind="scientific_assertion",
                 scientific_appraisal={"method": "Controlled study", "scope": "one laboratory culture",
                                       "limitations": "Single culture only", "reviewer": "Test reviewer",
                                       "reviewed_at": "2026-12-03T12:00:00Z"})
        report = audit_claims([a], [p])
        self.assertEqual(report["approved_claims"], 0)
        self.assertIn("scope differs", report["invalid_claims"][0]["reason"])

    def test_unknown_status_malformed_row_and_whitespace_cannot_be_approved(self):
        rows = [None, dict(claim(), id="C2", review_status=[]),
                dict(claim(), id="C3", review_status="aproved"),
                dict(claim(), id="C4", source_id=" " + claim()["source_id"])]
        report = audit_claims(rows, [passage()])
        self.assertEqual(report["approved_claims"], 0)
        self.assertEqual(len(report["invalid_claims"]), 4)

    def test_cli_binds_exact_ledgers_and_does_not_promote_pending_claims(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "audit.json"
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(["--output", str(output)]), 0)
            report = json.loads(output.read_text())
            self.assertEqual(report["approved_claims"], 0)
            self.assertEqual(set(report["input_sha256"]), {"claims", "evidence", "catalog", "references"})
            self.assertFalse(report["truth_determined"])

    def test_cli_rejects_duplicate_json_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Path(tmp) / "claims.json"
            ledger.write_text('{"claims": [], "claims": []}')
            stdout = io.StringIO()
            with contextlib.redirect_stdout(stdout):
                self.assertEqual(main(["--claims", str(ledger)]), 2)
            self.assertEqual(json.loads(stdout.getvalue())["status"], "invalid_input")

    def test_candidates_never_promote_source_passages(self):
        graph = {"nodes": [{"id": "concept:577", "kind": "concept", "label": "Phyllotaxis", "description": "Registry text"}]}
        row = candidates(graph, [passage()])[0]
        self.assertEqual(row["review_status"], "pending")
        self.assertIsNone(row["source_id"])
        self.assertEqual(row["evidence_candidate_ids"], [passage()["id"]])

    def test_repository_has_pending_not_false_approvals(self):
        data = json.loads((ROOT / "data/knowledge_claims.json").read_text())
        reviews = json.loads((ROOT / "data/page_attributions.json").read_text())["reviews"]
        report = audit_claims(data["claims"], reviews)
        self.assertEqual(report["pending_claims"], 6)
        self.assertEqual(report["approved_claims"], 0)
        self.assertEqual(report["invalid_claims"], [])


if __name__ == "__main__":
    unittest.main()
