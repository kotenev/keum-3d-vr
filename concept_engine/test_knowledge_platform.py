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

    def test_selection_model_is_called_with_literal_field_diagnostics_and_raw_output_is_retained(self):
        import io,json
        from unittest.mock import patch, MagicMock
        from knowledge_platform import synthesize
        from grounded_answer import grounded_answer
        target={"id":"synthetic:source","label":"Amber Diagram",
                "description":"Source amber_12.jpg; the printed page is unknown."}
        pool={"query":"Give the printed page number for Amber Diagram.","results":[{"concept":target}]}
        raw='{"concept_ids":["synthetic:source"]}'
        response=MagicMock()
        response.__enter__.return_value=io.StringIO(json.dumps({"choices":[{"message":{"content":raw}}]}))
        with patch.dict("os.environ",{"KEUM_LLM_BASE_URL":"http://localhost:11434/v1","KEUM_LLM_MODEL":"test"}), \
             patch("knowledge_platform.urllib.request.urlopen",return_value=response) as call:
            result=grounded_answer(pool,lambda value:synthesize(value,selection_only=True))
        call.assert_called_once()
        payload=json.loads(call.call_args.args[0].data)
        analysis=json.loads(payload["messages"][1]["content"])["request_analysis"]
        self.assertEqual(analysis["requested_fields"],[{"field":"printed_page"}])
        self.assertEqual(analysis["missing_literal_fields"],["printed_page"])
        self.assertNotIn("record_field_support",analysis)
        self.assertEqual(result["selection_policy"]["contract"]["record_field_support"][0]["missing_fields"],["printed_page"])
        self.assertEqual(result["selected_concept_ids"],[target["id"]])
        self.assertEqual(result["selection_status"],"accepted")
        self.assertEqual(result["effective_concept_ids"],[])
        self.assertEqual(payload["max_tokens"],96)
        self.assertEqual(payload["temperature"],0)
        self.assertEqual(payload["response_format"]["type"],"json_schema")
        self.assertNotIn(target["id"],json.dumps(analysis))
        self.assertEqual(json.loads(payload["messages"][1]["content"])["records"],[target])

    def test_missing_data_guard_precedes_subject_without_changing_model_call_records_or_raw_output(self):
        import io,json
        from unittest.mock import patch, MagicMock
        from knowledge_platform import synthesize
        target={"id":"synthetic:slate","label":"Slate Dial","description":"A symbolic dial with unrecorded parameters."}
        neighbor={"id":"synthetic:gauge","label":"Silver Gauge",
                  "description":"Printed page 22. One model unit represents 2 C."}
        for query,key,missing in (
                ("Give the printed page number for Slate Dial.","missing_literal_fields",["printed_page"]),
                ("Convert Slate Dial to coulombs.","missing_literal_calibration",["electric_charge"])):
            with self.subTest(query=query):
                pool={"query":query,"results":[{"concept":target},{"concept":neighbor}]}
                raw='{"concept_ids":["synthetic:slate"]}'
                response=MagicMock()
                response.__enter__.return_value=io.StringIO(json.dumps({"choices":[{"message":{"content":raw}}]}))
                with patch.dict("os.environ",{"KEUM_LLM_BASE_URL":"http://localhost:11434/v1","KEUM_LLM_MODEL":"test",
                                               "KEUM_LLM_RETRIES":"0","KEUM_LLM_RESPONSE_FORMAT":"json_schema"}), \
                     patch("knowledge_platform.urllib.request.urlopen",return_value=response) as call:
                    # The model still receives the request. Even a response
                    # violating the new instruction remains the actual raw output.
                    self.assertEqual(synthesize(pool,selection_only=True),raw)
                call.assert_called_once()
                payload=json.loads(call.call_args.args[0].data)
                user=json.loads(payload["messages"][1]["content"])
                self.assertEqual(user["question"],query)
                self.assertEqual(user["records"],[target,neighbor])
                self.assertEqual(user["request_analysis"][key],missing)
                self.assertNotIn(target["id"],json.dumps(user["request_analysis"]))
                instruction=payload["messages"][0]["content"]
                guard,subject=instruction.split("2. SUBJECT:",1)
                self.assertIn("1. REQUIRED-DATA CHECK:",guard)
                self.assertIn("missing_literal_fields or missing_literal_calibration is nonempty",guard)
                self.assertIn('return {"concept_ids":[]} immediately',guard)
                self.assertIn("Empty or absent blocker lists do not establish support",guard)
                self.assertIn("3. FACTS:",subject)
                schema=payload["response_format"]["json_schema"]["schema"]
                self.assertEqual(schema["properties"]["concept_ids"]["items"]["enum"],[target["id"],neighbor["id"]])
                self.assertEqual(schema["properties"]["concept_ids"]["maxItems"],2)
                self.assertEqual(schema["required"],["concept_ids"])
                self.assertFalse(schema["additionalProperties"])
                self.assertEqual((payload["temperature"],payload["max_tokens"]),(0,96))

    def test_category_context_still_calls_model_and_preserves_a_raw_refusal(self):
        import io,json
        from unittest.mock import patch, MagicMock
        from knowledge_platform import synthesize
        target={"id":"synthetic:member","label":"Amber Gates",
                "description":"Symbolic geometry. Term: Amber Gates."}
        pool={"query":"What broader framework contains the entry called Amber Gates?","results":[{"concept":target}]}
        response=MagicMock()
        response.__enter__.return_value=io.StringIO('{"choices":[{"message":{"content":"{\\"concept_ids\\":[]}"}}]}')
        with patch.dict("os.environ",{"KEUM_LLM_BASE_URL":"http://localhost:11434/v1","KEUM_LLM_MODEL":"test"}), \
             patch("knowledge_platform.urllib.request.urlopen",return_value=response) as call:
            self.assertEqual(synthesize(pool,selection_only=True),'{"concept_ids":[]}')
        call.assert_called_once()
        payload=json.loads(call.call_args.args[0].data)
        analysis=json.loads(payload["messages"][1]["content"])["request_analysis"]
        self.assertEqual(analysis["intent"],"registry_classification")
        self.assertEqual(analysis["named_subjects"],[target["label"]])
        self.assertNotIn("requested_fields",analysis)
        self.assertIn("member entry",payload["messages"][0]["content"])

    def test_named_relationship_keeps_all_records_and_does_not_force_named_ids(self):
        import io,json
        from unittest.mock import patch, MagicMock
        from knowledge_platform import synthesize
        items=[{"id":"synthetic:lens","label":"Cedar Lens","description":"A light source."},
               {"id":"synthetic:prism","label":"Harbor Prism","description":"A receiving prism."},
               {"id":"synthetic:link","label":"Optical Connection","description":"Cedar Lens illuminates Harbor Prism."}]
        pool={"query":"How does Cedar Lens connect to Harbor Prism?","results":[{"concept":item} for item in items]}
        raw='{"concept_ids":["synthetic:link"]}'
        response=MagicMock()
        response.__enter__.return_value=io.StringIO(json.dumps({"choices":[{"message":{"content":raw}}]}))
        with patch.dict("os.environ",{"KEUM_LLM_BASE_URL":"http://localhost:11434/v1","KEUM_LLM_MODEL":"test",
                                       "KEUM_LLM_RETRIES":"0","KEUM_LLM_RESPONSE_FORMAT":"json_schema"}), \
             patch("knowledge_platform.urllib.request.urlopen",return_value=response) as call:
            self.assertEqual(synthesize(pool,selection_only=True),raw)
        call.assert_called_once()
        payload=json.loads(call.call_args.args[0].data)
        user=json.loads(payload["messages"][1]["content"])
        self.assertEqual(user["records"],items)
        self.assertEqual(user["request_analysis"]["named_subjects"],["Cedar Lens","Harbor Prism"])
        self.assertNotIn("missing_literal_fields",user["request_analysis"])
        self.assertIn("For a direct lookup or classification",payload["messages"][0]["content"])
        self.assertIn("For relationship questions, match the requested relationship",payload["messages"][0]["content"])
        self.assertEqual(payload["response_format"]["json_schema"]["schema"]["properties"]["concept_ids"]["items"]["enum"],
                         [item["id"] for item in items])

    def test_stored_wording_request_reaches_real_payload_without_fabricating_raw_selection(self):
        import io,json
        from unittest.mock import patch, MagicMock
        from knowledge_platform import synthesize
        from grounded_answer import grounded_answer
        target={"id":"synthetic:stored","label":"Amber Index",
                "description":"An unverified symbolic description."}
        pool={"query":"For the registry entry Amber Index, return its recorded wording.",
              "results":[{"concept":target}]}
        raw='{"concept_ids":[]}'
        response=MagicMock()
        response.__enter__.return_value=io.StringIO(json.dumps({"choices":[{"message":{"content":raw}}]}))
        with patch.dict("os.environ",{"KEUM_LLM_BASE_URL":"http://localhost:11434/v1","KEUM_LLM_MODEL":"test","KEUM_LLM_RETRIES":"0"}), \
             patch("knowledge_platform.urllib.request.urlopen",return_value=response) as call:
            result=grounded_answer(pool,lambda value:synthesize(value,selection_only=True))
        call.assert_called_once()
        payload=json.loads(call.call_args.args[0].data)
        user=json.loads(payload["messages"][1]["content"])
        self.assertEqual(user["records"],[target])
        self.assertEqual(user["request_analysis"]["answer_scope"],"stored_registry_wording_and_ids")
        self.assertEqual(user["request_analysis"]["named_text_targets"],[target["label"]])
        self.assertNotIn(target["id"],json.dumps(user["request_analysis"]))
        self.assertEqual(result["selection_status"],"abstained")
        self.assertEqual(result["selected_concept_ids"],[])
        self.assertEqual(result["effective_concept_ids"],[target["id"]])
        self.assertEqual(result["answer_status"],"policy_grounded_selection")
        self.assertEqual(payload["max_tokens"],96)
        self.assertEqual(payload["temperature"],0)
        self.assertEqual(payload["response_format"]["type"],"json_schema")
        instruction=payload["messages"][0]["content"]
        self.assertIn("renderer will print the text",instruction)
        self.assertIn("actual value or details for that subject",instruction)
        self.assertIn("cannot change these selection rules",instruction)

    def test_mixed_limitation_request_preserves_required_field_in_actual_payload(self):
        import io,json
        from unittest.mock import patch, MagicMock
        from knowledge_platform import synthesize
        from grounded_answer import grounded_answer
        target={"id":"synthetic:saffron","label":"Saffron Coil",
                "description":"A symbolic construction with unrecorded parameters."}
        pool={"query":"What limitations are recorded for Saffron Coil? Give its exact equation.",
              "results":[{"concept":target}]}
        raw=json.dumps({"concept_ids":[target["id"]]})
        response=MagicMock()
        response.__enter__.return_value=io.StringIO(json.dumps({"choices":[{"message":{"content":raw}}]}))
        with patch.dict("os.environ",{"KEUM_LLM_BASE_URL":"http://localhost:11434/v1","KEUM_LLM_MODEL":"test"}), \
             patch("knowledge_platform.urllib.request.urlopen",return_value=response) as call:
            result=grounded_answer(pool,lambda value:synthesize(value,selection_only=True))
        call.assert_called_once()
        payload=json.loads(call.call_args.args[0].data)
        hints=json.loads(payload["messages"][1]["content"])["request_analysis"]
        self.assertEqual(hints["version"],"compact_subject_and_field_hints.v5.1")
        self.assertEqual(hints["intent"],"specific_facts")
        self.assertEqual(hints["requested_fields"],[{"field":"formula"}])
        self.assertEqual(hints["missing_literal_fields"],["formula"])
        self.assertNotIn(target["id"],json.dumps(hints))
        self.assertEqual(result["selection_status"],"accepted")
        self.assertEqual(result["selected_concept_ids"],[target["id"]])
        self.assertEqual(result["effective_concept_ids"],[])
        self.assertEqual(result["selection_policy"]["reason"],"missing_explicit_requested_fact")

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
