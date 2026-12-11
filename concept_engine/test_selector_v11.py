"""Archived v10 residual replay and synthetic v11 scope counterexamples.

These are exposed regressions, never an independent holdout or new inference.
The seven archived responses, gold and descriptions are read without changes.
"""
import json
from pathlib import Path
import unittest

from grounded_answer import grounded_answer
from selection_policy import selection_contract, selector_request_hints


ROOT = Path(__file__).resolve().parents[1]


def record(cid, label, description):
    return {"id": cid, "label": label, "description": description}


def context(query, *records):
    return {"query": query, "results": [{"concept": item} for item in records]}


def select(pool, *ids):
    return grounded_answer(pool, lambda _: json.dumps({"concept_ids": list(ids)}))


class ArchivedResidualTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        review = ROOT / "data/selector_v10_residual_review_2026-12-07/remaining-errors-review.json"
        cls.cases = json.loads(review.read_text(encoding="utf-8"))["cases"]
        cls.catalog = {"concept:" + str(row["id"]): record(
            "concept:" + str(row["id"]), row["name"], row["description"])
            for row in json.loads((ROOT / "data/catalog.json").read_text(encoding="utf-8"))}

    def test_all_seven_actual_raw_responses_repair_pipeline_only(self):
        self.assertEqual(len(self.cases), 7)
        for case in self.cases:
            with self.subTest(case=case["id"]):
                pool = context(case["query"], *(self.catalog[cid] for cid in case["visible_ids"]))
                raw = case["raw_response"]["response"]
                result = grounded_answer(pool, lambda _: raw)
                self.assertEqual(result["selected_concept_ids"], case["raw_selected_ids"])
                self.assertEqual(result["selection_status"], case["selection_status"])
                self.assertEqual(set(result["effective_concept_ids"]),
                                 set(case["expected_ids_from_unchanged_ai_gold"]))
                self.assertTrue(result["selection_policy"]["changed"])
                self.assertEqual(result["answer_status"], "policy_grounded_selection")
                self.assertIn("not independent scientific verification", result["answer"])

    def test_reordering_and_opaque_renumbering_preserve_all_seven_outcomes(self):
        for case in self.cases:
            for shift in (0, 3):
                with self.subTest(case=case["id"], shift=shift):
                    ids = case["visible_ids"][shift:] + case["visible_ids"][:shift]
                    ids.reverse()
                    mapping = {cid: "opaque:" + str(701 + index * 29) for index, cid in enumerate(ids)}
                    rows = [{**self.catalog[cid], "id": mapping[cid]} for cid in ids]
                    raw = [mapping[cid] for cid in case["raw_selected_ids"]]
                    result = select(context(case["query"], *rows), *raw)
                    self.assertEqual(result["selected_concept_ids"], raw)
                    self.assertEqual(set(result["effective_concept_ids"]),
                                     {mapping[cid] for cid in case["expected_ids_from_unchanged_ai_gold"]})

    def test_hints_expose_scope_without_ids_or_repeated_evidence(self):
        for case in self.cases:
            with self.subTest(case=case["id"]):
                rows = [self.catalog[cid] for cid in case["visible_ids"]]
                hints = selector_request_hints(context(case["query"], *rows))
                self.assertIn("selection_scope", hints)
                serialized = json.dumps(hints, ensure_ascii=False)
                for row in rows:
                    self.assertNotIn(row["id"], serialized)
                    self.assertNotIn(row["description"], serialized)


class IndependentAdversarialReviewTests(unittest.TestCase):
    def test_initial_independent_adversarial_probes_are_preserved_and_guarded(self):
        path = ROOT / "data/selector_v11_validation_2026-12-08/adversarial-review-initial.json"
        initial = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(initial["case_count"], 30)
        self.assertEqual(initial["unexpected_overrides"], 27)
        for case in initial["cases"]:
            with self.subTest(case=case["id"]):
                pool = context(case["query"], *case["records"])
                result = select(pool, *case["policy_input_selected_ids"])
                self.assertEqual(result["effective_concept_ids"], case["expected_effective_ids"])
                self.assertIsNone(result["selection_policy"]["contract"]["subject_scope"])


