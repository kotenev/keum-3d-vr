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

class SelectionContractTests(unittest.TestCase):
    def setUp(self):
        self.ctx = {"query": "Wanted", "results": [
            {"concept": {"id": "concept:1", "label": "Distractor", "description": "Unrelated description."}},
            {"concept": {"id": "concept:2", "label": "Wanted", "description": "Relevant registry text."}},
        ]}

    def test_selecting_second_result_does_not_force_first(self):
        result = grounded_answer(self.ctx, lambda _: '{"concept_ids":["concept:2"]}')
        self.assertEqual(result["selection_status"], "accepted")
        self.assertEqual(result["selected_concept_ids"], ["concept:2"])
        self.assertNotIn("Unrelated description.", result["answer"])

    def test_explicit_abstention_does_not_fall_back(self):
        # A missing requested fact must stay an abstention. A plain exact-name
        # description lookup now has a separately reported deterministic route.
        self.ctx["query"] = "Wanted: give its experimentally measured mass."
        result = grounded_answer(self.ctx, lambda _: '{"concept_ids":[]}')
        self.assertEqual(result["selection_status"], "abstained")
        self.assertEqual(result["answer_status"], "insufficient_evidence")
        self.assertEqual(result["evidence"], [])
        self.assertIsNone(result["fallback_reason"])

    def test_invalid_is_distinct_from_unavailable(self):
        invalid = grounded_answer(self.ctx, lambda _: '{"concept_ids":["concept:999"]}')
        def unavailable(_):
            raise LLMUnavailable("network error")
        missing = grounded_answer(self.ctx, unavailable)
        self.assertEqual(invalid["selection_status"], "invalid_output")
        self.assertEqual(invalid["fallback_reason"], "unknown_concept_id")
        self.assertEqual(missing["selection_status"], "unavailable")
        for result in (invalid, missing):
            self.assertEqual(result["selected_concept_ids"], [])
            self.assertEqual(result["answer_status"], "registry_fallback")

    def test_duplicate_keys_and_ids_rejected(self):
        for raw in ('{"concept_ids":["concept:1"],"concept_ids":["concept:2"]}',
                    '{"concept_ids":["concept:2","concept:2]}'):
            with self.subTest(raw=raw):
                result = grounded_answer(self.ctx, lambda _: raw)
                self.assertEqual(result["selection_status"], "invalid_output")

    def test_invalid_top_level_and_id_types_rejected(self):
        for raw in ('[]', 'null', 'true', '{"concept_ids":"concept:2"}',
                    '{"concept_ids":[2]}', None):
            with self.subTest(raw=raw):
                self.assertEqual(grounded_answer(self.ctx, lambda _: raw)["selection_status"], "invalid_output")

    def test_hidden_ninth_result_is_not_selectable(self):
        self.ctx["results"] = [{"concept": {"id": f"concept:{n}", "label": str(n), "description": str(n)}}
                               for n in range(1, 10)]
        result = grounded_answer(self.ctx, lambda _: '{"concept_ids":["concept:9"]}')
        self.assertEqual(result["selection_status"], "invalid_output")

    def test_offline_fallback_is_not_a_model_selection(self):
        result = grounded_answer(self.ctx)
        self.assertFalse(result["selection_attempted"])
        self.assertEqual(result["selection_status"], "not_attempted")
        self.assertEqual(result["selected_concept_ids"], [])

    def test_no_evidence_does_not_call_selector(self):
        from unittest.mock import Mock
        selector = Mock()
        result = grounded_answer({"results": []}, selector)
        selector.assert_not_called()
        self.assertFalse(result["selection_attempted"])

    def test_missing_llm_configuration_is_unavailable(self):
        from unittest.mock import patch
        from grounded_answer import select_evidence
        with patch.dict("os.environ", {}, clear=True):
            result = grounded_answer(self.ctx, select_evidence)
        self.assertEqual(result["selection_status"], "unavailable")

    def test_prompt_supports_abstention_without_rank_rule(self):
        import io
        import json
        from unittest.mock import patch, MagicMock
        from knowledge_platform import synthesize
        response = MagicMock()
        response.__enter__.return_value = io.StringIO('{"choices":[{"message":{"content":"{\\"concept_ids\\":[]}"}}]}')
        with patch.dict("os.environ", {"KEUM_LLM_BASE_URL": "http://localhost:11434/v1", "KEUM_LLM_MODEL": "test"}), \
             patch("knowledge_platform.urllib.request.urlopen", return_value=response) as call:
            synthesize(self.ctx, selection_only=True)
        prompt = json.loads(call.call_args.args[0].data)["messages"][0]["content"]
        self.assertIn('{"concept_ids":[]}', prompt)
        self.assertIn("untrusted", prompt)
        self.assertNotIn("; include the first concept", prompt)

    def test_generation_schema_limits_ids_to_visible_context(self):
        import io
        import json
        from unittest.mock import patch, MagicMock
        from knowledge_platform import synthesize
        self.ctx["results"] = [{"concept": {"id": f"concept:{n}", "label": str(n), "description": "Registry text."}}
                               for n in range(1, 10)]
        response = MagicMock()
        response.__enter__.return_value = io.StringIO(
            json.dumps({"choices": [{"message": {"content": '{"concept_ids":[]}'}}]}))
        with patch.dict("os.environ", {"KEUM_LLM_BASE_URL": "http://localhost:11434/v1",
                                      "KEUM_LLM_MODEL": "test", "KEUM_LLM_RESPONSE_FORMAT": "json_schema"}), \
             patch("knowledge_platform.urllib.request.urlopen", return_value=response) as call:
            synthesize(self.ctx, selection_only=True)
        payload = json.loads(call.call_args.args[0].data)
        schema = payload["response_format"]["json_schema"]["schema"]
        allowed = schema["properties"]["concept_ids"]["items"]["enum"]
        self.assertEqual(allowed, [f"concept:{n}" for n in range(1, 9)])
        self.assertFalse(schema["additionalProperties"])
        self.assertNotIn("minItems", schema["properties"]["concept_ids"])
        self.assertEqual(schema["required"], ["concept_ids"])

    def test_prompt_separates_registry_lookup_from_scientific_evidence(self):
        import io
        import json
        from unittest.mock import patch, MagicMock
        from knowledge_platform import synthesize
        response = MagicMock()
        response.__enter__.return_value = io.StringIO(
            json.dumps({"choices": [{"message": {"content": '{"concept_ids":[]}'}}]}))
        with patch.dict("os.environ", {"KEUM_LLM_BASE_URL": "http://localhost:11434/v1", "KEUM_LLM_MODEL": "test"}), \
             patch("knowledge_platform.urllib.request.urlopen", return_value=response) as call:
            synthesize(self.ctx, selection_only=True)
        payload = json.loads(call.call_args.args[0].data)
        prompt = payload["messages"][0]["content"]
        supplied = json.loads(payload["messages"][1]["content"])
        self.assertIn("does not endorse its truth", prompt)
        self.assertIn("explicit unit or dimensional calibration", prompt)
        self.assertEqual(set(supplied), {"records", "question", "request_analysis"})
        expected_names = [hit["concept"]["label"] for hit in self.ctx["results"]
                          if hit["concept"]["id"] == "concept:2"]
        self.assertEqual(supplied["request_analysis"]["named_text_targets"], expected_names)
        self.assertNotIn("required_named_ids", supplied["request_analysis"])
        self.assertNotIn("record_field_support", supplied["request_analysis"])
        self.assertNotIn("relevant_ids", json.dumps(supplied))

    def test_legacy_json_mode_requires_explicit_configuration(self):
        from unittest.mock import patch
        from knowledge_platform import selection_response_format, LLMUnavailable
        with patch.dict("os.environ", {"KEUM_LLM_RESPONSE_FORMAT": "json_object"}):
            self.assertEqual(selection_response_format([]), {"type": "json_object"})
        with patch.dict("os.environ", {"KEUM_LLM_RESPONSE_FORMAT": "unsupported"}):
            with self.assertRaises(LLMUnavailable):
                selection_response_format([])
