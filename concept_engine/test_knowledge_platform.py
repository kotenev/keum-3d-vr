import unittest,tempfile
from pathlib import Path
from knowledge_graph import build,retrieve
from knowledge_platform import export,review_candidates
class KnowledgeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.g=build()
    def test_integrity(self):
        ids={n["id"] for n in self.g["nodes"]}
        self.assertEqual(len(ids),len(self.g["nodes"]))
        self.assertEqual(sum(n["kind"]=="concept" for n in self.g["nodes"]),581)
        self.assertTrue(all(e["source"] in ids and e["target"] in ids for e in self.g["edges"]))
    def test_retrieval(self): self.assertTrue(retrieve(self.g,"Merkaba")["results"])
    def test_export(self):
        with tempfile.TemporaryDirectory() as d:
            export(self.g,Path(d))
            for f in ("graph.json","graph.ttl","nodes.csv","edges.csv","import.cypher"): self.assertTrue((Path(d)/f).stat().st_size)
    def test_review(self): self.assertIn("policy",review_candidates(self.g))
