import unittest
from knowledge_service.claims import contradictions
class ClaimsTests(unittest.TestCase):
    def test_opposition(self):
        a=dict(subject="X",predicate="has",object="Y",scope="same",source_id="R",review_status="approved",polarity="affirm")
        b=dict(a,polarity="deny")
        self.assertEqual(len(contradictions([a,b])),1)
        self.assertEqual(contradictions([a,dict(b,scope="other")]),[])
        self.assertEqual(contradictions([a,dict(b,review_status="pending")]),[])
