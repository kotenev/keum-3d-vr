"""Synthetic retrieval regressions, with no KEUM IDs or evaluation answers."""
import copy
import unittest
from knowledge_graph import retrieve
from lexical_retrieval import terms
from grounded_answer import evidence, grounded_answer


def node(identifier, label, description):
    return {"id": identifier, "kind": "concept", "label": label, "description": description}


class BilingualRetrievalTests(unittest.TestCase):
    def test_russian_inflections_and_rare_terms_outrank_repeated_boilerplate(self):
        nodes = [node("unseen:oak", "Oak model", "Построение диаграмм с дополнительными столбцами.")]
        nodes += [node(f"unseen:noise{i}", f"Other {i}", "Это запись каталога с описанием модели и общей схемы.")
                  for i in range(30)]
        result = retrieve({"nodes": nodes, "edges": []}, "Нужна запись о дополнительных столбцах на диаграммах.")
        self.assertEqual(result["results"][0]["concept"]["id"], "unseen:oak")

    def test_cross_language_number_and_geometry_hints_apply_to_arbitrary_labels(self):
        nodes = [node("test:coils", "Seventeen vertical spiral rings", "A symbolic design."),
                 node("test:table", "Horizontal rings", "A diagram."),
                 node("test:stack", "Three vertical blocks", "A drawing.")]
        result = retrieve({"nodes": nodes, "edges": []}, "Семнадцать вертикальных спиральных колец")
        self.assertEqual(result["results"][0]["concept"]["id"], "test:coils")
        self.assertEqual(nodes[0]["description"], "A symbolic design.")
        self.assertEqual(result["results"][0]["concept"], nodes[0])

    def test_unicode_and_yo_normalization_do_not_rewrite_source_text(self):
        target = node("test:unicode", "A－grid", "Решётка с числом １７.")
        result = retrieve({"nodes": [target], "edges": []}, "grid 17 решетка")
        self.assertEqual(result["results"][0]["concept"]["description"], target["description"])
        self.assertEqual(terms("РЕШЁТКА １７"), terms("решетка 17"))

    def test_numeric_page_is_distinguishing_and_ties_ignore_input_order(self):
        nodes = [node("test:a", "Survey", "Печатная страница 217. Геометрическая иллюстрация."),
                 node("test:b", "Survey", "Печатная страница 218. Геометрическая иллюстрация.")]
        graph = {"nodes": nodes, "edges": []}
        before = copy.deepcopy(graph)
        forward = retrieve(graph, "Нужна иллюстрация на странице 218")
        reverse = retrieve({"nodes": nodes[::-1], "edges": []}, "Нужна иллюстрация на странице 218")
        self.assertEqual(forward, reverse)
        self.assertEqual(forward["results"][0]["concept"]["id"], "test:b")
        self.assertEqual(graph, before)

    def test_boilerplate_only_and_unknown_terms_do_not_fabricate_candidates(self):
        graph = {"nodes": [node("test:a", "Cobalt Arc", "A symbolic diagram.")], "edges": []}
        self.assertEqual(retrieve(graph, "какая запись в каталоге")["results"], [])
        self.assertEqual(retrieve(graph, "zyxqvwjk")["results"], [])

    def test_empty_descriptions_do_not_consume_the_eight_record_window(self):
        nodes = [node("test:empty", "Empty", "")]
        nodes += [node(f"test:{index}", f"Node {index}", f"Original {index}") for index in range(9)]
        context = {"query": "selection", "results": [{"concept": item} for item in nodes]}
        self.assertEqual(len(evidence(context)), 8)
        self.assertEqual(evidence(context)[-1]["concept_id"], "test:7")
        result = grounded_answer(context, lambda _: '{"concept_ids":["test:7"]}')
        self.assertEqual(result["selection_status"], "accepted")
        rejected = grounded_answer(context, lambda _: '{"concept_ids":["test:8"]}')
        self.assertEqual(rejected["selection_status"], "invalid_output")

    def test_search_hints_do_not_override_model_abstention_or_scientific_boundary(self):
        target = node("test:scale", "Thirty solar wheels", "A symbolic design without measurements.")
        context = retrieve({"nodes": [target], "edges": []}, "Масса тридцати солнечных колес в килограммах?")
        result = grounded_answer(context, lambda _: '{"concept_ids":[]}')
        self.assertEqual(result["selected_concept_ids"], [])
        self.assertEqual(result["effective_concept_ids"], [])

    def test_retrieval_limit_rejects_boolean_and_out_of_bounds(self):
        for value in (True, 0, 21, 1.5):
            with self.subTest(value=value), self.assertRaises(ValueError):
                retrieve({"nodes": [], "edges": []}, "query", value)


if __name__ == "__main__":
    unittest.main()
