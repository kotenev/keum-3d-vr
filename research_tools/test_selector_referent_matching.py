"""Exposed semantic contrasts for qualified diagram identification."""
import copy
import json
import unittest

from research_tools import selector_referent_matching as candidate
from research_tools.test_selector_literal_relations import context, synthetic_cases as literal_cases

DRAWING_QUERY = "Find a central drawing with an eye inside a triangle."


def synthetic_cases():
    cases = copy.deepcopy(literal_cases())
    for row in cases:
        row["expected_evidence_kind"] = None
        if row["id"] == "retained_registry_wording":
            row["expected_ids"] = ["synthetic:0"]
            row["expected_evidence_kind"] = "depiction_referent"
    rows = [
        ("depiction_en", DRAWING_QUERY, ["A central triangle with a picture of an eye."], ["synthetic:0"], "depiction_referent"),
        ("depiction_image", DRAWING_QUERY, ["A central triangle with an image of an eye."], ["synthetic:0"], "depiction_referent"),
        ("depiction_bearing", DRAWING_QUERY, ["A central triangle bearing an image of an eye."], ["synthetic:0"], "depiction_referent"),
        ("depiction_ru", "Ищу центральный знак композиции: глаз внутри треугольника. Какая запись описывает знак?", ["Центральный треугольник с изображением глаза."], ["synthetic:0"], "depiction_referent"),
        ("generic_with_is_not_depiction", DRAWING_QUERY, ["A central triangle with an eye."], [], "none"),
        ("depiction_reversed_roles", DRAWING_QUERY, ["A central eye with an image of a triangle."], [], "none"),
        ("depiction_missing_central", DRAWING_QUERY, ["A triangle with an image of an eye."], [], "none"),
        ("depiction_wrong_subject", DRAWING_QUERY, ["A central triangle with an image of a star."], [], "none"),
        ("depiction_wrong_host", DRAWING_QUERY, ["A central circle with an image of an eye."], [], "none"),
        ("depiction_modifier_mismatch", "Find a drawing with a red dot inside a blue circle.", ["A red circle with an image of a blue dot."], [], "none"),
        ("depiction_unknown_nouns", "Find a drawing with an amber bead inside an obsidian frame.", ["An obsidian frame with an image of an amber bead."], ["synthetic:0"], "depiction_referent"),
        ("depiction_exact_modifiers", "Find a drawing with a red dot inside a blue circle.", ["A blue circle with an image of a red dot."], ["synthetic:0"], "depiction_referent"),
        ("depiction_cannot_answer_literal_record_fact", "Find a record where an eye is inside a triangle.", ["A triangle with an image of an eye."], [], "none"),
        ("depiction_cannot_support_outside", "Find a drawing with an eye outside a triangle.", ["A triangle with an image of an eye."], [], "none"),
        ("depiction_cannot_support_negative", "Find a drawing with an eye not inside a triangle.", ["A triangle with an image of an eye."], [], "none"),
        ("depiction_ambiguous", DRAWING_QUERY, ["A central triangle with a picture of an eye.", "A central triangle with an image of an eye."], [], "none"),
        ("depiction_explicit_conflict", DRAWING_QUERY, ["A central triangle with an image of an eye. An eye is outside a central triangle."], [], "none"),
        ("depiction_negated_relation", DRAWING_QUERY, ["A central triangle with an image of an eye. An eye is not inside a central triangle."], [], "none"),
        ("depiction_modal_scope", DRAWING_QUERY, ["A central triangle with an image of an eye. The eye may be outside the triangle."], [], "none"),
        ("depiction_unrelated_caveat", DRAWING_QUERY, ["A central triangle with an image of an eye. Scientific validity is not established."], ["synthetic:0"], "depiction_referent"),
        ("depiction_quoted", DRAWING_QUERY, ['"A central triangle with an image of an eye."'], [], "none"),
        ("depiction_question", DRAWING_QUERY, ["A central triangle with an image of an eye?"], [], "none"),
        ("depiction_uncertain", DRAWING_QUERY, ["Perhaps a central triangle with an image of an eye."], [], "none"),
        ("depiction_negated", DRAWING_QUERY, ["No central triangle with an image of an eye."], [], "none"),
        ("depiction_truncated", DRAWING_QUERY, ["x" * 1200 + " A central triangle with an image of an eye."], [], "none"),
        ("depiction_conjunction_unparsed", DRAWING_QUERY, ["A central triangle with an image of an eye and a dot."], [], "none"),
        ("explicit_relation_precedence", DRAWING_QUERY, ["A central triangle with an image of an eye.", "An eye is inside a central triangle."], ["synthetic:1"], "literal_relation"),
    ]
    cases.extend({"id": key, "context": context(query, *descriptions), "expected_ids": expected,
                  "raw_ids": [f"synthetic:{len(descriptions) - 1}"], "expected_evidence_kind": kind}
                 for key, query, descriptions, expected, kind in rows)
    return cases