class TopicPageScopeTests(unittest.TestCase):
    def setUp(self):
        self.target = record("opaque:water", "River Atlas: propagation and reflection of liquid waves",
                             "A source illustration, printed page 73. A diagram of liquid waves.")
        self.neighbor = record("opaque:light", "River Atlas: spectral chemistry",
                               "The same source illustration, printed page 73. A different topic.")

    def test_bilingual_joint_topic_and_page_repair_refusal_and_extra_neighbor(self):
        for query in (
                "Find the source card about propagation and reflection of liquid waves on printed page 73.",
                "Ищу источниковедческую карточку о распространении и отражении волн в жидкости на печатной странице 73. Какая запись соответствует?",
                "Где находится карточка по распространению и отражению волн в жидкости, привязанная к печатной странице 73?"):
            # The last inflected word is intentionally outside the bounded
            # vocabulary: it must not be silently stemmed into an answer.
            with self.subTest(query=query):
                pool = context(query, self.neighbor, self.target)
                result = select(pool)
                if "распространению" in query:
                    self.assertEqual(result["effective_concept_ids"], [])
                    continue
                self.assertEqual(result["effective_concept_ids"], [self.target["id"]])
                self.assertEqual(result["selected_concept_ids"], [])
                result = select(pool, self.neighbor["id"], self.target["id"])
                self.assertEqual(result["effective_concept_ids"], [self.target["id"]])

    def test_no_completion_for_wrong_page_missing_modifier_or_wrong_source_scope(self):
        query = "Find the card about propagation and reflection of liquid waves on printed page 73."
        for row in (
                {**self.target, "description": "Printed page 74."},
                {**self.target, "label": "River Atlas: propagation of liquid waves"},
                {**self.target, "description": "Figure 73. Source file: image73.png. Printed page 74."},
                {**self.target, "description": "The printed page 73 is not recorded for this entry."},
                {**self.target, "description": "Printed page 73 was erroneously assigned to this entry."},
                {**self.target, "description": "Example: another entry is on printed page 73."},
                {**self.target, "description": "x " * 650 + "Printed page 73."}):
            with self.subTest(row=row):
                result = select(context(query, row, self.neighbor))
                self.assertEqual(result["effective_concept_ids"], [])
                self.assertFalse(result["selection_policy"]["changed"])

    def test_duplicate_complete_matches_are_not_resolved_by_rank(self):
        duplicate = {**self.target, "id": "opaque:duplicate"}
        pool = context("Find the card about propagation and reflection of liquid waves on printed page 73.",
                       self.target, duplicate)
        self.assertEqual(select(pool)["effective_concept_ids"], [])
        self.assertIsNone(selection_contract(pool)["subject_scope"])

    def test_topic_and_page_contract_generalizes_to_unlisted_vocabulary(self):
        target = record("opaque:arcs", "Notebook: cobalt arcs and amber rings", "Printed page 25.")
        neighbor = record("opaque:ring", "Notebook: amber rings", "Printed page 25.")
        pool = context("Find the card about cobalt arcs and amber rings on printed page 25.", neighbor, target)
        self.assertEqual(select(pool)["effective_concept_ids"], [target["id"]])

    def test_direct_source_prefix_accepts_optional_article_without_expanding_scope(self):
        query = "Find the card about jade prism cycles on printed page 73."
        for prefix in ("Source illustration", "A source illustration", "The source record"):
            with self.subTest(prefix=prefix):
                target = record("opaque:jade", "Archive Note: jade prism cycles", prefix + ", printed page 73.")
                self.assertEqual(select(context(query, target))["effective_concept_ids"], [target["id"]])
        for description in ("Adjacent source illustration, printed page 73.",
                            "Source illustration, printed page 73 is unavailable.",
                            "Source illustration, printed page 73 is erroneous."):
            with self.subTest(description=description):
                target = record("opaque:jade", "Archive Note: jade prism cycles", description)
                self.assertEqual(select(context(query, target))["effective_concept_ids"], [])

    def test_exact_named_subject_cannot_borrow_page_or_status_from_longer_title(self):
        target = record("opaque:exact", "Cobalt Arc", "Source details and scientific status are unrecorded.")
        longer = record("opaque:longer", "Cobalt Arc study", "Printed page 25. Scientific validity is not established.")
        for query in ("Find the card about Cobalt Arc on printed page 25.",
                      "How does the catalog describe the scientific status of Cobalt Arc?"):
            for visible in ((target, longer), (longer,)):
                with self.subTest(query=query, visible=len(visible)):
                    pool = context(query, *visible)
                    pool["entity_scope"] = {"records": [{"id": target["id"], "label": target["label"]}]}
                    self.assertIsNone(selection_contract(pool)["subject_scope"])
                    self.assertEqual(select(pool)["effective_concept_ids"], [])

    def test_extra_requests_negation_and_relational_modifiers_are_not_discarded(self):
        for query in (
                "Find the card about propagation and reflection of liquid waves on printed page 73 and prove its scientific truth.",
                "Find the card about propagation and reflection of liquid waves on printed page 73. Give its measured magnetic field in teslas.",
                "Do not find the card about propagation and reflection of liquid waves on printed page 73.",
                "Find the card about propagation without reflection of liquid waves on printed page 73.",
                "Find the card about propagation and reflection of liquid waves before printed page 73."):
            with self.subTest(query=query):
                result = select(context(query, self.target))
                self.assertEqual(result["effective_concept_ids"], [])
                self.assertFalse(result["selection_policy"]["changed"])

    def test_spectral_lookup_requires_entire_topic_not_shared_page(self):
        target = record("arbitrary:chemistry", "Notebook: spectral chemistry and Fraunhofer lines",
                        "Печатная страница 89.")
        other = record("arbitrary:spectrum", "Notebook: solar spectrum figure 8", "Печатная страница 89.")
        pool = context("Где находится карточка по спектральной химии и линиям Фраунгофера, привязанная к печатной странице 89?",
                       other, target)
        result = select(pool, other["id"], target["id"])
        self.assertEqual(result["effective_concept_ids"], [target["id"]])


