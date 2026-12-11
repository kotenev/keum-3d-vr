"""Versioned follow-up to the fresh v11 false abstention; no inference."""
from __future__ import annotations

import itertools
import unittest

from selection_policy import apply_selection_contract, glossary_name_scope, selection_contract, selector_request_hints
from knowledge_graph import preserve_named_results


RU = "Какие две словарные позиции отдельно называют проявление и деманифестацию в разделе символических циклов?"
EN = "Which two glossary entries separately name manifestation and de-manifestation in the symbolic cycles section?"


def record(cid, label, category="Символические циклы проявления, вдоха, выдоха и переходов."):
    return {"id": cid, "label": label, "description": category + " Термин: " + label + "."}


def context(query=RU, rows=None, scope=None):
    rows = rows if rows is not None else [record("opaque:a", "Manifestation"), record("opaque:b", "De-manifestation"),
                                         record("opaque:distractor", "Accretion")]
    return {"query": query, "results": [{"concept": row} for row in rows],
            "entity_scope": {"records": rows if scope is None else scope},
            "glossary_name_scope": glossary_name_scope(query, rows if scope is None else scope)}


class SeparateGlossaryEntriesTests(unittest.TestCase):
    def test_archived_v11_false_abstention_uses_unchanged_raw_bytes_and_context(self):
        from evaluate_selection import digest
        from evidence_tools.selector_policy_replay import load_sources
        from grounded_answer import evidence, grounded_answer
        from knowledge_graph import build, retrieve

        parent, reports = load_sources(source_release="v11")
        row = next(case for case in reports["bilingual_2026_12_04"]["cases"]
                   if case["id"] == "isolated-ai-20261204-050")
        self.assertEqual(parent["pipeline_exact"], 215)
        self.assertEqual(row["query"], RU)
        self.assertEqual(row["selected_ids"], [])
        self.assertEqual(row["effective_selected_ids"], [])
        ctx = retrieve(build(), row["query"], k=8)
        self.assertEqual([item["concept"]["id"] for item in ctx["results"]], row["retrieved_ids"])
        self.assertEqual(digest({"query": row["query"], "evidence": evidence(ctx)}),
                         row["selector_context_sha256"])
        result = grounded_answer(ctx, lambda _: row["selector_response"]["response"])
        self.assertEqual(result["selected_concept_ids"], row["selected_ids"])
        self.assertEqual(result["selection_status"], row["selection_status"])
        self.assertEqual(set(result["effective_concept_ids"]), set(row["expected_ids"]))
        self.assertEqual(result["selection_policy"]["reason"],
                         "complete_supported_separate_glossary_entries")

    def test_russian_empty_raw_selection_has_complete_textual_support(self):
        effective, audit = apply_selection_contract(context(), [])
        self.assertEqual(effective, ["opaque:a", "opaque:b"])
        self.assertEqual(audit["reason"], "complete_supported_separate_glossary_entries")
        self.assertEqual(audit["model_selected_ids"], [])
        self.assertEqual(len(audit["contract"]["subject_scope"]["literal_matches"]), 2)

    def test_english_forms_and_category_word_order(self):
        for query in (EN, EN.replace("de-manifestation", "demanifestation"),
                      EN.replace("de-manifestation", "de manifestation"),
                      EN.replace("in the symbolic cycles section", "in the section on symbolic cycles")):
            with self.subTest(query=query):
                self.assertEqual(apply_selection_contract(context(query), ["opaque:distractor"])[0],
                                 ["opaque:a", "opaque:b"])

    def test_permutation_and_renumbering_do_not_choose_a_rank_or_id(self):
        rows = [record("private:701", "Manifestation"), record("renumbered:12", "De-manifestation"),
                record("old-id:68", "Accretion")]
        for ordered in itertools.permutations(rows):
            self.assertEqual(apply_selection_contract(context(rows=list(ordered)), ["old-id:68"])[0],
                             ["private:701", "renumbered:12"])

    def test_grammar_applies_to_other_complete_titles_and_editorial_categories(self):
        rows = [record("x", "Alpha", "Editorial category: historical models."),
                record("y", "Beta", "Editorial category: historical models.")]
        query = "Which two registry records individually name Alpha and Beta in the historical models category?"
        self.assertEqual(apply_selection_contract(context(query, rows), [])[0], ["x", "y"])

    def test_missing_visible_target_is_not_fabricated(self):
        whole = context()["entity_scope"]["records"]
        ctx = context(rows=[whole[0], whole[2]], scope=whole)
        self.assertEqual(apply_selection_contract(ctx, [])[0], [])
        self.assertIsNone(selection_contract(ctx)["subject_scope"])

    def test_duplicate_alias_in_full_scope_blocks_completion_even_if_invisible(self):
        ctx = context()
        ctx["entity_scope"]["records"] = [*ctx["entity_scope"]["records"], record("hidden", "Проявление")]
        ctx["glossary_name_scope"] = glossary_name_scope(RU, ctx["entity_scope"]["records"])
        self.assertEqual(apply_selection_contract(ctx, [])[0], [])

    def test_complete_name_scan_is_required_even_when_visible_names_look_unique(self):
        ctx = context()
        del ctx["glossary_name_scope"]
        self.assertEqual(apply_selection_contract(ctx, [])[0], [])

    def test_real_name_scope_scans_outside_window_without_reordering_retrieval(self):
        rows = [record("a", "Manifestation"), record("b", "De-manifestation"), record("c", "Accretion")]
        graph = {"nodes": [{**row, "kind": "concept"} for row in rows], "edges": []}
        ranked = {"query": RU, "results": [{"concept": row} for row in reversed(rows)]}
        ctx = preserve_named_results(graph, ranked, k=3)
        self.assertEqual([r["concept"]["id"] for r in ctx["results"]], ["c", "b", "a"])
        self.assertEqual(apply_selection_contract(ctx, [])[0], ["a", "b"])
        graph["nodes"].append({**record("not-visible", "Манифестация"), "kind": "concept"})
        duplicate = preserve_named_results(graph, ranked, k=3)
        self.assertEqual([r["concept"]["id"] for r in duplicate["results"]], ["c", "b", "a"])
        self.assertEqual(apply_selection_contract(duplicate, [])[0], [])
        clipped = preserve_named_results({"nodes": graph["nodes"][:3], "edges": []}, ranked, k=2)
        self.assertEqual(apply_selection_contract(clipped, [])[0], [])

    def test_name_metadata_cannot_substitute_a_different_visible_title(self):
        ctx = context()
        ctx["results"][0]["concept"]["label"] = "Accretion"
        self.assertEqual(apply_selection_contract(ctx, [])[0], [])

    def test_longer_title_cannot_replace_the_requested_whole_entry(self):
        rows = [record("x", "Manifestation Transduction Sequence"), record("y", "De-manifestation")]
        self.assertEqual(apply_selection_contract(context(rows=rows), [])[0], [])

    def test_prefix_is_not_erased_and_one_record_cannot_supply_both_targets(self):
        ctx = context(rows=[record("x", "De-manifestation"), record("y", "Accretion")])
        self.assertEqual(apply_selection_contract(ctx, [])[0], [])
        same = context(EN.replace("and de-manifestation", "and manifestation"))
        self.assertEqual(apply_selection_contract(same, [])[0], [])

    def test_both_records_must_explicitly_belong_to_the_requested_category(self):
        for index in (0, 1):
            ctx = context()
            ctx["results"][index]["concept"]["description"] = "Editorial category: spatial geometry. Term: " + ctx["results"][index]["concept"]["label"] + "."
            self.assertEqual(apply_selection_contract(ctx, [])[0], [])

    def test_category_prefixes_and_exclusions_are_not_erased(self):
        for category in ("Category: non-symbolic cycles.", "Category: anti-symbolic cycles.",
                         "Category: experimental symbolic cycles.", "Category: symbolic cycles excluding this entry.",
                         "Category: symbolic cycles limited to Accretion.",
                         "Category: symbolic cycles after future reclassification.",
                         "Symbolic cycles only for another entry.",
                         "Категория: несимволические циклы.", "Категория: символические циклы, кроме этой записи."):
            rows = [record("x", "Manifestation", category), record("y", "De-manifestation", category)]
            with self.subTest(category=category):
                self.assertEqual(apply_selection_contract(context(rows=rows), [])[0], [])

    def test_term_marker_must_bind_the_current_title(self):
        for description in ("Символические циклы проявления.",
                            "Символические циклы проявления. Термин: Accretion.",
                            "Не символические циклы. Термин: Manifestation.",
                            "Symbolic cycles in another entry. Term: Manifestation."):
            ctx = context()
            ctx["results"][0]["concept"]["description"] = description
            self.assertEqual(apply_selection_contract(ctx, [])[0], [])

    def test_truncated_term_marker_does_not_supply_visible_evidence(self):
        ctx = context()
        ctx["results"][0]["concept"]["description"] = "Символические циклы " + "x" * 1300 + ". Термин: Manifestation."
        self.assertEqual(apply_selection_contract(ctx, [])[0], [])

    def test_other_section_unknown_or_reordered_topic_is_not_ignored(self):
        for topic in ("physical cycles", "cycles symbolic", "symbolic cycles and experimental evidence"):
            query = EN.replace("symbolic cycles", topic)
            self.assertEqual(apply_selection_contract(context(query), [])[0], [])

    def test_relations_negations_extra_subjects_and_extra_requested_facts_do_not_complete(self):
        queries = (EN.replace("two", "three"),
                   EN.replace("manifestation and", "manifestation or"),
                   EN.replace("manifestation and de-manifestation", "manifestation causes de-manifestation"),
                   EN.replace("manifestation and de-manifestation", "manifestation and de-manifestation and accretion"),
                   EN.replace("separately name", "do not separately name"),
                   EN[:-1] + "; give their measured frequency in hertz?",
                   EN[:-1] + " and their source page 400?",
                   EN[:-1] + " and?",
                   "Does manifestation cause de-manifestation in symbolic cycles?")
        for query in queries:
            with self.subTest(query=query):
                self.assertEqual(apply_selection_contract(context(query), [])[0], [])
                self.assertNotEqual((selection_contract(context(query))["subject_scope"] or {}).get("kind"),
                                    "separate_glossary_entries")

    def test_no_override_of_unrecognized_questions(self):
        query = "What physical experiment connects manifestation and de-manifestation?"
        ctx = context(query)
        self.assertIsNone(selection_contract(ctx)["subject_scope"])
        self.assertEqual(apply_selection_contract(ctx, ["opaque:distractor"])[0], ["opaque:distractor"])

    def test_request_hints_describe_scope_without_inserting_answers(self):
        hints = selector_request_hints(context())
        self.assertEqual(hints["selection_scope"], "separate_glossary_entries")
        self.assertNotIn("opaque:", repr(hints))
        self.assertNotIn("required_ids", hints)


if __name__ == "__main__":
    unittest.main()
