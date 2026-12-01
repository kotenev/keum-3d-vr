import unittest
from unittest.mock import patch
from concept_engine import discover_bibliography as d

class DiscoveryTest(unittest.TestCase):
    def test_normalization(self):
        self.assertEqual(d.normalize("Теория — A"), "теория a")
        self.assertEqual(d.keys({"doi":"https://doi.org/10.1/ABC"})[0],("doi","10.1/abc"))

    def test_offline(self):
        with patch.object(d,"openalex_rows") as provider:
            report=d.discover([{"id":1,"name":"X","category":"Космология"}],[])
            provider.assert_not_called()
        self.assertEqual(report["candidate_count"],0)
        self.assertEqual(len(report["concept_queue"]),1)

    def test_deduplication(self):
        row={"title":"Test","year":2020,"doi":"10.1/test","url":"https://doi.org/10.1/test"}
        with patch.object(d,"TOPICS",{"Космология":["x","y"]}), patch.object(d,"openalex_rows",return_value=([row],None)), patch.object(d,"crossref_rows",return_value=([row],None)):
            report=d.discover([{"id":1,"name":"X","category":"Космология"}],[],True,pause=0)
        self.assertEqual(report["candidate_count"],1)
        self.assertEqual(report["candidates"][0]["status"],"manual_review_required")
