"""Offline tests for source matching. No HTTP calls."""
import unittest
from reconcile_sources import norm, similarity, score, reconcile

class SourceReconciliationTests(unittest.TestCase):
    def test_normalize(self):
        self.assertEqual(norm("The  Secret: of LIGHT!"),"the secret of light")
    def test_similarity(self):
        self.assertEqual(similarity("The Secret of Light","The Secret of Light"),1)
    def test_exact_candidate(self):
        ref={"id":"T","title":"The Secret of Light","author":"Walter Russell","year":"1947","url":"https://example.org","verification":"bibliographic-search"}
        candidate={"title":"The Secret of Light","author":"Walter Russell","year":"1947"}
        self.assertEqual(score(ref,candidate)["score"],1)
    def test_offline_never_promotes(self):
        refs=[{"id":"T","title":"Test","author":"A","year":"2000","url":"https://example.org","verification":"bibliographic-search"}]
        result=reconcile(refs,online=False)
        self.assertEqual(result[0]["decision"],"not_queried_offline")
        self.assertEqual(result[0]["candidates"],[])
    def test_structured_doi(self):
        from reconcile_sources import extract_doi
        self.assertEqual(extract_doi({"doi":"10.1234/ABC","url":"https://example.org"}),"10.1234/abc")
    def test_unsupported(self):
        self.assertEqual(reconcile([{"id":"T","title":"Test","verification":"bibliographic-search","source_type":"article"}],online=True)[0]["decision"],"not_queried_unsupported")
    def test_provider_error(self):
        from unittest.mock import patch
        with patch("reconcile_sources.get_json",return_value={"_error":"timeout"}):
            self.assertEqual(reconcile([{"id":"T","title":"Test","doi":"10.1234/abc"}],online=True,pause=0)[0]["decision"],"provider_error")
if __name__=="__main__": unittest.main()
