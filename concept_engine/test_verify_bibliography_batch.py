import copy
import hashlib
import json
import unittest

from concept_engine.verify_bibliography_batch import metadata_check, stage as bound_stage, doi_key, message_digest, apply_corrections


def stage(catalog, references, candidates, selections, snapshots):
    """Build an explicit bound test fixture; production callers provide a manifest."""
    raw = json.dumps({"candidates": candidates}, sort_keys=True).encode()
    lookup = {row["id"]: row for row in candidates}
    reviews = []
    for selection in selections:
        row = lookup[selection["candidate_id"]]
        reviews.append({**selection, "expected_doi": selection.get("candidate_doi", row.get("doi")),
                        "expected_title": selection.get("candidate_title", row.get("title")),
                        "expected_author": row.get("author", ""), "expected_year": row.get("year")})
    manifest = {"schema": "keum.bibliography.editorial-selection.v2",
                "snapshot": {"discovery_sha256": hashlib.sha256(raw).hexdigest()}, "selections": reviews}
    return bound_stage(catalog, references, raw, manifest, snapshots)


class BatchVerificationTest(unittest.TestCase):
    def setUp(self):
        self.candidate = {"id": "c1", "title": "Vortex dynamics", "author": "Ada Smith", "year": 2020, "doi": "10.1234/abc"}
        self.snapshot = {"doi": "10.1234/abc", "metadata_source": "https://api.crossref.org/works/10.1234/abc", "retrieved_at": "2026-12-03T12:00:00Z", "response_sha256": "a" * 64,
                         "message": {"DOI": "10.1234/abc", "title": ["Vortex dynamics"], "type": "journal-article", "author": [{"given": "Ada", "family": "Smith"}], "issued": {"date-parts": [[2020]]}}}
        self.snapshot["message_sha256"] = message_digest(self.snapshot["message"])
        self.selection = {"candidate_id": "c1", "concept_ids": [1], "source_type": "scientific-article", "domain": "vortices", "reviewer": "AI-assisted editorial review", "reviewed_at": "2026-12-03", "relevance_note": "Fluid dynamics comparison; not support for metaphysical fields"}
        self.catalog = [{"id": 1, "bibliography": {"reference_ids": [], "primary_source_verified": False, "scientific_evidence_for_claim": False}}]

    def test_exact_metadata_does_not_verify_full_text(self):
        result = metadata_check(self.candidate, self.snapshot)
        self.assertEqual(result["status"], "metadata_verified")
        self.assertFalse(result["full_text_reviewed"])

    def test_identity_mismatches_fail_closed(self):
        for field, value, reason in (("DOI", "10.1234/other", "doi_mismatch"), ("title", ["Unrelated clinical trial"], "title_mismatch"), ("author", [{"family": "Jones"}], "author_or_contributor_mismatch")):
            with self.subTest(field=field):
                snap = copy.deepcopy(self.snapshot)
                snap["message"][field] = value
                self.assertIn(reason, metadata_check(self.candidate, snap)["reasons"])

    def test_wrong_year_and_update_notices_are_held(self):
        snap = copy.deepcopy(self.snapshot)
        snap["message"]["issued"] = {"date-parts": [[1990]]}
        snap["message"]["update-to"] = [{"type": "retraction"}]
        result = metadata_check(self.candidate, snap)
        self.assertIn("publication_year_mismatch", result["reasons"])
        self.assertIn("update_notice_requires_review", result["reasons"])

    def test_book_review_title_is_not_research_evidence(self):
        candidate, snapshot = copy.deepcopy(self.candidate), copy.deepcopy(self.snapshot)
        candidate["title"] = "Book Review: Vortex dynamics"
        snapshot["message"]["title"] = [candidate["title"]]
        self.assertIn("non_substantive_or_update_title", metadata_check(candidate, snapshot)["reasons"])

    def test_systematic_review_is_not_mistaken_for_book_review(self):
        candidate, snapshot = copy.deepcopy(self.candidate), copy.deepcopy(self.snapshot)
        candidate["title"] = "Systematic Review of the Published Literature"
        snapshot["message"]["title"] = [candidate["title"]]
        snapshot["message_sha256"] = message_digest(snapshot["message"])
        self.assertEqual(metadata_check(candidate, snapshot)["status"], "metadata_verified")

    def test_encoded_italic_markup_is_not_a_title_word(self):
        candidate, snapshot = copy.deepcopy(self.candidate), copy.deepcopy(self.snapshot)
        candidate["title"] = "Esoteric Teaching in the Stromateis"
        snapshot["message"]["title"] = ["Esoteric Teaching in the &lt;i&gt;Stromateis&lt;/i&gt;"]
        snapshot["message_sha256"] = message_digest(snapshot["message"])
        self.assertEqual(metadata_check(candidate, snapshot)["status"], "metadata_verified")

    def test_missing_provider_snapshot_never_promotes(self):
        cat, refs, report = stage(self.catalog, {"records": [], "count": 0}, [self.candidate], [self.selection], {})
        self.assertEqual(report["accepted_count"], 0)
        self.assertEqual(refs["count"], 0)
        self.assertEqual(cat, self.catalog)

    def test_staging_preserves_scientific_flags_and_inputs(self):
        refs_in = {"records": [], "count": 0}
        cat, refs, report = stage(self.catalog, refs_in, [self.candidate], [self.selection], {"10.1234/abc": self.snapshot})
        self.assertEqual(report["accepted_count"], 1)
        self.assertEqual(refs_in["count"], 0)
        self.assertEqual(self.catalog[0]["bibliography"]["reference_ids"], [])
        self.assertFalse(cat[0]["bibliography"]["scientific_evidence_for_claim"])
        self.assertFalse(refs["records"][0]["review"]["full_text_reviewed"])

    def test_known_doi_and_same_title_require_identity_review(self):
        existing = {"records": [{"id": "old", "title": "Vortex dynamics", "doi": "10.1234/different"}], "count": 1}
        _, refs, report = stage(self.catalog, existing, [self.candidate], [self.selection], {"10.1234/abc": self.snapshot})
        self.assertEqual(refs["count"], 1)
        self.assertEqual(report["decisions"][0]["status"], "duplicate_or_same_title_review")

    def test_missing_editorial_provenance_and_boolean_ids_rejected(self):
        for selection in ({**self.selection, "reviewer": ""}, {**self.selection, "concept_ids": [True]}):
            with self.assertRaises(ValueError):
                stage(self.catalog, {"records": [], "count": 0}, [self.candidate], [selection], {"10.1234/abc": self.snapshot})

    def test_doi_url_normalization_and_host_rejection(self):
        self.assertEqual(doi_key("https://doi.org/10.1234/ABC"), "10.1234/abc")
        for value in ("https://evil.example/10.1234/abc", "10.1234/a b", "10.1234/a?token=x"):
            with self.assertRaises(ValueError):
                doi_key(value)

    def test_drifting_candidate_id_cannot_import_different_work(self):
        selection = {**self.selection, "candidate_doi": "10.1234/previous-artifact"}
        with self.assertRaisesRegex(ValueError, "DOI mismatch"):
            stage(self.catalog, {"records": [], "count": 0}, [self.candidate], [selection], {"10.1234/abc": self.snapshot})

    def test_different_volume_and_same_surname_are_not_exact_matches(self):
        candidate = {**self.candidate, "title": "Vortex dynamics II", "author": "Bob Smith"}
        snapshot = copy.deepcopy(self.snapshot)
        snapshot["message"]["title"] = ["Vortex dynamics I"]
        snapshot["message_sha256"] = message_digest(snapshot["message"])
        result = metadata_check(candidate, snapshot)
        self.assertIn("title_mismatch", result["reasons"])
        self.assertIn("author_or_contributor_mismatch", result["reasons"])

    def test_offline_snapshot_tampering_is_held(self):
        snapshot = copy.deepcopy(self.snapshot)
        snapshot["message"]["publisher"] = "Changed after retrieval"
        self.assertIn("snapshot_message_integrity_failure", metadata_check(self.candidate, snapshot)["reasons"])

    def test_chapter_isbn_cannot_identify_the_chapter(self):
        snapshot = copy.deepcopy(self.snapshot)
        snapshot["message"].update(type="book-chapter", ISBN=["9780306406157"])
        snapshot["message_sha256"] = message_digest(snapshot["message"])
        _, refs, report = stage(self.catalog, {"records": [], "count": 0}, [self.candidate], [self.selection], {"10.1234/abc": snapshot})
        self.assertEqual(report["accepted_count"], 1)
        record = refs["records"][0]
        self.assertEqual(record["source_type"], "scientific-chapter")
        self.assertEqual(record["container_isbn"], ["9780306406157"])
        self.assertNotIn("isbn", record)

    def test_explicit_correction_is_sourced_and_identity_cannot_change(self):
        candidate = {**self.candidate, "author": "A. Smith"}
        decision = {"candidate_id": "c1", "original": {"author": "A. Smith"}, "corrected": {"author": "Ada Smith"}, "reason": "Publisher-deposited name expansion inspected", "reviewer": "AI-assisted reviewer", "reviewed_at": "2026-12-03", "metadata_source": self.snapshot["metadata_source"]}
        document = {"source_artifact_sha256": "digest", "corrections": [decision]}
        candidates, selections = apply_corrections([candidate], [self.selection], document, {"10.1234/abc": self.snapshot}, "digest")
        self.assertEqual(candidate["author"], "A. Smith")
        self.assertEqual(candidates[0]["author"], "Ada Smith")
        self.assertEqual(selections[0]["metadata_correction"], decision)
        decision["original"] = {"doi": "10.1234/abc"}
        decision["corrected"] = {"doi": "10.1234/other"}
        with self.assertRaises(ValueError):
            apply_corrections([candidate], [self.selection], document, {"10.1234/abc": self.snapshot}, "digest")


if __name__ == "__main__":
    unittest.main()
