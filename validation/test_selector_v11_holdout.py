"""Static integrity of the prospective v11 suite; never run retrieval/inference."""
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import re
import unicodedata
import unittest

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "data/selector_v11_holdout_2026-12-08"
BENCHMARK = ROOT / "data/rag_selection_holdout_v11_2026-12-08.json"


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                    separators=(",", ":")).encode()).hexdigest()


def file_digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def normalized_query(query):
    return " ".join(re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", query).casefold()))


class ProspectiveHoldoutIntegrityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.benchmark = json.loads(BENCHMARK.read_text(encoding="utf-8"))
        cls.manifest = json.loads((PACKAGE / "authoring-manifest.json").read_text(encoding="utf-8"))
        cls.packet = json.loads((PACKAGE / "annotation-packet.json").read_text(encoding="utf-8"))
        cls.registry = sorted(({
            "id": "concept:" + str(row["id"]), "label": row["name"],
            "description": row.get("description", ""),
        } for row in json.loads((ROOT / "data/catalog.json").read_text(encoding="utf-8"))),
            key=lambda row: row["id"])
        cls.nodes = {row["id"]: row for row in cls.registry}

    def test_exact_input_binding_and_unchanged_historical_sources(self):
        self.assertEqual(self.benchmark["schema"], "keum.rag_selection_benchmark.v1")
        self.assertEqual(file_digest(BENCHMARK), self.manifest["benchmark_file_sha256"])
        self.assertEqual(digest(self.benchmark), self.manifest["benchmark_content_sha256"])
        self.assertEqual(file_digest(PACKAGE / "annotation-packet.json"),
                         self.manifest["annotation_packet_file_sha256"])
        snapshot = digest(self.registry)
        self.assertEqual(snapshot, self.manifest["registry_text_sha256"])
        self.assertEqual(snapshot, self.benchmark["registry_text_sha256_at_authoring"])
        self.assertEqual(snapshot, self.packet["registry_text_sha256"])
        for path, expected in self.manifest["historical_input_files_sha256"].items():
            with self.subTest(path=path):
                self.assertEqual(file_digest(ROOT / path), expected)
        source = ROOT / self.benchmark["pre_registration"]["threshold_source"]
        self.assertEqual(file_digest(source), self.manifest["historical_threshold_source_sha256"])
        self.assertEqual(json.loads(source.read_text())["thresholds"],
                         self.benchmark["pre_registration"]["thresholds"])

    def test_every_case_has_valid_frozen_labels_and_annotation_sources(self):
        cases = self.benchmark["cases"]
        self.assertEqual(len({case["id"] for case in cases}), len(cases))
        for case in cases:
            with self.subTest(case=case["id"]):
                self.assertTrue(case["query"].strip())
                self.assertEqual(len(case["candidate_ids"]), len(set(case["candidate_ids"])))
                self.assertLessEqual(len(case["candidate_ids"]), 5)
                self.assertEqual(len(case["relevant_ids"]), len(set(case["relevant_ids"])))
                self.assertTrue(set(case["relevant_ids"]).issubset(case["candidate_ids"]))
                self.assertEqual(case["relevant_labels"],
                                 [self.nodes[cid]["label"] for cid in case["relevant_ids"]])
                self.assertEqual(set(case["annotation_source_sha256"]), set(case["candidate_ids"]))
                for cid in case["candidate_ids"]:
                    self.assertTrue(self.nodes[cid]["description"])
                    self.assertEqual(digest(self.nodes[cid]), case["annotation_source_sha256"][cid])
                expected_kind = "abstain" if not case["relevant_ids"] else \
                    "single" if len(case["relevant_ids"]) == 1 else "multi"
                self.assertEqual(case["kind"], expected_kind)
                self.assertTrue(case["annotation_rationale"].strip())

    def test_bilingual_pairs_keep_semantic_gold_and_candidates_together(self):
        groups = defaultdict(list)
        for case in self.benchmark["cases"]:
            groups[case["pair_id"]].append(case)
        self.assertEqual(len(groups), 30)
        for pair_id, cases in groups.items():
            with self.subTest(pair=pair_id):
                self.assertEqual(len(cases), 2)
                self.assertEqual({case["language"] for case in cases}, {"ru", "en"})
                for field in ("relevant_ids", "candidate_ids", "kind", "family", "gold_review"):
                    self.assertEqual(cases[0][field], cases[1][field])
                self.assertNotEqual(cases[0]["query"], cases[1]["query"])
        self.assertIn("semantic_pair_id", self.benchmark["pre_registration"]["unit_of_resampling"])

    def test_distribution_and_retrieval_contract_match_registration(self):
        cases = self.benchmark["cases"]
        registration = self.benchmark["pre_registration"]
        self.assertEqual(len(cases), 60)
        self.assertEqual(registration["case_count"], 60)
        for field in ("language", "kind"):
            observed = dict(Counter(case[field] for case in cases))
            self.assertEqual(observed, registration[field + "_counts"])
            self.assertEqual(observed, self.manifest[field + "_counts"])
        self.assertEqual(registration["language_counts"], {"ru": 30, "en": 30})
        self.assertEqual(registration["kind_counts"], {"single": 30, "multi": 10, "abstain": 20})
        self.assertEqual(dict(Counter(case["family"] for case in cases)), self.manifest["family_counts"])
        self.assertEqual((registration["retrieval"], registration["k"]), ("lexical", 8))

    def test_candidate_ids_and_questions_are_disjoint_from_historical_suites(self):
        previous = [json.loads((ROOT / path).read_text(encoding="utf-8"))
                    for path in self.manifest["historical_input_files_sha256"]]
        old_cases = [case for benchmark in previous for case in benchmark["cases"]]
        old_candidates = {cid for case in old_cases for cid in case["candidate_ids"]}
        new_candidates = {cid for case in self.benchmark["cases"] for cid in case["candidate_ids"]}
        old_queries = {normalized_query(case["query"]) for case in old_cases}
        new_queries = {normalized_query(case["query"]) for case in self.benchmark["cases"]}
        self.assertEqual(len(old_cases), 216)
        self.assertEqual(len(old_candidates), 479)
        self.assertEqual(len(new_candidates), 58)
        self.assertFalse(old_candidates & new_candidates)
        self.assertFalse(old_queries & new_queries)
        self.assertEqual(len(new_queries), 60)
        self.assertEqual(self.manifest["deduplication"]["duplicate_query_count"], 0)
        self.assertEqual(self.manifest["deduplication"]["candidate_concept_overlap_with_five_historical_suites"], [])

    def test_unreviewed_draft_cannot_be_reported_as_independent_or_scored(self):
        self.assertFalse(self.benchmark["independent_human_validation"])
        self.assertFalse(self.benchmark["independent_holdout"])
        self.assertEqual(self.benchmark["evaluation_status"],
                         "blocked_pending_independent_gold_review_and_implementation_freeze")
        exposure = self.benchmark["author_exposure"]
        self.assertFalse(exposure["strictly_blinded_authorship"])
        self.assertTrue(exposure["inherited_partial_selector_excerpt"])
        for key in ("additional_selector_implementation_inspected", "selector_outputs_for_new_cases_seen",
                    "retrieval_outputs_for_new_cases_seen", "evaluation_run_by_author"):
            self.assertFalse(exposure[key])
        self.assertEqual(self.manifest["first_use_policy"]["model_calls_made"], 0)
        self.assertFalse(self.manifest["first_use_policy"]["raw_or_pipeline_scores_available"])
        ambiguous = []
        for case in self.benchmark["cases"]:
            self.assertEqual(case["annotation_status"], "proposed_ai_gold_pending_independent_review")
            self.assertEqual(case["gold_review"]["status"], "pending")
            if case["gold_review"]["ambiguity"]:
                ambiguous.append(case["id"])
                alternatives = case["gold_review"]["plausible_relevant_id_sets"]
                self.assertIn(case["relevant_ids"], alternatives)
                self.assertGreaterEqual(len(alternatives), 2)
                self.assertTrue(all(set(ids).issubset(case["candidate_ids"]) for ids in alternatives))
        self.assertEqual(ambiguous, self.manifest["ambiguity_review_case_ids"])
        self.assertEqual(len(ambiguous), 4)

    def test_review_packet_preserves_questions_without_disclosing_proposed_gold(self):
        expected = [{key: case[key] for key in ("id", "pair_id", "language", "query", "candidate_ids")}
                    for case in self.benchmark["cases"]]
        self.assertEqual(self.packet["cases"], expected)
        self.assertEqual({record["id"] for record in self.packet["records"]},
                         {cid for case in expected for cid in case["candidate_ids"]})
        for row in self.packet["records"]:
            self.assertEqual(row, self.nodes[row["id"]])
        forbidden = {"relevant_ids", "relevant_labels", "annotation_rationale", "gold_review",
                     "plausible_relevant_id_sets"}
        def check(value):
            if isinstance(value, dict):
                self.assertFalse(forbidden & value.keys())
                for child in value.values():
                    check(child)
            elif isinstance(value, list):
                for child in value:
                    check(child)
        check(self.packet)


if __name__ == "__main__":
    unittest.main()
