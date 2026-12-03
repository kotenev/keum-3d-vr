import unittest
from grounded_answer import grounded_answer
from knowledge_platform import LLMUnavailable

class GroundingTests(unittest.TestCase):
    def setUp(self):
        self.ctx={"query":"Merkaba","results":[{"concept":{"id":"concept:41","label":"Merkaba","description":"Registry geometry description."}}]}
    def test_hallucination_rejected(self):
        r=grounded_answer(self.ctx,lambda _: "Merkaba is about black holes")
        self.assertEqual(r["answer_status"],"registry_fallback")
        self.assertNotIn("black holes",r["answer"])
        self.assertIn("concept:41",r["answer"])
    def test_valid_selection(self):
        r=grounded_answer(self.ctx,lambda _: '{"concept_ids":["concept:41"]}')
        self.assertEqual(r["answer_status"],"grounded_selection")
        self.assertIn("Registry geometry description.",r["answer"])
    def test_unknown_id(self):
        r=grounded_answer(self.ctx,lambda _: '{"concept_ids":["concept:999"]}')
        self.assertEqual(r["answer_status"],"registry_fallback")
    def test_extra_claim_rejected(self):
        r=grounded_answer(self.ctx,lambda _: '{"concept_ids":["concept:41"],"claim":"black holes"}')
        self.assertEqual(r["answer_status"],"registry_fallback")
    def test_unavailable(self):
        def fail(_): raise LLMUnavailable("timeout")
        self.assertEqual(grounded_answer(self.ctx,fail)["answer_status"],"registry_fallback")
    def test_no_evidence(self):
        self.assertEqual(grounded_answer({"results":[]})["answer_status"],"insufficient_evidence")
