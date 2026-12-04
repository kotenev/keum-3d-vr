import copy
import gzip
import hashlib
import json
from pathlib import Path
import unittest

from concept_engine.import_reviewed_bibliography import stage
from concept_engine.primary_author_evidence import canonical_digest, verify_primary_author
from concept_engine.verify_bibliography_batch import contributors_match

ROOT = Path(__file__).resolve().parents[1]


class PrimaryAuthorEvidenceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.manifest = json.loads((ROOT / "data/bibliography_import_affiliations_2026-12-03.json").read_bytes())
        cls.discovery = gzip.decompress((ROOT / cls.manifest["snapshot"]["path"]).read_bytes())
        cls.candidates = {row["id"]: row for row in json.loads(cls.discovery)["candidates"]}
        cls.metadata_bytes = (ROOT / cls.manifest["metadata_snapshot"]["path"]).read_bytes()
        cls.snapshots = json.loads(cls.metadata_bytes)["snapshots"]
        baseline_bytes = gzip.decompress((ROOT / cls.manifest["baseline"]["path"]).read_bytes())
        if hashlib.sha256(baseline_bytes).hexdigest() != cls.manifest["baseline"]["decompressed_sha256"]:
            raise AssertionError("Affiliation replay baseline is not the bound snapshot")
        cls.baseline = json.loads(baseline_bytes)
        cls.evidence_bytes = {}
        for review in cls.manifest["reviews"]:
            binding = review["primary_author_evidence"]
            cls.evidence_bytes[binding["snapshot_sha256"]] = (ROOT / binding["snapshot_path"]).read_bytes()

    def setUp(self):
        self.review = copy.deepcopy(self.manifest["reviews"][0])
        self.original = copy.deepcopy(self.candidates[self.review["candidate_id"]])
        self.snapshot = copy.deepcopy(self.snapshots[self.review["expected_doi"]])
        self.document = json.loads(self.evidence_bytes[self.review["primary_author_evidence"]["snapshot_sha256"]])
        # A small synthetic HTML document exercises raw parsing in CI without
        # committing the complete publisher HTML or depending on the network.
        tags = self.document["locator"]["tags"]
        lines = [""] * (max(tag["line"] for tag in tags) + 1)
        lines[0], lines[-1] = "<html><head>", "</head></html>"
        for tag in tags:
            lines[tag["line"] - 1] = tag["literal"]
        self.source_bytes = "\n".join(lines).encode()
        self.document["raw_source_sha256"] = hashlib.sha256(self.source_bytes).hexdigest()
        self.document["raw_source_bytes"] = len(self.source_bytes)
        self.document["reviewer"] = "Synthetic unit test fixture"
        self.review["primary_author_evidence"]["raw_source_sha256"] = self.document["raw_source_sha256"]
        self.rebind()

    def rebind(self):
        self.document["extraction_sha256"] = canonical_digest({key: self.document.get(key) for key in
            ("verified_metadata", "locator", "metadata_excerpts")})
        self.review["primary_author_evidence"]["extraction_sha256"] = self.document["extraction_sha256"]
        raw = json.dumps(self.document, ensure_ascii=False).encode()
        digest = hashlib.sha256(raw).hexdigest()
        self.review["primary_author_evidence"]["snapshot_sha256"] = digest
        self.proof_bytes = {digest: raw}
        self.raw_bytes = {self.document["raw_source_sha256"]: self.source_bytes}

    def proof(self, mode="raw_source", source_bytes=None):
        return verify_primary_author(self.original, self.review, self.snapshot, self.proof_bytes,
            self.raw_bytes if source_bytes is None and mode == "raw_source" else source_bytes, mode)

    def replay_stage(self, manifest=None, metadata_bytes=None, evidence_bytes=None, **options):
        return stage(self.baseline["catalog"], self.baseline["references"], self.discovery,
            self.manifest if manifest is None else manifest,
            metadata_bytes=self.metadata_bytes if metadata_bytes is None else metadata_bytes,
            primary_evidence_bytes=self.evidence_bytes if evidence_bytes is None else evidence_bytes,
            primary_mode=options.pop("primary_mode", "pinned_metadata_extraction"), **options)

    def test_raw_validation_and_explicit_replay_are_distinct(self):
        original = copy.deepcopy((self.original, self.review, self.snapshot))
        self.assertTrue(self.proof()["raw_source_revalidated"])
        self.assertFalse(self.proof("pinned_metadata_extraction")["raw_source_revalidated"])
        self.assertEqual((self.original, self.review, self.snapshot), original)
        with self.assertRaisesRegex(ValueError, "actual matching raw"):
            self.proof(source_bytes={})
        with self.assertRaisesRegex(ValueError, "must not imply raw"):
            self.proof("pinned_metadata_extraction", self.raw_bytes)
        with self.assertRaisesRegex(ValueError, "Unknown"):
            self.proof("automatic")

    def test_hashes_source_and_original_crossref_array_are_bound(self):
        raw_hash = self.document["raw_source_sha256"]
        with self.assertRaisesRegex(ValueError, "actual matching raw"):
            self.proof(source_bytes={raw_hash: self.source_bytes + b"\n"})
        key = self.review["primary_author_evidence"]["snapshot_sha256"]
        self.proof_bytes[key] += b"\n"
        with self.assertRaisesRegex(ValueError, "missing or changed"):
            self.proof()
        self.rebind()
        for field, value in (("primary_url", "https://different.example/source"),
                             ("raw_source_sha256", "0" * 64), ("extraction_sha256", "0" * 64),
                             ("original_crossref_authors", [{"given": "Harris", "family": "Friedman"}])):
            prior = copy.deepcopy(self.review["primary_author_evidence"])
            self.review["primary_author_evidence"][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.proof()
            self.review["primary_author_evidence"] = prior
        self.snapshot["message"]["author"] = [{"given": "Harris", "family": "Friedman"}]
        with self.assertRaisesRegex(ValueError, "Original Crossref author array"):
            self.proof()

    def test_rehashed_metadata_still_requires_the_original_identity(self):
        for field, value in (("doi", "10.1234/another-work"), ("title", "An unrelated work"), ("year", 2099),
                             ("authors", ["Another Person"])):
            with self.subTest(field=field):
                self.setUp()
                self.document["verified_metadata"][field] = value
                if field == "authors":
                    self.document["corrected_author"] = value[0]
                    self.review["primary_author_evidence"]["corrected_author"] = value[0]
                self.rebind()
                with self.assertRaisesRegex(ValueError, "DOI/title/year|author mismatch"):
                    self.proof()
                with self.assertRaises(ValueError):
                    self.proof("pinned_metadata_extraction")

    def test_rehashed_author_fragments_must_match_actual_source_lines(self):
        self.document["verified_metadata"]["authors"] = ["Another Person"]
        self.document["corrected_author"] = "Another Person"
        self.review["primary_author_evidence"]["corrected_author"] = "Another Person"
        for tag in self.document["locator"]["tags"]:
            if tag["name"] in ("author", "bepress_citation_author"):
                tag["content"] = "Person, Another" if tag["name"] == "bepress_citation_author" else "Another Person"
                tag["literal"] = '<meta name="' + tag["name"] + '" content="' + tag["content"] + '">'
        self.document["metadata_excerpts"] = [tag["literal"] for tag in self.document["locator"]["tags"]]
        self.rebind()
        with self.assertRaisesRegex(ValueError, "actual source bytes"):
            self.proof()

    def test_corporate_authors_and_unsupported_links_are_not_silently_removed(self):
        self.assertTrue(contributors_match("World Health Organization", [{"name": "World Health Organization"}]))
        self.assertFalse(contributors_match("Harris Friedman", self.snapshot["message"]["author"]))
        self.review["concept_ids"] = [477, 483, 487]
        with self.assertRaisesRegex(ValueError, "thematic links"):
            self.proof()
        manifest = copy.deepcopy(self.manifest)
        manifest["reviews"][0].pop("primary_author_evidence")
        with self.assertRaisesRegex(ValueError, "author_or_contributor_mismatch"):
            self.replay_stage(manifest)

    def test_pdf_replay_uses_exact_metadata_fragments_and_identity(self):
        review = self.manifest["reviews"][2]
        binding = review["primary_author_evidence"]
        original = self.candidates[review["candidate_id"]]
        snapshot = self.snapshots[review["expected_doi"]]
        proof = verify_primary_author(original, review, snapshot, self.evidence_bytes, None, "pinned_metadata_extraction")
        self.assertFalse(proof["raw_source_revalidated"])
        document = json.loads(self.evidence_bytes[binding["snapshot_sha256"]])
        for field, value in (("author", "A DIFFERENT AUTHOR"), ("title", "A DIFFERENT TITLE"),
                             ("doi", "DOI:10.1234/another-work"), ("year", "Published in 2099")):
            changed, changed_review = copy.deepcopy(document), copy.deepcopy(review)
            fragment = next(f for f in changed["locator"]["fragments"] if f["field"] == field)
            fragment["text"] = value
            changed["metadata_excerpts"] = [f["text"] for f in changed["locator"]["fragments"]]
            changed["extraction_sha256"] = canonical_digest({key: changed[key] for key in
                ("verified_metadata", "locator", "metadata_excerpts")})
            raw = json.dumps(changed, ensure_ascii=False).encode()
            digest = hashlib.sha256(raw).hexdigest()
            changed_review["primary_author_evidence"].update(snapshot_sha256=digest, extraction_sha256=changed["extraction_sha256"])
            with self.subTest(field=field), self.assertRaises(ValueError):
                verify_primary_author(original, changed_review, snapshot, {digest: raw}, None, "pinned_metadata_extraction")

    def test_actual_three_record_replay_matches_canonical_and_preserves_crossref(self):
        before = copy.deepcopy((self.manifest, self.baseline, self.snapshots))
        catalog, references, report = self.replay_stage()
        self.assertEqual(report["accepted_count"], 3)
        self.assertEqual(report["references"], 605)
        self.assertEqual(report["thematic_links"], 7319)
        self.assertTrue(all(not p["raw_source_revalidated"] for p in report["primary_author_evidence_verification"]))
        self.assertEqual((self.manifest, self.baseline, self.snapshots), before)
        self.assertEqual(hashlib.sha256(self.metadata_bytes).hexdigest(), self.manifest["metadata_snapshot"]["sha256"])
        added = set(report["accepted"])
        current = json.loads((ROOT / "data/references.json").read_bytes())["records"]
        self.assertEqual([r for r in references["records"] if r["id"] in added], [r for r in current if r["id"] in added])
        current_catalog = json.loads((ROOT / "data/catalog.json").read_bytes())
        self.assertEqual([(c["id"], [r for r in c["bibliography"]["reference_ids"] if r in added]) for c in catalog],
                         [(c["id"], [r for r in c["bibliography"]["reference_ids"] if r in added]) for c in current_catalog])
        initial = json.loads((ROOT / "data/bibliography_import_affiliations_report_2026-12-03.json").read_bytes())
        self.assertTrue(all(p["raw_source_revalidated"] for p in initial["primary_author_evidence_verification"]))
        self.assertEqual(initial["accepted"], report["accepted"])
        with self.assertRaisesRegex(ValueError, "actual matching raw"):
            self.replay_stage(primary_mode="raw_source")
        with self.assertRaisesRegex(ValueError, "missing or changed"):
            self.replay_stage(evidence_bytes={})

    def test_author_exception_cannot_bypass_other_metadata_or_contributor_role(self):
        for field, value in (("doi", "10.1234/another-work"), ("title", "An unrelated work"), ("year", "2099"),
                             ("author", "Another Person"), ("publication_type", "book"), ("pages", "999-1000"),
                             ("volume", "999"), ("issue", "999"), ("container_title", "Another Journal"),
                             ("publisher", "Another Publisher"), ("article_number", "XYZ"),
                             ("url", "https://another.example/incorrect"), ("isbn", "9781107191983"),
                             ("isbns", ["9781107191983"]), ("container_isbn", ["9781107191983"]),
                             ("contributor_role", "editor"), ("editor", "Another Person")):
            manifest = copy.deepcopy(self.manifest)
            manifest["reviews"][0]["reviewed_metadata"][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.replay_stage(manifest)
        for field in ("full_text_reviewed", "scientific_evidence_for_claim"):
            manifest = copy.deepcopy(self.manifest)
            manifest["reviews"][0][field] = True
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.replay_stage(manifest)

    def test_provider_error_cannot_masquerade_as_resolved_author_mismatch(self):
        metadata = json.loads(self.metadata_bytes)
        metadata["snapshots"][self.manifest["reviews"][0]["expected_doi"]]["error"] = "author_or_contributor_mismatch"
        raw = json.dumps(metadata).encode()
        manifest = copy.deepcopy(self.manifest)
        manifest["metadata_snapshot"]["sha256"] = hashlib.sha256(raw).hexdigest()
        with self.assertRaisesRegex(ValueError, "bound metadata verification"):
            self.replay_stage(manifest, metadata_bytes=raw)


if __name__ == "__main__":
    unittest.main()
