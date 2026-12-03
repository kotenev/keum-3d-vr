import copy
import gzip
import hashlib
import json
from pathlib import Path
import unittest

from concept_engine.import_reviewed_bibliography import stage
from concept_engine.migrate_bibliography_reviews import migrate_selection, historical_inventory
from concept_engine.review_identity import (REVIEW_SCHEMA, SELECTION_SCHEMA, candidate_doi,
                                           normalize_doi, validate_snapshot)
from concept_engine.verify_bibliography_batch import message_digest, stage as batch_stage

ROOT = Path(__file__).resolve().parents[1]


class StrictImporterTest(unittest.TestCase):
    def setUp(self):
        self.row = {"id": "candidate-00144", "title": "Magic and Mysticism", "author": "Arthur Versluis",
                    "year": 2007, "doi": "10.5040/9798216402510", "url": "https://doi.org/10.5040/9798216402510"}
        self.raw = json.dumps({"candidate_count": 1, "candidates": [self.row]}, ensure_ascii=False).encode()
        self.review = {"candidate_id": self.row["id"], "status": "approved", "expected_doi": self.row["doi"],
                       "expected_title": self.row["title"], "expected_author": self.row["author"], "expected_year": 2007,
                       "reviewer": "AI-assisted metadata review", "reviewed_at": "2026-12-03",
                       "metadata_source": "https://publisher.example/book", "source_type": "academic-book",
                       "domain": "religious history", "relevance_note": "Historical context; no image attribution or physical-claim evidence",
                       "concept_ids": [1, 2], "full_text_reviewed": False}
        self.manifest = {"schema": REVIEW_SCHEMA, "snapshot": {"discovery_sha256": hashlib.sha256(self.raw).hexdigest()},
                         "reviews": [self.review]}
        self.refs = {"records": [{"id": "old", "title": "Other source", "author": "Different Author", "year": "2000",
                                  "url": "https://publisher.example/other", "source_type": "book", "verification": "metadata-only"}], "count": 1}
        self.catalog = [{"id": i, "bibliography": {"reference_ids": ["old"], "primary_source_verified": False,
                                                  "scientific_evidence_for_claim": False}} for i in range(1, 582)]

    def run_stage(self, raw=None, manifest=None, references=None):
        return stage(self.catalog, references if references is not None else self.refs,
                     raw if raw is not None else self.raw, manifest if manifest is not None else self.manifest)

    def test_valid_bound_import_preserves_inputs_and_evidence_flags(self):
        old = copy.deepcopy((self.catalog, self.refs, self.manifest))
        catalog, references, report = self.run_stage()
        self.assertEqual(report["accepted_count"], 1)
        self.assertEqual(report["thematic_links"], 583)
        self.assertEqual((self.catalog, self.refs, self.manifest), old)
        record = references["records"][-1]
        self.assertEqual(record["review"]["source_artifact_sha256"], hashlib.sha256(self.raw).hexdigest())
        self.assertFalse(record["review"]["full_text_reviewed"])
        self.assertFalse(record["review"]["scientific_evidence_for_claim"])
        self.assertTrue(all(not c["bibliography"]["scientific_evidence_for_claim"] for c in catalog))

    def test_changed_exact_bytes_fail_even_when_parsed_content_is_identical(self):
        with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
            self.run_stage(raw=self.raw + b"\n")
        with self.assertRaisesRegex(ValueError, "Exact discovery bytes"):
            self.run_stage(raw=json.loads(self.raw))

    def test_no_cli_or_programmatic_bypass_for_unbound_reviews(self):
        for document in ([self.review], {"reviews": [self.review]}, {"schema": REVIEW_SCHEMA, "reviews": [self.review]}):
            with self.subTest(document=document), self.assertRaises(ValueError):
                self.run_stage(manifest=document)
        with self.assertRaises(ValueError):
            batch_stage(self.catalog, self.refs, [self.row], [self.review], {})

    def test_same_id_cannot_be_reassigned_to_a_different_publication(self):
        for field, value in (("doi", "10.1353/mrw.0.0145"), ("title", "Review of Magic and Mysticism"),
                             ("author", "Michael D. Bailey"), ("year", 2009)):
            with self.subTest(field=field):
                row = {**self.row, field: value}
                if field == "doi":
                    row["url"] = "https://doi.org/" + value
                raw = json.dumps({"candidates": [row]}).encode()
                document = copy.deepcopy(self.manifest)
                document["snapshot"]["discovery_sha256"] = hashlib.sha256(raw).hexdigest()
                with self.assertRaisesRegex(ValueError, "Candidate .* mismatch"):
                    self.run_stage(raw, document)

    def test_snapshot_and_expected_identity_are_both_required(self):
        for field in ("expected_doi", "expected_title", "expected_author", "expected_year"):
            document = copy.deepcopy(self.manifest)
            document["reviews"][0].pop(field)
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.run_stage(manifest=document)

    def test_duplicate_ids_and_duplicate_decisions_are_rejected(self):
        raw = json.dumps({"candidates": [self.row, self.row]}).encode()
        document = copy.deepcopy(self.manifest)
        document["snapshot"]["discovery_sha256"] = hashlib.sha256(raw).hexdigest()
        with self.assertRaisesRegex(ValueError, "Duplicate candidate IDs"):
            self.run_stage(raw, document)
        document = copy.deepcopy(self.manifest)
        document["reviews"].append(self.review)
        with self.assertRaisesRegex(ValueError, "Duplicate editorial"):
            self.run_stage(manifest=document)

    def test_conflicting_doi_fields_and_discovery_identity_conflicts_block(self):
        for change in ({"url": "https://doi.org/10.1234/other"}, {"identity_conflicts": [{"field": "author"}]},
                       {"status": "blocked_identity_conflict"}):
            raw = json.dumps({"candidates": [{**self.row, **change}]}).encode()
            document = copy.deepcopy(self.manifest)
            document["snapshot"]["discovery_sha256"] = hashlib.sha256(raw).hexdigest()
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.run_stage(raw, document)

    def test_rich_metadata_requires_explicit_provenance(self):
        document = copy.deepcopy(self.manifest)
        document["reviews"][0]["reviewed_metadata"] = {"title": "Magic and Mysticism: An Introduction to Western Esotericism",
            "publisher": "Rowman & Littlefield", "isbn": "9780742558366", "publication_type": "book"}
        with self.assertRaisesRegex(ValueError, "sourced rationale"):
            self.run_stage(manifest=document)
        document["reviews"][0]["metadata_note"] = "Print title page and publisher metadata inspected; subtitle variant preserved in this review"
        _, references, report = self.run_stage(manifest=document)
        self.assertEqual(report["accepted_count"], 1)
        self.assertEqual(references["records"][-1]["isbn"], "9780742558366")
        self.assertIn("Western Esotericism", references["records"][-1]["title"])

    def test_override_cannot_change_doi_or_promote_claim_evidence(self):
        for changes in ({"reviewed_metadata": {"doi": "10.1234/other"}, "metadata_note": "A note is not an identity decision"},
                        {"full_text_reviewed": True}, {"scientific_evidence_for_claim": True}, {"concept_ids": [True]}):
            document = copy.deepcopy(self.manifest)
            document["reviews"][0].update(changes)
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.run_stage(manifest=document)

    def test_sourced_author_correction_preserves_raw_identity_and_checks_final_metadata(self):
        original = {**self.row, "author": "Arthur A. Versluis"}
        raw = json.dumps({"candidates": [original]}).encode()
        message = {"DOI": self.row["doi"], "title": [self.row["title"]], "author": [{"given": "Arthur", "family": "Versluis"}],
                   "type": "book", "issued": {"date-parts": [[2007]]}}
        snapshot = {"doi": self.row["doi"], "metadata_source": "https://api.crossref.org/works/" + self.row["doi"],
                    "message": message, "message_sha256": message_digest(message), "response_sha256": "a" * 64,
                    "retrieved_at": "2026-12-03T12:00:00Z"}
        metadata_bytes = json.dumps({self.row["doi"]: snapshot}).encode()
        document = copy.deepcopy(self.manifest)
        document["snapshot"]["discovery_sha256"] = hashlib.sha256(raw).hexdigest()
        document["metadata_snapshot"] = {"sha256": hashlib.sha256(metadata_bytes).hexdigest()}
        review = document["reviews"][0]
        review.update(expected_author=original["author"], metadata_source=snapshot["metadata_source"],
                      metadata_response_sha256=snapshot["response_sha256"], metadata_message_sha256=snapshot["message_sha256"],
                      metadata_retrieved_at=snapshot["retrieved_at"], reviewed_metadata={"author": self.row["author"]},
                      metadata_note="Explicit correction verified against the pinned publisher-deposited author")
        with self.assertRaisesRegex(ValueError, "bound metadata verification"):
            stage(self.catalog, self.refs, raw, document, metadata_bytes=metadata_bytes)
        review["metadata_correction"] = {"candidate_id": self.row["id"], "original": {"author": original["author"]},
            "corrected": {"author": self.row["author"]}, "reviewer": review["reviewer"], "reviewed_at": review["reviewed_at"],
            "metadata_source": snapshot["metadata_source"], "reason": "Drop the unsupported middle initial using exact DOI metadata"}
        _, references, report = stage(self.catalog, self.refs, raw, document, metadata_bytes=metadata_bytes)
        self.assertEqual(report["accepted_count"], 1)
        self.assertEqual(references["records"][-1]["author"], self.row["author"])
        self.assertEqual(references["records"][-1]["review"]["expected_author"], original["author"])
        for field, change in (("original", {"author": "An unrelated author"}),
                              ("corrected", {"author": "An unrelated author"}),
                              ("metadata_source", "https://another.example/metadata")):
            altered = copy.deepcopy(document)
            altered["reviews"][0]["metadata_correction"][field] = change
            with self.subTest(field=field), self.assertRaises(ValueError):
                stage(self.catalog, self.refs, raw, altered, metadata_bytes=metadata_bytes)
        altered = copy.deepcopy(document)
        altered["reviews"][0]["metadata_correction"].update(original={"doi": self.row["doi"]}, corrected={"doi": "10.1234/other"})
        with self.assertRaisesRegex(ValueError, "author/year"):
            stage(self.catalog, self.refs, raw, altered, metadata_bytes=metadata_bytes)
        altered = copy.deepcopy(document)
        altered["reviews"][0]["reviewed_metadata"]["author"] = "An unrelated author"
        with self.assertRaisesRegex(ValueError, "overrides fail"):
            stage(self.catalog, self.refs, raw, altered, metadata_bytes=metadata_bytes)

    def test_possible_duplicates_are_reported_without_silent_merge(self):
        for updates in ({"doi": self.row["doi"]}, {"title": self.row["title"], "author": self.row["author"], "year": 2007,
                        "doi": "10.1234/other"}, {"title": self.row["title"] + ": An Introduction to Western Esotericism",
                        "author": self.row["author"], "year": 2007}):
            existing = copy.deepcopy(self.refs)
            existing["records"][0].update(updates)
            _, references, report = self.run_stage(references=existing)
            self.assertEqual(references["count"], 1)
            self.assertEqual(report["accepted_count"], 0)
            self.assertEqual(report["held_count"], 1)
            self.assertTrue(report["decisions"][0]["matches"])

    def test_doi_less_source_requires_explicit_null(self):
        row = {**self.row, "doi": None, "url": "https://publisher.example/book"}
        raw = json.dumps({"candidates": [row]}).encode()
        document = copy.deepcopy(self.manifest)
        document["snapshot"]["discovery_sha256"] = hashlib.sha256(raw).hexdigest()
        document["reviews"][0]["expected_doi"] = None
        self.assertEqual(self.run_stage(raw, document)[2]["accepted_count"], 1)
        document["reviews"][0].pop("expected_doi")
        with self.assertRaises(ValueError):
            self.run_stage(raw, document)

    def test_doi_normalization_does_not_infer_identifier_from_arbitrary_host(self):
        self.assertEqual(normalize_doi("HTTPS://DOI.ORG/10.1234/ABC"), "10.1234/abc")
        self.assertEqual(normalize_doi("http://dx.doi.org/10.1234/ABC"), "10.1234/abc")
        self.assertIsNone(candidate_doi({"url": "https://evil.example/10.1234/abc"}))
        with self.assertRaises(ValueError):
            normalize_doi("https://evil.example/10.1234/abc")


