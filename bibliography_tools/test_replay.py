import copy
import json
import unittest

from bibliography_tools import replay as module


class AppendOnlyPassageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = json.loads((module.ROOT / "data/catalog.json").read_bytes())
        cls.references = json.loads((module.ROOT / "data/references.json").read_bytes())
        cls.original = json.loads((module.ROOT / module.BASE_PAGES).read_bytes())

    def fixture(self):
        row = copy.deepcopy(self.original["reviews"][0])
        row["id"] = "synthetic-test-new-review"
        additions = {"schema": "keum.page-attribution-additions.v1", "reviews": [row]}
        return additions

    def test_append_preserves_every_original_record_and_policy(self):
        additions = self.fixture()
        result = module.extend(self.original, additions, self.catalog, self.references)
        self.assertEqual(result["reviews"][:-1], self.original["reviews"])
        self.assertEqual(result["policy"], self.original["policy"])
        self.assertEqual(len(result["reviews"]), len(self.original["reviews"]) + 1)

    def test_reused_id_and_duplicate_additions_are_rejected(self):
        value = self.fixture()
        value["reviews"][0]["id"] = self.original["reviews"][0]["id"]
        with self.assertRaisesRegex(ValueError, "historical identity"):
            module.extend(self.original, value, self.catalog, self.references)
        value = self.fixture()
        value["reviews"] *= 2
        with self.assertRaises(ValueError):
            module.extend(self.original, value, self.catalog, self.references)

    def test_ai_review_cannot_be_relabelled_as_independent_human_or_science(self):
        for field, false_value in (("review_method", "human_source_review"),
                                  ("scientific_support_for_concept", True), ("whole_work_reviewed", True)):
            with self.subTest(field=field):
                value = self.fixture()
                value["reviews"][0][field] = false_value
                with self.assertRaises(ValueError):
                    module.extend(self.original, value, self.catalog, self.references)

    def test_unlinked_reference_cannot_gain_an_attribution(self):
        value = self.fixture()
        value["reviews"][0]["reference_id"] = "DOES-NOT-EXIST"
        with self.assertRaises(ValueError):
            module.extend(self.original, value, self.catalog, self.references)

    def source_fixture(self):
        row = self.fixture()["reviews"][0]
        result = {"review_id": row["id"], "reference_id": row["reference_id"], "concept_id": row["concept_id"],
                  "source_url": row["source_url"], "locator_kind": "pdf_page", "status": "matched_page_excerpt",
                  "scientific_support_established": False, "whole_work_reviewed": False, "ledger_modified": False,
                  "observed_sha256": row["source_sha256"], "source_version_pinned": True, "digest_match": True,
                  "passage_anchor_representation": "exact_token_digest" if row.get("excerpt_digest") else "short_excerpt",
                  "excerpt_match": "exact_normalized_text_on_declared_page",
                  "printed_page_label_verified": False, "section_locator_verified": False,
                  "paragraph_locator_verified": False,
                  "pdf_page_index": row["locator"]["pdf_page_index"],
                  "actual_pdf_page_count": row["locator"]["pdf_page_count"]}
        check = {"schema": "keum.page-source-checks.v1", "ledger_modified": False,
                 "checked_reviews": 1, "matched_count": 1, "blocked_count": 0, "failed_source_representations": 0,
                 "scientific_claims_approved": 0, "new_passage_reviews": 0, "unique_source_representations": 1,
                 "results": [result], "status_counts": {"matched_page_excerpt": 1}}
        wrapper = {"schema": "keum.page-attribution-initial-check.v1",
                   "review_sha256": {row["id"]: module.sha(module.canonical_bytes(row))}, "source_check": check}
        return row, wrapper

    def test_original_success_cannot_be_transferred_to_changed_review_or_page(self):
        row, wrapper = self.source_fixture()
        module.verify_source_proof(wrapper, [row])
        row["statement"] += " Changed interpretation."
        with self.assertRaisesRegex(ValueError, "exact new review"):
            module.verify_source_proof(wrapper, [row])
        row, wrapper = self.source_fixture()
        wrapper["source_check"]["results"][0]["pdf_page_index"] += 1
        with self.assertRaisesRegex(ValueError, "PDF location"):
            module.verify_source_proof(wrapper, [row])

    def test_blocked_duplicate_or_unpinned_checks_cannot_approve_new_readings(self):
        for field, value in (("status", "blocked"), ("source_version_pinned", False),
                             ("observed_sha256", "0" * 64)):
            with self.subTest(field=field):
                row, wrapper = self.source_fixture()
                wrapper["source_check"]["results"][0][field] = value
                with self.assertRaises(ValueError):
                    module.verify_source_proof(wrapper, [row])

    def test_matched_status_cannot_hide_missing_text_or_overclaim_locator(self):
        for field, value in (("excerpt_match", "not_checked"), ("error", "excerpt_not_found"),
                             ("http_status", 200), ("printed_page_label_verified", True),
                             ("section_locator_verified", True), ("paragraph_locator_verified", True),
                             ("passage_anchor_representation", "not_checked"), ("pdf_page_index", True)):
            with self.subTest(field=field):
                row, wrapper = self.source_fixture()
                wrapper["source_check"]["results"][0][field] = value
                with self.assertRaises(ValueError):
                    module.verify_source_proof(wrapper, [row])

    def test_counts_require_exact_integer_population(self):
        for field, value in (("unique_source_representations", 2), ("unique_source_representations", True),
                             ("matched_count", True)):
            with self.subTest(field=field, value=value):
                row, wrapper = self.source_fixture()
                wrapper["source_check"][field] = value
                with self.assertRaises(ValueError):
                    module.verify_source_proof(wrapper, [row])
        row, wrapper = self.source_fixture()
        wrapper["source_check"]["status_counts"]["matched_page_excerpt"] = True
        with self.assertRaises(ValueError):
            module.verify_source_proof(wrapper, [row])

    def test_html_and_jats_success_contracts_are_typed_and_complete(self):
        cases = {
            "html_section": ({"kind": "html_section", "section": "Synthetic section"},
                {"status": "matched_section_excerpt", "heading_match": "exact_normalized_heading",
                 "excerpt_match": "exact_normalized_text_within_heading_scope",
                 "paragraph_locator_verified": False, "page_location_claimed": False}),
            "jats_table": ({"kind": "jats_table", "table_id": "T1", "table_label": "Table 1"},
                {"status": "matched_table_excerpt", "article_doi": "10.1234/synthetic",
                 "table_id": "T1", "table_label": "Table 1", "table_identity_verified": True,
                 "excerpt_match": "exact_normalized_text_within_declared_table",
                 "numerical_claim_verified": False, "page_location_claimed": False})}
        for kind, (locator, fields) in cases.items():
            row, wrapper = self.source_fixture()
            row["locator"] = locator
            row["doi"] = "10.1234/synthetic"
            wrapper["review_sha256"] = {row["id"]: module.sha(module.canonical_bytes(row))}
            result = wrapper["source_check"]["results"][0]
            result["locator_kind"] = kind
            result.update(fields)
            wrapper["source_check"]["status_counts"] = {fields["status"]: 1}
            module.verify_source_proof(wrapper, [row])
            for key, expected in fields.items():
                with self.subTest(kind=kind, field=key):
                    wrong = copy.deepcopy(wrapper)
                    wrong["source_check"]["results"][0][key] = not expected if type(expected) is bool else "wrong"
                    with self.assertRaises(ValueError):
                        module.verify_source_proof(wrong, [row])


if __name__ == "__main__":
    unittest.main()
