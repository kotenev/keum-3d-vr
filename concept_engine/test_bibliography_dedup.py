import unittest
import copy
import json
import tempfile
from pathlib import Path
from unittest.mock import patch
from bibliography_dedup import audit

class DuplicateAuditTests(unittest.TestCase):
    def test_preserve_editions(self):
        rows=[{"id":"a","title":"A Book","author":"A. Author","year":"1900"},
              {"id":"b","title":"A book","author":"A Author","year":"2000"}]
        result=audit(rows)
        self.assertEqual(len(result["same_title_author_candidates"]),1)
        self.assertEqual(result["same_title_author_year_candidates"],[])
        self.assertIsNone(result["work_count_verified"])
        self.assertEqual(len(rows),2)


class IdentitySafetyTests(unittest.TestCase):
    @staticmethod
    def decision(a, b, relation):
        return {"left": a, "right": b, "relation": relation, "reason": "Publisher edition statement",
                "evidence_urls": ["https://example.org/editions"], "reviewed_at": "2026-12-03",
                "reviewer": "Test editor"}

    def test_work_equivalence_preserves_distinct_manifestations(self):
        rows = [{"id": "journal", "title": "Paper", "doi": "10.1234/journal"},
                {"id": "chapter", "title": "Paper", "doi": "10.1234/chapter"}]
        decisions = [self.decision("journal", "chapter", "same_work"),
                     self.decision("journal", "chapter", "distinct_manifestation")]
        before = copy.deepcopy((rows, decisions))
        result = audit(rows, decisions)["identity"]
        self.assertEqual(result["provisional_work_count"], 1)
        self.assertEqual(result["provisional_manifestation_count"], 2)
        self.assertEqual((rows, decisions), before)
        self.assertEqual(result["identity_edges"][0]["provenance"]["decision"], decisions[0])

    def test_same_manifestation_implies_same_work(self):
        rows = [{"id": "a", "title": "Paper", "author": "A", "doi": "10.1234/paper"},
                {"id": "b", "title": "Paper", "author": "A", "url": "https://doi.org/10.1234/PAPER?from=index#abstract"}]
        result = audit(rows)["identity"]
        self.assertEqual(result["provisional_manifestation_count"], 1)
        self.assertEqual(result["provisional_work_count"], 1)
        self.assertEqual(result["identity_edges"][0]["provenance"]["right_identifiers"]["dois"], ["10.1234/paper"])

    def test_doi_parentheses_are_preserved(self):
        from bibliography_dedup import doi_values
        self.assertEqual(doi_values({"url": "https://doi.org/10.1234/%28book%29?source=cat"}), ["10.1234/(book)"])

    def test_conflicting_doi_fields_cannot_merge(self):
        rows = [{"id": "a", "title": "Paper", "doi": "10.1234/a", "url": "https://doi.org/10.1234/b"},
                {"id": "b", "title": "Paper", "doi": "10.1234/a"}]
        result = audit(rows)
        self.assertEqual(result["conflict_count"], 1)
        self.assertEqual(result["identity"]["provisional_work_count"], 2)

    def test_author_conflict_is_not_silently_merged(self):
        rows = [{"id": "a", "title": "Paper", "author": "Author A", "doi": "10.1234/p"},
                {"id": "b", "title": "Paper", "author": "Author B", "doi": "10.1234/p"}]
        result = audit(rows)
        self.assertEqual(result["identity"]["provisional_work_count"], 2)
        self.assertEqual(result["conflict_count"], 1)

    def test_missing_author_cannot_bridge_contradictory_authors(self):
        rows = [{"id": "a", "title": "Paper", "author": "Author A", "doi": "10.1234/p"},
                {"id": "b", "title": "Paper", "doi": "10.1234/p"},
                {"id": "c", "title": "Paper", "author": "Author C", "doi": "10.1234/p"}]
        result = audit(rows)["identity"]
        self.assertEqual(result["provisional_work_count"], 2)
        self.assertEqual(result["provisional_manifestation_count"], 2)

    def test_missing_title_stays_pending(self):
        result = audit([{"id": "a", "doi": "10.1234/p"}, {"id": "b", "doi": "10.1234/p"}])
        self.assertEqual(result["identity"]["provisional_work_count"], 2)
        self.assertEqual(len(result["identity"]["pending_identity_pairs"]), 1)
        self.assertEqual(result["conflict_count"], 0)

    def test_language_conflict_preserves_translations(self):
        rows = [{"id": "a", "title": "Book", "language": "en"},
                {"id": "b", "title": "Book", "language": "ru"}]
        result = audit(rows, [self.decision("a", "b", "same_manifestation")])
        self.assertEqual(result["conflict_count"], 1)
        self.assertEqual(result["identity"]["provisional_work_count"], 2)

    def test_distinct_manifestation_constraint_is_transitive(self):
        rows = [{"id": i} for i in "abc"]
        decisions = [self.decision("a", "b", "same_manifestation"),
                     self.decision("b", "c", "same_manifestation"),
                     self.decision("a", "c", "distinct_manifestation")]
        result = audit(rows, decisions)
        self.assertEqual(result["identity"]["provisional_manifestation_count"], 2)
        self.assertEqual(result["conflict_count"], 1)

    def test_invalid_isbn_is_visible_in_audit(self):
        result = audit([{"id": "a", "isbn": "9780306406158"}])
        self.assertEqual(result["conflict_count"], 1)
        self.assertEqual(result["identity"]["identifier_issues"][0]["reason"], "invalid ISBN checksum")

    def test_isbn10_and_isbn13_in_one_list_are_one_identifier(self):
        rows = [{"id": "a", "title": "Book", "author": "A", "isbns": ["0-306-40615-2", "9780306406157"]},
                {"id": "b", "title": "Book", "author": "A", "isbn": "9780306406157"}]
        result = audit(rows)
        self.assertEqual(result["conflict_count"], 0)
        self.assertEqual(result["identity"]["provisional_manifestation_count"], 1)
        identifiers = result["identity"]["identity_edges"][0]["provenance"]["left_identifiers"]
        self.assertEqual(identifiers["isbn13_values"], ["9780306406157"])
        self.assertFalse(identifiers["isbn_manifestation_ambiguous"])

    def test_multiple_format_isbns_do_not_merge_print_and_digital(self):
        rows = [{"id": "a", "title": "Book", "author": "A", "isbn": "9780306406157",
                 "isbns": ["9780306406157", "9780813349107"], "format": "print"},
                {"id": "b", "title": "Book", "author": "A", "isbn": "9780813349107",
                 "isbns": ["9780306406157", "9780813349107"], "format": "digital"}]
        result = audit(rows)
        self.assertEqual(result["conflict_count"], 0)
        self.assertEqual(result["identity"]["provisional_manifestation_count"], 2)
        self.assertEqual(result["identity"]["provisional_work_count"], 2)
        self.assertEqual(len(result["identity"]["pending_identity_pairs"]), 1)

    def test_same_doi_with_format_isbn_list_is_only_a_work_link(self):
        rows = [{"id": i, "title": "Book", "author": "A", "doi": "10.1234/book",
                 "isbns": ["9780306406157", "9780813349107"]} for i in "ab"]
        result = audit(rows)["identity"]
        self.assertEqual(result["provisional_work_count"], 1)
        self.assertEqual(result["provisional_manifestation_count"], 2)
        self.assertEqual(result["identity_edges"][0]["level"], "work")

    def test_every_isbn_is_validated_without_concatenation(self):
        result = audit([{"id": "a", "isbns": ["9780306406157", "9780813349108"]}])
        self.assertEqual(result["conflict_count"], 1)
        self.assertEqual(result["identity"]["identifier_issues"][0]["isbn"], "9780813349108")
        self.assertEqual(audit([{"id": "a", "isbns": "9780306406157"}])["conflict_count"], 1)
        self.assertEqual(audit([{"id": "a", "isbn": ["9780306406157"]}])["conflict_count"], 1)

    def test_shared_container_isbn_never_merges_chapters(self):
        rows = [{"id": i, "title": "Different chapter " + i, "author": "A",
                 "container_isbn": ["9780306406157"]} for i in "ab"]
        result = audit(rows)["identity"]
        self.assertEqual(result["provisional_work_count"], 2)
        self.assertEqual(result["identity_edges"], [])
        self.assertEqual(result["pending_identity_pairs"], [])

    def test_invalid_provenance_fails_closed(self):
        rows = [{"id": "a"}, {"id": "b"}]
        for field, value in (("evidence_urls", "https://example.org"),
                             ("evidence_urls", ["file:///tmp/source"]),
                             ("reviewed_at", "yesterday"), ("reason", "   ")):
            with self.subTest(field=field, value=value):
                d = self.decision("a", "b", "same_work")
                d[field] = value
                with self.assertRaises(ValueError):
                    audit(rows, [d])

    def test_order_does_not_change_results_or_input_digest(self):
        rows = [{"id": i} for i in "abc"]
        decisions = [self.decision("a", "b", "same_work"), self.decision("a", "c", "distinct_work")]
        self.assertEqual(audit(rows, decisions), audit(rows[::-1], decisions[::-1]))

    def test_cli_conflict_gate_keeps_report(self):
        from bibliography_dedup import main
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/"data").mkdir()
            (root/"data/references.json").write_text(json.dumps({"records": [{"id": "a", "isbn": "invalid"}]}))
            output = root/"report.json"
            with patch("bibliography_dedup.ROOT", root):
                self.assertEqual(main(["--output", str(output), "--fail-on-conflict"]), 1)
            self.assertEqual(json.loads(output.read_text())["conflict_count"], 1)
    def test_doi_normalization(self):
        rows=[{"id":"a","doi":"10.1234/ABC"},{"id":"b","url":"https://doi.org/10.1234/abc"}]
        result=audit(rows)
        self.assertEqual(result["unique_doi_count"],1)
        self.assertEqual(len(result["doi_duplicate_groups"]),1)
    def test_isbn_checksum_and_conversion(self):
        from bibliography_dedup import isbn13
        self.assertEqual(isbn13("0-306-40615-2"),"9780306406157")
        self.assertIsNone(isbn13("9780306406158"))
    def test_same_title_distinct_doi_not_merged(self):
        from bibliography_dedup import identity_audit
        rows=[{"id":"a","title":"Same","author":"A","doi":"10.1234/a"},
              {"id":"b","title":"Same","author":"A","doi":"10.1234/b"}]
        self.assertEqual(identity_audit(rows)["provisional_work_count"],2)
    def test_transitive_conflict(self):
        from bibliography_dedup import identity_audit
        rows=[{"id":i} for i in ("a","b","c")]
        def d(a,b,relation):
            return {"left":a,"right":b,"relation":relation,"reason":"test","evidence_urls":["https://example.org"],"reviewed_at":"2026-12-03"}
        result=identity_audit(rows,[d("a","c","distinct_work"),d("a","b","same_work"),d("b","c","same_work")])
        self.assertEqual(result["provisional_work_count"],2)
        self.assertEqual(len(result["conflicts"]),1)
    def test_same_work_different_editions(self):
        from bibliography_dedup import identity_audit
        rows=[{"id":"a","year":"1878"},{"id":"b","year":"1900"}]
        d={"left":"a","right":"b","relation":"same_work","reason":"catalog","evidence_urls":["https://example.org"],"reviewed_at":"2026-12-03"}
        self.assertEqual(identity_audit(rows,[d])["provisional_work_count"],1)
        self.assertEqual(len(rows),2)
