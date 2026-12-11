"""Synthetic contrast cases; development checks, not an independent holdout."""
import copy
import json
import unittest

from research_tools.selector_literal_relations import answer, apply_policy, requested_relation


def context(query, *descriptions):
    return {"query": query, "results": [{"concept": {"id": f"synthetic:{index}", "label": f"Synthetic drawing {index}",
                                                     "description": text}, "neighbors": []}
                                       for index, text in enumerate(descriptions)]}


QUERY = "Find a record where an eye is inside a triangle."


def synthetic_cases():
    # None of these fixtures is described as independently authored or hidden.
    rows = [
        ("en_direct", QUERY, ["An eye is inside a triangle.", "A circle contains a square."], ["synthetic:0"]),
        ("ru_direct", "Какая запись описывает глаз внутри треугольника?", ["Глаз находится внутри треугольника."], ["synthetic:0"]),
        ("contains_direction", QUERY, ["A triangle contains an eye."], ["synthetic:0"]),
        ("ru_contains", QUERY, ["Треугольник содержит глаз."], ["synthetic:0"]),
        ("inverted_word_order", QUERY, ["Inside a triangle is an eye."], ["synthetic:0"]),
        ("reversed_containment", QUERY, ["An eye contains a triangle."], []),
        ("outside", QUERY, ["An eye is outside a triangle."], []),
        ("negation", QUERY, ["An eye is not inside a triangle."], []),
        ("negated_contains", QUERY, ["A triangle does not contain an eye."], []),
        ("ru_negation", QUERY, ["Глаз не находится внутри треугольника."], []),
        ("contradictory_clauses", QUERY, ["An eye is inside a triangle. An eye is not inside a triangle."], []),
        ("contradictory_outside", QUERY, ["An eye is inside a triangle. An eye is outside a triangle."], []),
        ("unrelated_eye", QUERY, ["A triangle contains a star. An eye is inside a circle."], []),
        ("cooccurrence_is_not_containment", QUERY, ["A triangle with a picture of an eye."], []),
        ("retained_registry_wording", "Ищу центральный знак композиции: глаз находится внутри треугольника. Какая запись описывает этот знак?", ["Центральный треугольник с изображением глаза.", "Вложенная конструкция окружности, треугольника и квадрата."], []),
        ("multiple_matches", QUERY, ["An eye is inside a triangle.", "A triangle contains an eye."], []),
        ("modal", QUERY, ["An eye might be inside a triangle."], []),
        ("quoted_claim", QUERY, ['"An eye is inside a triangle."'], []),
        ("another_entity_modifier", "Find a record where a red dot is inside a blue circle.", ["A blue dot is inside a red circle."], []),
        ("exact_entity_modifiers", "Find a record where a red dot is inside a blue circle.", ["A red dot is inside a blue circle."], ["synthetic:0"]),
        ("explicit_outside_request", "Find a record where an eye is outside a triangle.", ["An eye is outside a triangle.", "An eye is inside a triangle."], ["synthetic:0"]),
        ("explicit_negative_request", "Find a record where an eye is not inside a triangle.", ["An eye is not inside a triangle.", "An eye is inside a triangle."], ["synthetic:0"]),
        ("unknown_nouns_literal", "Find a record where an amber bead is inside an obsidian frame.", ["An obsidian frame contains an amber bead."], ["synthetic:0"]),
        ("unresolved_modal_scope", QUERY, ["A triangle contains an eye. The eye may be outside the triangle."], []),
        ("unrelated_science_caveat", QUERY, ["A triangle contains an eye. Scientific validity is not established."], ["synthetic:0"]),
        ("conjunction_not_silently_discarded", QUERY, ["A triangle contains an eye and a dot."], []),
        ("beyond_visible_text", QUERY, ["x" * 1200 + " An eye is inside a triangle."], []),
        ("central_cue_preserved", "Find a central drawing with an eye inside a triangle.", ["A central triangle contains an eye."], ["synthetic:0"]),
        ("central_cue_missing", "Find a central drawing with an eye inside a triangle.", ["A triangle contains an eye."], []),
        ("central_contradiction", "Find a central drawing with an eye inside a triangle.", ["A central triangle contains an eye. A central triangle does not contain an eye."], []),
        ("ru_central_direct", "Ищу центральный знак композиции: глаз находится внутри треугольника. Какая запись описывает этот знак?", ["Центральный треугольник содержит глаз."], ["synthetic:0"]),
        ("ru_negative_request", "Какая запись описывает глаз не внутри треугольника?", ["Глаз не находится внутри треугольника."], ["synthetic:0"]),
        ("question_is_not_assertion", QUERY, ["An eye is inside a triangle?"], []),
        ("mutually_reversed_containment", QUERY, ["An eye is inside a triangle. A triangle is inside an eye."], []),
        ("possibility_is_not_assertion", QUERY, ["An eye can be inside a triangle."], []),
    ]
    return [{"id": key, "context": context(query, *descriptions), "expected_ids": expected,
             "raw_ids": [f"synthetic:{len(descriptions) - 1}"]} for key, query, descriptions, expected in rows]


