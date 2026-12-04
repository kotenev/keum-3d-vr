import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from knowledge_service.research_api import app


class ResearchApiTest(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    def test_registered_statement_returns_assumptions_and_sources(self):
        response = self.client.get("/research/MATH-FIB-BINET")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["statement_count"], 1)
        self.assertTrue(data["statements"][0]["assumptions"])
        self.assertTrue(data["statements"][0]["source_readings"])
        self.assertFalse(data["semantic_proof_verified"])

    def test_unregistered_statement_and_invalid_filters_are_not_guessed(self):
        self.assertEqual(self.client.get("/research/invented").status_code, 404)
        self.assertEqual(self.client.get("/research?concept_id=999999").status_code, 404)
        self.assertEqual(self.client.get("/research?concept_id=0").status_code, 422)
        self.assertEqual(self.client.get("/research?kind=proof_of_everything").status_code, 422)

    def test_tampered_or_missing_evidence_cannot_be_served(self):
        with patch("knowledge_service.research_api.research_index", side_effect=ValueError("SHA-256 mismatch")):
            self.assertEqual(self.client.get("/research").status_code, 409)
        with patch("knowledge_service.research_api.research_index", side_effect=FileNotFoundError("missing")):
            self.assertEqual(self.client.get("/research").status_code, 503)

    def test_readonly_api_has_no_mutation_endpoint(self):
        for method in ("post", "put", "patch", "delete"):
            with self.subTest(method=method):
                self.assertEqual(getattr(self.client, method)("/research").status_code, 405)


if __name__ == "__main__":
    unittest.main()