class NamedClassificationScopeTests(unittest.TestCase):
    def setUp(self):
        self.target = record("opaque:member", "Twin Amber Gates", "Авторские символические матрицы. Термин: Twin Amber Gates.")
        self.neighbor = record("opaque:neighbor", "Amber Gates", "Авторская модель уровней. Термин: Amber Gates.")

    def test_bilingual_category_selects_named_member_preserving_raw(self):
        for query in (
                "What broader author-defined framework contains the entry called Twin Amber Gates?",
                "In the catalog, what broad symbolic subject does the Twin Amber Gates entry belong to?",
                "What kind of proposed structures does the catalog associate with the entry titled Twin Amber Gates?",
                "К какой категории в каталоге относится запись Twin Amber Gates?",
                "К какому разделу в реестре относится карточка Twin Amber Gates?"):
            with self.subTest(query=query):
                result = select(context(query, self.neighbor, self.target), self.neighbor["id"])
                self.assertEqual(result["selected_concept_ids"], [self.neighbor["id"]])
                self.assertEqual(result["effective_concept_ids"], [self.target["id"]])
                self.assertEqual(result["selection_policy"]["reason"], "complete_supported_named_entry_classification")

    def test_category_contract_does_not_create_new_parent_or_complete_refusal(self):
        query = "What broader framework contains the entry called Twin Amber Gates?"
        result = select(context(query, self.target, self.neighbor))
        self.assertEqual(result["effective_concept_ids"], [])
        self.assertFalse(result["selection_policy"]["changed"])
        for query in (
                "Which separate parent record contains the entry called Twin Amber Gates?",
                "What graph edge connects Twin Amber Gates to Amber Gates?",
                "Does the framework of Twin Amber Gates cause Amber Gates?",
                "К какой категории относится запись Twin Amber Gates и каков её измеренный заряд в кулонах?",
                "What broader framework contains the entry called Twin Amber Gates? Give its original publication."):
            with self.subTest(query=query):
                pool = context(query, self.target, self.neighbor)
                self.assertIsNone(selection_contract(pool)["subject_scope"])
                self.assertEqual(select(pool)["effective_concept_ids"], [])

    def test_category_requires_literal_member_metadata(self):
        query = "What broader framework contains the entry called Twin Amber Gates?"
        for description in ("Only a title is recorded.", "Unknown category. Term: Twin Amber Gates.",
                            "No category provided. Term: Twin Amber Gates.",
                            "Example: another entry belongs to a symbolic model. Term: Twin Amber Gates.",
                            "A symbolic matrix. Term: Some Other Entry."):
            with self.subTest(description=description):
                pool = context(query, {**self.target, "description": description}, self.neighbor)
                self.assertIsNone(selection_contract(pool)["subject_scope"])

    def test_duplicate_or_nonvisible_named_member_does_not_activate_scope(self):
        query = "What broader framework contains the entry called Twin Amber Gates?"
        duplicate = {**self.target, "id": "opaque:duplicate"}
        self.assertIsNone(selection_contract(context(query, self.target, duplicate))["subject_scope"])
        pool = context(query, self.neighbor)
        pool["entity_scope"] = {"records": [{"id": self.target["id"], "label": self.target["label"]}]}
        self.assertIsNone(selection_contract(pool)["subject_scope"])