class ReferentMatchingTests(unittest.TestCase):
    def test_literal_and_depiction_contrasts(self):
        for case in synthetic_cases():
            with self.subTest(case=case["id"]):
                result, policy = candidate.apply_policy(case["context"], case["raw_ids"])
                self.assertEqual(result, case["expected_ids"])
                if case["expected_evidence_kind"]:
                    self.assertEqual(policy["selection_evidence_kind"], case["expected_evidence_kind"])
                if policy["selection_evidence_kind"] == "depiction_referent":
                    self.assertFalse(policy["topology_asserted"])
                self.assertFalse(policy["scientific_validation"])

    def test_order_and_ids_do_not_choose_a_winner(self):
        for case in synthetic_cases():
            with self.subTest(case=case["id"]):
                changed = copy.deepcopy(case["context"])
                mapping = {row["concept"]["id"]: f"different:{index + 89}" for index, row in enumerate(changed["results"])}
                for row in changed["results"]:
                    row["concept"]["id"] = mapping[row["concept"]["id"]]
                changed["results"].reverse()
                result, _ = candidate.apply_policy(changed, [mapping[key] for key in case["raw_ids"]])
                self.assertEqual(result, [mapping[key] for key in case["expected_ids"]])

    def test_rendered_depiction_match_does_not_assert_inside(self):
        ctx = context(DRAWING_QUERY, "A central triangle with an image of an eye.")
        result = candidate.answer(ctx, lambda _: '{"concept_ids":[]}')
        self.assertEqual(result["answer_status"], "qualified_registry_match")
        self.assertEqual(result["selected_concept_ids"], [])
        self.assertEqual(result["effective_concept_ids"], ["synthetic:0"])
        self.assertIn("not explicitly established", result["answer"])
        self.assertNotIn("inside", result["answer"])
        self.assertEqual(result["evidence"][0]["excerpt"], "A central triangle with an image of an eye.")

    def test_exact_named_classification_composes_without_extra_partial_title(self):
        ctx = context("К какой общей области отнесены Amber Ring Tower и Silver Ring Tower? Нужны обе записи.",
                      "Symbolic types. Term: Amber Ring Tower.", "Symbolic types. Term: Silver Ring Tower.",
                      "Other geometry. Term: Silver Ring.")
        for row, label in zip(ctx["results"], ("Amber Ring Tower", "Silver Ring Tower", "Silver Ring")):
            row["concept"]["label"] = label
        selected = ["synthetic:0", "synthetic:1", "synthetic:2"]
        result = candidate.answer(ctx, lambda _: json.dumps({"concept_ids": selected}))
        self.assertEqual(result["selected_concept_ids"], selected)
        self.assertEqual(result["effective_concept_ids"], ["synthetic:0", "synthetic:1"])
        self.assertFalse(result["selection_policy"]["topology_asserted"])

    def test_invalid_or_unavailable_selection_cannot_gain_success(self):
        ctx = context(DRAWING_QUERY, "A central triangle with an image of an eye.")
        from knowledge_platform import LLMUnavailable
        def unavailable(_):
            raise LLMUnavailable("No endpoint")
        for selector in (None, lambda _: "broken json", unavailable):
            result = candidate.answer(ctx, selector)
            self.assertFalse(result["extension_applied"])
            self.assertEqual(result["effective_concept_ids"], [])
        for raw in (["unknown:id"], ["synthetic:0", "synthetic:0"]):
            with self.assertRaises(ValueError):
                candidate.apply_policy(ctx, raw)

    def test_title_does_not_supply_depiction(self):
        ctx = context(DRAWING_QUERY, "A geometric drawing.")
        ctx["results"][0]["concept"]["label"] = "A central triangle with an image of an eye"
        self.assertEqual(candidate.apply_policy(ctx, ["synthetic:0"])[0], [])


if __name__ == "__main__":
    unittest.main()
