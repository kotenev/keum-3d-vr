"""Exercise missing-source and filename-alias boundaries of review intake."""
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from reconstruction import review_corpus as corpus
from reconstruction.validate_reviews import CHECKS, verify


class CompleteReviewCorpusTests(unittest.TestCase):
    def setUp(self):
        self.source = b"synthetic-source-for-validator-contract"
        self.digest = hashlib.sha256(self.source).hexdigest()
        self.original = {"schema": "keum.corpus.v2", "file_slots": 2, "records": [
            {"image_id": i, "filename": f"original-{i}.jpg", "sha256": self.digest,
             "original_size": [20, 10]} for i in (1, 4)]}
        self.babbitt = {"schema": "keum.babbitt.images.v1", "count": 1,
                        "records": [{"filename": "babbitt.jpg", "sha256": self.digest, "width": 20, "height": 10}]}
        self.links = {"schema": "keum.traceability.v5", "source_image_count": 4, "records": [
            {"concept_id": 1, "image_ids": [1], "candidate_image_ids": ["babbitt.jpg", "unbound.jpg"],
             "link_status": "unresolved", "review_status": "not-reviewed"}]}
        self.recovered = {"schema": "keum.recovered_manual_review_queue.v1", "records": []}

    def build(self):
        return corpus.build(self.original, self.babbitt, self.links, self.recovered)

    def test_sparse_original_ids_and_every_filename_have_explicit_mapping(self):
        before = copy.deepcopy(self.links)
        docs = self.build()
        aliases = docs["alias_map.json"]["filename_to_image_id"]
        self.assertEqual(aliases, {"original-1.jpg": 1, "original-4.jpg": 4, "babbitt.jpg": 5, "unbound.jpg": 6})
        self.assertEqual(docs["concept_image_links.json"]["records"][0]["candidate_image_ids"], [5, 6])
        self.assertEqual(self.links, before)
        self.assertEqual(docs["concept_image_links.json"]["records"][0]["review_status"], "not-reviewed")

    def test_duplicate_pixels_are_not_merged_as_semantic_reviews(self):
        docs = self.build()
        self.assertEqual(docs["source_manifest.json"]["duplicate_hash_groups"], [[1, 4, 5]])
        self.assertEqual(len(docs["review_queue.json"]["records"]), 4)
        self.assertEqual(docs["review_queue.json"]["summary"]["human_reviews_created"], 0)

    def test_unbound_source_cannot_pass_existing_completed_review_validator(self):
        docs = self.build()
        record = {"schema": "keum.manual-review.v2", "image_id": 6, "concept_id": 1, "status": "verified"}
        with self.assertRaisesRegex(ValueError, "source manifest needs dimensions"):
            verify(record, docs["source_manifest.json"], docs["concept_image_links.json"])

    def test_new_filename_alias_is_usable_by_strict_existing_validator(self):
        docs = self.build()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "babbitt.jpg").write_bytes(self.source)
            svg = b'<svg xmlns="http://www.w3.org/2000/svg"><path d="M0,0L1,1"/></svg>'
            (root / "candidate.svg").write_bytes(svg)
            review = {"schema": "keum.manual-review.v2", "image_id": 5, "concept_id": 1,
                      "image_size": [20, 10], "status": "verified", "coordinate_system": "source-image-pixels",
                      "scope": {"kind": "full_image"}, "reviewer": "Synthetic test fixture", "notes": "Contract test only",
                      "reviewed_at": "2026-01-01T00:00:00+00:00", "source": {"path": "babbitt.jpg", "sha256": self.digest},
                      "model": {"path": "candidate.svg", "kind": "svg", "sha256": hashlib.sha256(svg).hexdigest()},
                      "points": {"reference": [[0, 0], [1, 0], [0, 1]], "model": [[0, 0], [1, 0], [0, 1]]},
                      "point_usage": "validation_only", "alignment_method": "Synthetic fixture identity",
                      "checks": {key: {"status": "passed", "notes": "Synthetic contract fixture"} for key in CHECKS},
                      "acceptance": {"basis": "Synthetic exact point match", "rmse_px": 0, "max_error_px": 0}}
            result = verify(review, docs["source_manifest.json"], docs["concept_image_links.json"], source_root=root)
            self.assertTrue(result["manual_declaration_accepted"])
            self.assertFalse(result["independent_expert_review_established"])
            self.assertFalse(result["scientific_claim_verified"])

    def test_filename_collision_count_drift_unknown_id_and_bad_hash_are_rejected(self):
        cases = (
            ("collision", lambda: self.babbitt["records"][0].update(filename="original-1.jpg")),
            ("count", lambda: self.links.update(source_image_count=3)),
            ("unknown", lambda: self.links["records"][0].update(image_ids=[8])),
            ("hash", lambda: self.babbitt["records"][0].update(sha256="wrong")),
            ("path", lambda: self.links["records"][0].update(candidate_image_ids=["../unbound.jpg"])),
        )
        for label, mutate in cases:
            with self.subTest(label=label):
                self.setUp()
                mutate()
                with self.assertRaises(ValueError):
                    self.build()

    def test_bundle_replay_rejects_modified_aliases_even_after_rehash(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for key, value in (("corpus", self.original), ("babbitt", self.babbitt), ("links", self.links), ("recovered", self.recovered)):
                path = root / corpus.INPUTS[key]
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(corpus.encoded(value))
            output = root / "out"
            corpus.prepare(output, root)
            self.assertEqual(corpus.verify(output, root)["status"], "reproduced")
            alias = json.loads((output / "alias_map.json").read_bytes())
            alias["filename_to_image_id"]["babbitt.jpg"] = 1
            raw = corpus.encoded(alias)
            (output / "alias_map.json").write_bytes(raw)
            manifest = json.loads((output / "manifest.json").read_bytes())
            manifest["files"]["alias_map.json"] = {"sha256": corpus.sha(raw), "bytes": len(raw)}
            (output / "manifest.json").write_bytes(corpus.encoded(manifest))
            with self.assertRaisesRegex(ValueError, "does not reproduce"):
                corpus.verify(output, root)


if __name__ == "__main__":
    unittest.main()