class LiteralRelationsTests(unittest.TestCase):
    def test_synthetic_contrast_set(self):
        for case in synthetic_cases():
            with self.subTest(case=case["id"]):
                result, policy = apply_policy(case["context"], case["raw_ids"])
                self.assertEqual(result, case["expected_ids"])
                self.assertFalse(policy["scientific_validation"])
                self.assertIsNotNone(policy["relation_contract"])

    def test_source_order_and_identifier_values_do_not_choose_a_winner(self):
        for case in synthetic_cases():
            mapping = {row["concept"]["id"]: f"arbitrary-id-{index + 701}" for index, row in enumerate(case["context"]["results"])}
            changed = copy.deepcopy(case["context"])
            for row in changed["results"]:
                row["concept"]["id"] = mapping[row["concept"]["id"]]
            changed["results"].reverse()
            result, _ = apply_policy(changed, [mapping[key] for key in case["raw_ids"]])
            self.assertEqual(result, [mapping[key] for key in case["expected_ids"]])

    def test_titles_do_not_supply_description_relations(self):
        ctx = context(QUERY, "A geometric drawing with no stated containment.")
        ctx["results"][0]["concept"]["label"] = "Eye inside Triangle"
        self.assertEqual(apply_policy(ctx, ["synthetic:0"])[0], [])

    def test_unknown_grammar_preserves_baseline(self):
        query = "Why is the proposed eye drawing a scientific proof?"
        ctx = context(query, "A triangle contains an eye.")
        result, policy = apply_policy(ctx, ["synthetic:0"])
        self.assertIsNone(requested_relation(query))
        self.assertEqual(result, policy["baseline_effective_ids"])
        self.assertFalse(policy["changed_from_baseline"])

    def test_invalid_or_unavailable_model_responses_do_not_gain_success(self):
        from knowledge_platform import LLMUnavailable
        def unavailable(_):
            raise LLMUnavailable("No endpoint")
        ctx = context(QUERY, "A triangle contains an eye.")
        for select in (None, lambda _: "invalid JSON", unavailable):
            result = answer(ctx, select)
            self.assertFalse(result["extension_applied"])
            self.assertEqual(result["effective_concept_ids"], [])
        for raw in (["unknown:id"], ["synthetic:0", "synthetic:0"]):
            with self.assertRaises(ValueError):
                apply_policy(ctx, raw)

    def test_empty_valid_selection_can_complete_explicit_unique_relation(self):
        ctx = context(QUERY, "A triangle contains an eye.")
        result = answer(ctx, lambda _: json.dumps({"concept_ids": []}))
        self.assertEqual(result["selected_concept_ids"], [])
        self.assertEqual(result["effective_concept_ids"], ["synthetic:0"])
        self.assertEqual(result["evidence"][0]["excerpt"], "A triangle contains an eye.")


if __name__ == "__main__":
    unittest.main()