class RecordedStatusScopeTests(unittest.TestCase):
    def setUp(self):
        self.target = record("opaque:plate", "Parker Plate II: historical magnetic color emissions",
                             "A historical symbolic assertion; scientific validity is not established.")
        self.neighbor = record("opaque:neighbor", "Parker Plate II: colored rings",
                               "Scientific validity is not established.")

    def test_bilingual_status_qualification_repairs_refusal_without_endorsement(self):
        for query in (
                "How does the catalog qualify the scientific status of Parker’s Plate II on magnetic color emissions?",
                "Как каталог характеризует научный статус Parker Plate II magnetic color emissions?"):
            with self.subTest(query=query):
                result = select(context(query, self.neighbor, self.target))
                self.assertEqual(result["selected_concept_ids"], [])
                self.assertEqual(result["effective_concept_ids"], [self.target["id"]])
                self.assertIn("not established", result["answer"])
                self.assertIn("not independent scientific verification", result["answer"])

    def test_status_quote_does_not_invent_missing_negated_or_hypothetical_qualification(self):
        query = "How does the catalog describe the scientific status of Parker Plate II on magnetic color emissions?"
        for description in (
                "Scientific status is unknown.", "A historic diagram, with no qualification recorded.",
                "Another entry: scientific validity is established.",
                "The catalog does not say scientific validity is established.",
                "It is not true that scientific validity is established.",
                "If scientific validity is established, the model could be used.",
                "The author claims scientific validity is established.",
                "x " * 650 + "Scientific validity is not established."):
            with self.subTest(description=description):
                result = select(context(query, {**self.target, "description": description}, self.neighbor))
                self.assertEqual(result["effective_concept_ids"], [])
                self.assertFalse(result["selection_policy"]["changed"])

    def test_status_request_cannot_hide_actual_experimental_or_measured_demand(self):
        prefix = "How does the catalog qualify the scientific status of Parker Plate II on magnetic color emissions"
        for suffix in (" and prove it experimentally?", "? Give the measured magnetic field in teslas.",
                       "? Provide the confidence interval.", "? Give its original author and year of creation."):
            with self.subTest(suffix=suffix):
                pool = context(prefix + suffix, self.target)
                self.assertIsNone(selection_contract(pool)["subject_scope"])
                self.assertEqual(select(pool)["effective_concept_ids"], [])


