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

    def test_standalone_semantic_retrieval_pins_revision_and_records_identity(self):
        import types
        from unittest.mock import patch, MagicMock
        from knowledge_platform import semantic
        vectors, query, scores, numeric = MagicMock(), MagicMock(), MagicMock(), MagicMock()
        vectors.shape, query.shape = (2, 2), (2,)
        vectors.__matmul__.return_value = scores
        scores.__getitem__.return_value = 0.9
        numeric.argsort.return_value = [1, 0]
        numeric.isfinite.return_value.all.return_value = True
        model = MagicMock()
        model.encode.side_effect = [vectors, [query]]
        factory = MagicMock(return_value=model)
        graph = {"nodes": [{"id": "synthetic:a", "kind": "concept", "label": "First", "description": "A"},
                           {"id": "synthetic:b", "kind": "concept", "label": "Second", "description": "B"}], "edges": []}
        with patch.dict("sys.modules", {"sentence_transformers": types.SimpleNamespace(SentenceTransformer=factory), "numpy": numeric}), \
             patch.dict("os.environ", {"KEUM_EMBEDDING_MODEL": "test/synthetic", "KEUM_EMBEDDING_REVISION": "a" * 40,
                                      "KEUM_EMBEDDING_DIMENSION": "2"}):
            result = semantic(graph, "Unseen query", k=1)
        factory.assert_called_once_with("test/synthetic", revision="a" * 40)
        self.assertEqual(result["results"][0]["concept"]["id"], "synthetic:b")
        self.assertEqual(result["retrieval_configuration"]["embedding"]["revision"], "a" * 40)

    def test_semantic_dimension_mismatch_fails_before_returning_scores(self):
        import types
        from unittest.mock import patch, MagicMock
        from knowledge_platform import semantic
        vectors, query = MagicMock(), MagicMock()
        vectors.shape, query.shape = (1, 2), (2,)
        model = MagicMock()
        model.encode.side_effect = [vectors, [query]]
        graph = {"nodes": [{"id": "synthetic:a", "kind": "concept", "label": "First", "description": "A"}], "edges": []}
        with patch.dict("sys.modules", {"sentence_transformers": types.SimpleNamespace(SentenceTransformer=MagicMock(return_value=model)), "numpy": MagicMock()}), \
             patch.dict("os.environ", {"KEUM_EMBEDDING_MODEL": "test/synthetic", "KEUM_EMBEDDING_REVISION": "a" * 40,
                                      "KEUM_EMBEDDING_DIMENSION": "3"}), self.assertRaisesRegex(ValueError, "dimension"):
            semantic(graph, "Unseen query")
