import copy
import json
import unittest

from research_tools.keum_v22_selector import (answer, apply_policy, evaluate_captured,
                                            label_terms, locator, page_statements)
from research_tools.test_keum_v22_evidence import captured_fixture


def context(query, *records):
    return {"query": query, "results": [{"concept": {"id": cid, "label": label, "description": description}}
                                       for cid, label, description in records]}


def model(*ids):
    return lambda _context: json.dumps({"concept_ids": list(ids)})


class SelectorTests(unittest.TestCase):
    def test_named_classification_preserves_raw_selection_and_renders_only_source(self):
        ctx = context("What broader author-defined framework contains the entry called Amber Ring?",
                      ("test:subject", "Amber Ring", "A symbolic group in the fictional registry."),
                      ("test:neighbor", "Amber Rings", "A neighboring unrelated topic."))
        result = answer(ctx, model("test:neighbor"))
        self.assertEqual(result["selected_concept_ids"], ["test:neighbor"])
        self.assertEqual(result["effective_concept_ids"], ["test:subject"])
        self.assertIn("A symbolic group in the fictional registry.", result["answer"])
        self.assertNotIn("A neighboring unrelated topic.", result["answer"])
        self.assertFalse(result["selection_policy"]["scientific_validation"])

    def test_classification_is_not_independent_scientific_proof(self):
        ctx = context("What broader framework independently validates Amber Ring?",
                      ("test:subject", "Amber Ring", "A symbolic group."))
        result = answer(ctx, model())
        self.assertEqual(result["effective_concept_ids"], [])

    def test_ambiguous_and_missing_named_subjects_do_not_choose_a_winner(self):
        ctx = context("What broad framework contains Amber Ring?",
                      ("test:first", "Amber Ring", "First interpretation."),
                      ("test:second", "Amber Ring", "Second interpretation."))
        self.assertEqual(answer(ctx, model("test:first"))["effective_concept_ids"], [])
        ctx = context("What broad framework contains Amber Ring?",
                      ("test:other", "Other", "Visible other text."))
        ctx["entity_scope"] = {"records": [{"id": "test:missing", "label": "Amber Ring"}]}
        self.assertEqual(answer(ctx, model("test:other"))["effective_concept_ids"], [])

    def test_russian_classification_covers_both_complete_labels(self):
        ctx = context("К какой общей области отнесены Amber Ring и Silver Ring? Нужны обе записи.",
                      ("test:a", "Amber Ring", "Описание первой записи."),
                      ("test:b", "Silver Ring", "Описание второй записи."))
        self.assertEqual(answer(ctx, model("test:a"))["effective_concept_ids"], ["test:a", "test:b"])

    def test_missing_requested_doi_refuses_even_exact_named_subject(self):
        ctx = context("Amber Ring: provide the DOI of an independent replication.",
                      ("test:subject", "Amber Ring", "A proposed symbol, no study identifier supplied."),
                      ("test:other", "Unrelated experiment", "DOI 10.1234/other-study."))
        result = answer(ctx, model("test:subject"))
        self.assertEqual(result["effective_concept_ids"], [])
        self.assertEqual(result["selection_policy"]["reason"], "missing_literal_requested_doi")

    def test_doi_request_can_be_cancelled_and_presence_does_not_verify_replication(self):
        ctx = context("Give Amber Ring's registry description; DOI is not required.",
                      ("test:subject", "Amber Ring", "Stored description."))
        self.assertEqual(answer(ctx, model("test:subject"))["effective_concept_ids"], ["test:subject"])
        ctx = context("Provide the DOI for Amber Ring.",
                      ("test:subject", "Amber Ring", "DOI 10.1234/example."))
        result = answer(ctx, model("test:subject"))
        self.assertEqual(result["effective_concept_ids"], ["test:subject"])
        self.assertFalse(result["selection_policy"]["scientific_validation"])

    def test_full_conjunction_and_literal_page_select_unique_record(self):
        ctx = context("Find the record about wave reflection on printed page 17.",
                      ("test:wrong", "Wave propagation", "Printed page 17."),
                      ("test:right", "Wave reflection", "Printed page 17."))
        self.assertEqual(answer(ctx, model("test:wrong"))["effective_concept_ids"], ["test:right"])
        ctx["results"].reverse()
        self.assertEqual(answer(ctx, model())["effective_concept_ids"], ["test:right"])

    def test_russian_regular_inflection_uses_existing_bilingual_aliases(self):
        self.assertEqual(label_terms("распространении и отражении волн в жидкости"),
                         label_terms("propagation and reflection of liquid waves"))
        ctx = context("Ищу карточку о распространении и отражении волн в жидкости на странице 17.",
                      ("test:wave", "Propagation and reflection of liquid waves", "Печатная страница 17."))
        self.assertEqual(answer(ctx, model())["effective_concept_ids"], ["test:wave"])

    def test_ambiguous_missing_negated_or_truncated_pages_cannot_complete(self):
        for descriptions in [("Printed page 17.", "Printed page 17."),
                             ("Printed page unknown.", "Printed page 18."),
                             ("Not printed page 17.", "Printed page 18."),
                             ("x" * 1200 + " Printed page 17.", "Printed page 18.")]:
            ctx = context("Find the record about wave reflection on printed page 17.",
                          ("test:a", "Wave reflection", descriptions[0]),
                          ("test:b", "Wave reflection", descriptions[1]))
            self.assertEqual(answer(ctx, model("test:a"))["effective_concept_ids"], [])
        self.assertEqual(page_statements("No printed page 17 is known."), [])

    def test_status_lookup_requires_full_topic_and_literal_status_caveat(self):
        query = "How does the catalog qualify the scientific status of Example’s Plate IV on green emissions?"
        ctx = context(query,
                      ("test:target", "Example Plate IV: green emissions", "Scientific validity is not established."),
                      ("test:nearby", "Example Plate IV: blue emissions", "Scientific validity is not established."))
        self.assertEqual(answer(ctx, model())["effective_concept_ids"], ["test:target"])
        ctx["results"][0]["concept"]["description"] = "A plate with green lines."
        self.assertEqual(answer(ctx, model("test:target"))["effective_concept_ids"], [])

    def test_two_distinct_locators_require_both_pages(self):
        query = "Find both Example records: one linking green light with circles, and one linking blue light with squares. Which printed page is cited for each?"
        ctx = context(query,
                      ("test:left", "Example: green light and circles", "Printed page 9."),
                      ("test:right", "Example: blue light and squares", "Printed page 20."),
                      ("test:noise", "Example: blue squares", "Printed page 21."))
        self.assertEqual(answer(ctx, model("test:right"))["effective_concept_ids"], ["test:left", "test:right"])
        ctx["results"][0]["concept"]["description"] = "Page not specified."
        self.assertEqual(answer(ctx, model("test:right"))["effective_concept_ids"], [])

    def test_unrecognized_semantics_do_not_use_rank_as_answer(self):
        ctx = context("Find a central drawing with an eye inside a triangle.",
                      ("test:one", "Eye", "A separate eye."),
                      ("test:two", "Triangle", "A separate triangle."))
        self.assertIsNone(locator(ctx))
        self.assertEqual(answer(ctx, model())["effective_concept_ids"], [])

    def test_unavailable_invalid_and_unconfigured_responses_never_gain_policy_success(self):
        ctx = context("What broader framework contains Amber Ring?",
                      ("test:subject", "Amber Ring", "A stored description."))
        from knowledge_platform import LLMUnavailable
        def unavailable(_context):
            raise LLMUnavailable("No endpoint")
        for select in [None, lambda _: "invalid", unavailable]:
            result = answer(ctx, select)
            self.assertFalse(result["extension_applied"])
            self.assertEqual(result["effective_concept_ids"], [])

    def test_captured_evaluation_preserves_raw_and_checks_current_context_binding(self):
        graph, benchmark, report = captured_fixture()
        result = evaluate_captured(graph, benchmark, report)
        self.assertEqual(result["raw_exact_count"], 1)
        self.assertEqual(result["new_model_calls"], 0)
        self.assertEqual(result["cases"][0]["selector_response"], report["cases"][0]["selector_response"])
        self.assertFalse(result["independent_human_validation"])
        changed = copy.deepcopy(graph)
        changed["nodes"][0]["description"] = "Different source text."
        with self.assertRaises(ValueError):
            evaluate_captured(changed, benchmark, report)
        with self.assertRaises(ValueError):
            evaluate_captured(graph, benchmark, report, new_model_inference=True)

    def test_raw_validation_rejects_unknown_and_duplicate_ids(self):
        ctx = context("What framework contains Amber Ring?", ("test:a", "Amber Ring", "Description."))
        for ids in [["test:missing"], ["test:a", "test:a"]]:
            with self.assertRaises(ValueError):
                apply_policy(ctx, ids)


if __name__ == "__main__":
    unittest.main()
