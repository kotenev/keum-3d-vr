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
    def test_compact_context(self):
        from knowledge_platform import compact_context
        result=compact_context({"query":"Merkaba","results":[{"concept":{"id":"concept:41","label":"Merkaba","description":"x"*2000},"neighbors":[{"node":"irrelevant"}]}]})
        self.assertEqual(result["question"],"Merkaba")
        self.assertEqual(len(result["concepts"][0]["description"]),1200)
        self.assertNotIn("neighbors",result["concepts"][0])
    def test_llm_timeout(self):
        from unittest.mock import patch
        from knowledge_platform import synthesize, LLMUnavailable
        with patch.dict("os.environ",{"KEUM_LLM_BASE_URL":"http://localhost:11434/v1","KEUM_LLM_MODEL":"test"}), patch("knowledge_platform.urllib.request.urlopen",side_effect=TimeoutError):
            with self.assertRaises(LLMUnavailable):
                synthesize({"query":"test","results":[]})
    def test_llm_retry_success(self):
        import io
        from unittest.mock import patch, MagicMock
        from knowledge_platform import synthesize
        response=MagicMock()
        response.__enter__.return_value=io.StringIO('{"choices":[{"message":{"content":"Merkaba concept:41"}}]}')
        with patch.dict("os.environ",{"KEUM_LLM_BASE_URL":"http://localhost:11434/v1","KEUM_LLM_MODEL":"test","KEUM_LLM_RETRIES":"1"}), patch("knowledge_platform.urllib.request.urlopen",side_effect=[ConnectionResetError(),response]) as call, patch("knowledge_platform.time.sleep"):
            self.assertEqual(synthesize({"query":"Merkaba","results":[]}),"Merkaba concept:41")
            self.assertEqual(call.call_count,2)