class ComparisonContextScopeTests(unittest.TestCase):
    def setUp(self):
        self.model = record("opaque:model", "Amber Crystal Model", "Symbolic structural patterns. Term: Amber Crystal Model.")
        self.analogy = record("opaque:analogy", "Mirror Illustration", "A symbolic analogy between body and cosmos.")
        self.seed = record("opaque:seed", "Kernel Diagram", "Seed atoms are elements of the Amber Crystal Model.")
        self.query = ("For a comparison of body imagery, which records describe the body-cosmos analogy "
                      "and seed atoms within the Amber Crystal Model model?")

    def test_context_only_model_is_pruned_after_both_components_are_selected(self):
        pool = context(self.query, self.model, self.analogy, self.seed)
        result = select(pool, self.model["id"], self.seed["id"], self.analogy["id"])
        self.assertEqual(result["selected_concept_ids"], [self.model["id"], self.seed["id"], self.analogy["id"]])
        self.assertEqual(result["effective_concept_ids"], [self.seed["id"], self.analogy["id"]])
        self.assertEqual(result["selection_policy"]["reason"], "exclude_context_only_model_record")
        scope = result["selection_policy"]["contract"]["subject_scope"]
        self.assertEqual(scope["qualifier_scope"], "final_conjunct_only_no_inferred_membership_for_other_components")
        self.assertNotIn(self.model["label"], result["evidence"][1]["excerpt"])

    def test_russian_component_and_model_scope(self):
        analogy = {**self.analogy, "description": "Символическая аналогия тела и космоса."}
        seed = {**self.seed, "description": "Seed Atoms как элементы модели Amber Crystal Model."}
        pool = context("Какие карточки описывают аналогию тела и космоса и seed atoms в модели Amber Crystal Model?",
                       self.model, analogy, seed)
        # An internal Russian conjunction is genuinely ambiguous to the
        # bounded two-component parser; it must not guess a partition.
        self.assertIsNone(selection_contract(pool)["subject_scope"])
        pool["query"] = "Какие карточки описывают body-cosmos analogy и seed atoms в модели Amber Crystal Model?"
        self.assertEqual(set(select(pool, self.model["id"], analogy["id"], seed["id"])["effective_concept_ids"]),
                         {analogy["id"], seed["id"]})

    def test_no_completion_or_pruning_when_selected_set_omits_requested_component(self):
        pool = context(self.query, self.model, self.analogy, self.seed)
        for selected in ((), (self.model["id"],), (self.model["id"], self.analogy["id"])):
            with self.subTest(selected=selected):
                result = select(pool, *selected)
                self.assertEqual(result["effective_concept_ids"], list(selected))
                self.assertFalse(result["selection_policy"]["changed"])

    def test_no_scope_inference_from_unrelated_negated_or_outside_model_clause(self):
        for description in (
                "Another model has seed atoms; Amber Crystal Model is mentioned elsewhere.",
                "Seed atoms are not elements of the Amber Crystal Model.",
                "Seed atoms exist outside the Amber Crystal Model.",
                "Seed atoms. Amber Crystal Model is a separate entry."):
            with self.subTest(description=description):
                pool = context(self.query, self.model, self.analogy, {**self.seed, "description": description})
                self.assertIsNone(selection_contract(pool)["subject_scope"])

    def test_first_component_requires_direct_description_not_mention_or_rejected_claim(self):
        query = "Which records describe green spiral tracks and copper seed loops within the Kestrel Framework model?"
        model = record("s:model", "Kestrel Framework", "A synthetic model with separate component notes.")
        second = record("s:second", "Loop Note", "Copper seed loops are elements of the Kestrel Framework.")
        for description in (
                "If green spiral tracks exist, they are qualitative paths.",
                "The adjacent drawing describes green spiral tracks.",
                "The rejected claim describes green spiral tracks.",
                "Green spiral tracks are absent.",
                "The term green spiral tracks appears only in the title.",
                "Green spiral tracks were removed from the diagram."):
            with self.subTest(description=description):
                first = record("s:first", "Track Note", description)
                pool = context(query, model, first, second)
                result = select(pool, model["id"], first["id"], second["id"])
                self.assertEqual(result["effective_concept_ids"], [model["id"], first["id"], second["id"]])
                self.assertIsNone(result["selection_policy"]["contract"]["subject_scope"])

    def test_duplicate_component_sources_or_explicitly_both_scoped_are_not_guessed(self):
        pool = context(self.query, self.model, self.analogy, self.seed, {**self.analogy, "id": "opaque:duplicate"})
        self.assertIsNone(selection_contract(pool)["subject_scope"])
        pool = context(self.query.replace("seed atoms within", "seed atoms both within"), self.model, self.analogy, self.seed)
        self.assertIsNone(selection_contract(pool)["subject_scope"])

    def test_additional_fact_requirement_keeps_original_refusal_guards(self):
        pool = context(self.query + " Give the measured electric field in volts per meter.",
                       self.model, self.analogy, self.seed)
        result = select(pool, self.model["id"], self.analogy["id"], self.seed["id"])
        self.assertEqual(result["effective_concept_ids"], [])
        self.assertEqual(result["selection_policy"]["reason"], "missing_explicit_requested_fact")

    def test_comparison_contract_generalizes_beyond_body_and_seed_vocabulary(self):
        left = record("opaque:loop", "Loop Diagram", "A radial loop illustration.")
        right = record("opaque:grid", "Grid Diagram", "A spiral grid in the Amber Crystal Model.")
        pool = context("Which records describe the radial loop and spiral grid within the Amber Crystal Model model?",
                       left, self.model, right)
        self.assertEqual(set(select(pool, left["id"], self.model["id"], right["id"])["effective_concept_ids"]),
                         {left["id"], right["id"]})


if __name__ == "__main__":
    unittest.main()
