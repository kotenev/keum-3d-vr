"""Adversarial boundaries for DOI-specific publisher acquisition and replay."""
import copy
import json
from pathlib import Path
import tempfile
import unittest

from bibliography_tools import primary_metadata_followup as followup
from concept_engine.metadata_conflicts import SCHEMA, digest


class PrimaryMetadataFollowupTests(unittest.TestCase):
    def setUp(self):
        self.target = {"doi": "10.1234/example", "titles": ["Exact target title"],
                       "findings": [{"conflict_id": "finding", "field": "author"}]}
        self.raw = b'''<html><head><meta name="citation_doi" content="10.1234/example">
          <meta name="citation_title" content="Exact target title">
          <meta name="citation_author" content="A. Example">
          <meta name="citation_author" content="B. Second"></head></html>'''
        self.args = (self.target, "https://publisher.example/article", "build/source.html", "2026-12-10T23:00:00+00:00")

    def test_candidate_remains_unapproved_and_preserves_literal_order(self):
        candidate = followup.extract_candidate(self.raw, *self.args)
        self.assertEqual(candidate["review_status"], "candidate_not_approved")
        self.assertEqual(candidate["reviewer_kind"], "automated_metadata_extraction")
        authors = next(c for c in candidate["assertions"] if c["field"] == "author")
        self.assertEqual(authors["value"], ["A. Example", "B. Second"])
        self.assertNotIn("selected_value", candidate)

    def test_doi_mentioned_only_in_references_is_not_identity(self):
        raw = self.raw.replace(b'<meta name="citation_doi" content="10.1234/example">', b'<p>References: 10.1234/example</p>')
        with self.assertRaisesRegex(ValueError, "exact_doi_metadata_missing"):
            followup.extract_candidate(raw, *self.args)

    def test_unrelated_title_on_correct_doi_is_blocked(self):
        with self.assertRaisesRegex(ValueError, "publisher_title_identity_not_confirmed"):
            followup.extract_candidate(self.raw.replace(b"Exact target title", b"Unrelated title"), *self.args)

    def test_multiple_dois_do_not_silently_select_one(self):
        raw = self.raw + b'<meta name="citation_doi" content="10.1234/unrelated">'
        with self.assertRaisesRegex(ValueError, "ambiguous_doi_metadata"):
            followup.extract_candidate(raw, *self.args)

    def test_multiple_distinct_titles_are_blocked(self):
        raw = self.raw + b'<meta name="citation_title" content="Unrelated title">'
        with self.assertRaisesRegex(ValueError, "publisher_title_identity_not_confirmed"):
            followup.extract_candidate(raw, *self.args)

    def test_global_website_author_is_not_publication_byline(self):
        raw = self.raw.replace(b'citation_author', b'author')
        with self.assertRaisesRegex(ValueError, "typed_author_byline_missing"):
            followup.extract_candidate(raw, *self.args)

    def test_editors_do_not_silently_become_authors(self):
        raw = self.raw.replace(b'citation_author', b'citation_editor')
        with self.assertRaisesRegex(ValueError, "typed_author_byline_missing"):
            followup.extract_candidate(raw, *self.args)

    def test_truncated_or_duplicate_author_lists_are_rejected(self):
        for replacement in (b"et al.", b"A. Example", b"  "):
            with self.subTest(replacement=replacement), self.assertRaisesRegex(ValueError, "incomplete_or_duplicate_byline"):
                followup.extract_candidate(self.raw.replace(b"B. Second", replacement), *self.args)

    def test_conflicting_typed_exports_require_review(self):
        raw = self.raw + b'<meta name="dc.creator" content="Unrelated Author">'
        with self.assertRaisesRegex(ValueError, "conflicting_typed_bylines"):
            followup.extract_candidate(raw, *self.args)

    def test_source_url_cannot_downgrade_or_embed_credentials(self):
        for url in ("http://publisher.example/article", "https://user:password@publisher.example/article"):
            args = (self.target, url, self.args[2], self.args[3])
            with self.subTest(url=url), self.assertRaisesRegex(ValueError, "publisher_https_url_required"):
                followup.extract_candidate(self.raw, *args)

    def test_receipt_hides_session_codes_but_keeps_article_query(self):
        url = "https://publisher.example/article?articleId=123&code=temporary&error=cookies_not_supported#top"
        location = followup._response_location(url)
        self.assertEqual(location["source_url"], "https://publisher.example/article?articleId=123&error=cookies_not_supported")
        self.assertEqual(location["response_url_sha256"], followup.sha256(url.encode()))
        self.assertNotIn("temporary", json.dumps(location))

    def test_ordinary_source_url_is_unchanged(self):
        url = "https://publisher.example/article?articleId=123"
        self.assertEqual(followup._response_location(url), {"source_url": url})

    def test_selected_editor_role_cannot_be_relabelled_author(self):
        candidate = followup.extract_candidate(self.raw, *self.args)
        claim = next(c for c in candidate["assertions"] if c["field"] == "author")
        claim["qualifier"] = "editor"
        decision = {"field": "author", "selected_value": claim["value"], "selected_qualifier": "author",
                    "merge_permitted": False, "canonical_records_changed": 0,
                    "scientific_claims_approved": 0, "human_reviews_added": 0,
                    "verification": {"evidence_ids": [candidate["evidence_id"]]}}
        with self.assertRaisesRegex(ValueError, "selected_contributor_role_or_qualifier_not_supported"):
            followup.verify_selected_qualifier(decision, [candidate])
        decision["selected_qualifier"] = "editor"
        self.assertEqual(followup.verify_selected_qualifier(decision, [candidate]), "editor")

    def test_larger_or_non_utf8_source_is_not_silently_reinterpreted(self):
        for raw, reason in ((b"\xff" + self.raw, "publisher_html_utf8_required"),
                            (b"x" * followup.MAX_SOURCE_BYTES, "publisher_source_size_invalid")):
            with self.assertRaisesRegex(ValueError, reason):
                followup.extract_candidate(raw, *self.args)

    def test_plan_excludes_stale_doi_less_and_identity_relation_findings(self):
        findings = [
            {"subject": "doi:10.1234/example", "field": "author", "status": "unresolved", "conflict_id": "1"},
            {"subject": "doi:10.1234/stale", "field": "author", "status": "resolution_stale", "conflict_id": "2"},
            {"subject": "doi-less-record:abc", "field": "author", "status": "unresolved", "conflict_id": "3"},
            {"subject": "pair:abc", "field": "doi", "status": "unresolved", "conflict_id": "4"},
        ]
        report = {"schema": SCHEMA, "findings": findings, "observations": []}
        before = copy.deepcopy(report)
        targets = followup.plan_targets(report)
        self.assertEqual([x["doi"] for x in targets], ["10.1234/example"])
        self.assertEqual(report, before)

    def test_acquisition_never_overwrites_prior_attempt(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            existing = root / "old"
            existing.mkdir()
            marker = existing / "retained.txt"
            marker.write_text("original")
            with self.assertRaises(FileExistsError):
                followup.acquire({"schema": SCHEMA, "findings": []}, existing, root)
            self.assertEqual(marker.read_text(), "original")

    def test_acquisition_requires_contained_output(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "root"
            root.mkdir()
            with self.assertRaisesRegex(ValueError, "acquisition_output_outside_repository"):
                followup.acquire({"schema": SCHEMA, "findings": []}, Path(temporary) / "outside", root)

    def test_new_result_cannot_overwrite_existing_evidence(self):
        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary) / "evidence.json"
            followup._new_output(target, {"original": 1})
            with self.assertRaises(FileExistsError):
                followup._new_output(target, {"replacement": 2})
            self.assertEqual(json.loads(target.read_text()), {"original": 1})

    def test_saved_batch_replays_exactly_and_preserves_old_observations(self):
        after_path = followup.ROOT / followup.DIRECTORY / "after.json.gz"
        self.assertTrue(after_path.is_file(), "The reviewed batch must ship with the verifier")
        after, audit = followup.replay()
        expected = followup.read_json(after_path)
        before = followup.read_json(followup.ROOT / followup.DEFAULT_INPUT)
        self.assertEqual(digest(after), digest(expected))
        self.assertEqual(digest(before["observations"]), digest(after["observations"]))
        self.assertEqual(audit["counts"]["before"], 734)
        self.assertEqual(audit["counts"]["stale"], 0)
        for key in ("human_reviews_added", "claims_promoted", "canonical_records_changed", "doi_merges"):
            self.assertEqual(audit[key], 0)
        self.assertTrue(followup.verify_bundle(after, audit)["complete_baseline_queue_preserved"])


if __name__ == "__main__":
    unittest.main()