class HistoricalMigrationTest(unittest.TestCase):
    def test_only_prebound_historical_identity_can_be_migrated(self):
        row = {"id": "c1", "title": "A book", "author": "Ada Author", "year": 2020, "doi": "10.1234/a"}
        raw = json.dumps({"candidates": [row]}).encode()
        document = {"schema": "keum.bibliography.editorial-selection.v1", "source_artifact_sha256": hashlib.sha256(raw).hexdigest(),
                    "selections": [{"candidate_id": "c1", "candidate_doi": "10.1234/a", "candidate_title": "A book", "reviewer": "Historical reviewer"}]}
        migrated = migrate_selection(raw, document, "2026-12-03")
        self.assertEqual(migrated["selections"][0]["reviewer"], "Historical reviewer")
        self.assertEqual(migrated["selections"][0]["expected_author"], "Ada Author")
        self.assertEqual(migrated["migration"]["new_editorial_reviews"], 0)
        for changed in ({**document, "source_artifact_sha256": None}, {**document, "selections": [{"candidate_id": "c1"}]}):
            with self.assertRaises(ValueError):
                migrate_selection(raw, changed, "2026-12-03")

    def test_full_historical_batch_replays_all_412_decisions(self):
        def read(name):
            path = ROOT / "data" / name
            raw = path.read_bytes()
            return gzip.decompress(raw) if path.suffix == ".gz" else raw
        raw = read("bibliography_discovery_batch45_2026-12-03.json.gz")
        manifest = json.loads(read("bibliography_selection_batch45_2026-12-03.v2.json"))
        snapshots = json.loads(read("bibliography_metadata_batch45_2026-12-03.json.gz"))
        baseline = json.loads(read("bibliography_baseline_batch45_2026-12-03.json.gz"))
        corrections = json.loads(read("bibliography_editorial_corrections_batch45_2026-12-03.json"))
        historical = json.loads(read("bibliography_discovery_review_2026-12-03_batch45.json"))
        _, _, report = batch_stage(baseline["catalog"], baseline["references"], raw, manifest, snapshots, corrections)
        self.assertEqual((report["accepted_count"], report["held_count"]), (381, 31))
        self.assertEqual(report["decisions"], historical["decisions"])
        self.assertEqual(report["scientific_claims_verified"], 0)

    def test_new_books_replay_matches_canonical_records_and_links(self):
        manifest = json.loads((ROOT / "data/bibliography_import_books_2026-12-03.json").read_bytes())
        raw = gzip.decompress((ROOT / manifest["snapshot"]["path"]).read_bytes())
        baseline_raw = gzip.decompress((ROOT / manifest["baseline"]["path"]).read_bytes())
        self.assertEqual(hashlib.sha256(baseline_raw).hexdigest(), manifest["baseline"]["decompressed_sha256"])
        baseline = json.loads(baseline_raw)
        metadata_bytes = (ROOT / manifest["metadata_snapshot"]["path"]).read_bytes()
        catalog, references, report = stage(baseline["catalog"], baseline["references"], raw, manifest, metadata_bytes=metadata_bytes)
        self.assertEqual(report["accepted_count"], 2)
        current_refs = json.loads((ROOT / "data/references.json").read_bytes())["records"]
        current_cat = json.loads((ROOT / "data/catalog.json").read_bytes())
        added = set(report["accepted"])
        self.assertEqual([r for r in references["records"] if r["id"] in added], [r for r in current_refs if r["id"] in added])
        self.assertEqual([(c["id"], [r for r in c["bibliography"]["reference_ids"] if r in added]) for c in catalog],
                         [(c["id"], [r for r in c["bibliography"]["reference_ids"] if r in added]) for c in current_cat])
        for field, value in (("title", "An unrelated work"), ("author", "A Different Author"),
                             ("year", "1900"), ("publication_type", "journal-article")):
            changed_manifest = copy.deepcopy(manifest)
            changed_manifest["reviews"][0]["reviewed_metadata"][field] = value
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "Reviewed"):
                stage(baseline["catalog"], baseline["references"], raw, changed_manifest, metadata_bytes=metadata_bytes)
        for changed in (None, metadata_bytes + b"\n"):
            with self.assertRaisesRegex(ValueError, "Metadata snapshot integrity failure"):
                stage(baseline["catalog"], baseline["references"], raw, manifest, metadata_bytes=changed)
        tampered = json.loads(metadata_bytes)
        doi = manifest["reviews"][0]["expected_doi"]
        tampered["snapshots"][doi]["message"]["author"] = [{"given": "Wrong", "family": "Author"}]
        tampered_bytes = json.dumps(tampered).encode()
        tampered_manifest = copy.deepcopy(manifest)
        tampered_manifest["metadata_snapshot"]["sha256"] = hashlib.sha256(tampered_bytes).hexdigest()
        with self.assertRaisesRegex(ValueError, "bound metadata verification"):
            stage(baseline["catalog"], baseline["references"], raw, tampered_manifest, metadata_bytes=tampered_bytes)

    def test_separate_same_title_followup_replays_without_rewriting_history(self):
        manifest = json.loads((ROOT / "data/bibliography_import_held_titles_2026-12-03.json").read_bytes())
        report = json.loads((ROOT / "data/bibliography_import_held_titles_report_2026-12-03.json").read_bytes())
        raw = gzip.decompress((ROOT / manifest["snapshot"]["path"]).read_bytes())
        baseline_raw = gzip.decompress((ROOT / manifest["baseline"]["path"]).read_bytes())
        self.assertEqual(hashlib.sha256(baseline_raw).hexdigest(), manifest["baseline"]["decompressed_sha256"])
        baseline = json.loads(baseline_raw)
        metadata_bytes = (ROOT / manifest["metadata_snapshot"]["path"]).read_bytes()
        _, references, replay = stage(baseline["catalog"], baseline["references"], raw, manifest, metadata_bytes=metadata_bytes)
        self.assertEqual(replay["accepted_count"], 6)
        self.assertEqual(replay["accepted"], report["accepted"])
        self.assertEqual(replay["thematic_links"] - sum(len(c["bibliography"]["reference_ids"]) for c in baseline["catalog"]), 10)
        added = set(replay["accepted"])
        current = json.loads((ROOT / "data/references.json").read_bytes())["records"]
        self.assertEqual([r for r in references["records"] if r["id"] in added], [r for r in current if r["id"] in added])
        by_candidate = {r["review"]["candidate_id"]: r for r in references["records"] if r["id"] in added}
        for cid in ("candidate-00162", "candidate-00169", "candidate-01331"):
            self.assertEqual(by_candidate[cid]["publication_type"], "book-chapter")
            self.assertIn("container_isbn", by_candidate[cid])
            self.assertNotIn("isbns", by_candidate[cid])
        self.assertEqual(by_candidate["candidate-01400"]["author"], "Michael Hoskin")
        self.assertEqual(by_candidate["candidate-01400"]["review"]["expected_author"], "Michael A. Hoskin")
        self.assertEqual(by_candidate["candidate-02196"]["year"], "2009")
        self.assertFalse(by_candidate["candidate-00162"]["review"]["component_of"]["independent_whole_book"])
        historical = (ROOT / report["historical_report"]["path"]).read_bytes()
        self.assertEqual(hashlib.sha256(historical).hexdigest(), report["historical_report"]["sha256"])
        self.assertEqual((json.loads(historical)["accepted_count"], json.loads(historical)["held_count"]), (381, 31))

    def test_actual_later_run_cannot_reuse_old_two_book_decisions(self):
        manifest = json.loads((ROOT / "data/bibliography_import_books_2026-12-03.json").read_bytes())
        comparison = json.loads((ROOT / "data/bibliography_discovery_run_comparison_2026-12-03.json").read_bytes())
        new_raw = gzip.decompress((ROOT / comparison["retained_snapshots"]["new"]).read_bytes())
        new_digest = hashlib.sha256(new_raw).hexdigest()
        self.assertEqual(new_digest, comparison["new"]["discovery_sha256"])
        candidates = {c["id"]: c for c in json.loads(new_raw)["candidates"]}
        self.assertEqual(candidates["candidate-00185"]["title"], "Jacob Boehme and Theosophy")
        self.assertEqual(candidates["candidate-00206"]["title"], "The Western Esoteric Traditions: A Historical Introduction")
        baseline = json.loads(gzip.decompress((ROOT / manifest["baseline"]["path"]).read_bytes()))
        metadata_bytes = (ROOT / manifest["metadata_snapshot"]["path"]).read_bytes()
        with self.assertRaisesRegex(ValueError, "Discovery snapshot SHA-256 mismatch"):
            stage(baseline["catalog"], baseline["references"], new_raw, manifest, metadata_bytes=metadata_bytes)
        # Even rebinding only the manifest digest does not let the same local
        # candidate IDs approve the unrelated later publications.
        rebound = copy.deepcopy(manifest)
        rebound["snapshot"]["discovery_sha256"] = new_digest
        with self.assertRaisesRegex(ValueError, "Candidate DOI mismatch"):
            stage(baseline["catalog"], baseline["references"], new_raw, rebound, metadata_bytes=metadata_bytes)

    def test_historical_reports_remain_non_executable_provenance(self):
        report = historical_inventory(ROOT / "data")
        self.assertGreaterEqual(report["report_count"], 36)
        self.assertTrue(all(r["status"] == "historical_result_report_not_an_import_manifest" for r in report["reports"]))
        self.assertEqual(report["new_editorial_reviews"], 0)


if __name__ == "__main__":
    unittest.main()
