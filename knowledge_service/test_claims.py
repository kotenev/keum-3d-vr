import json
from pathlib import Path
import unittest
from knowledge_service.claims import audit_claims, contradictions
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
        self.assertEqual(len(report["invalid_claims"]), 1)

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
