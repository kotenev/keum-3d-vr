"""Regression tests for review declarations; fixtures are not real approvals."""
import copy
import hashlib
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from validate_reviews import CHECKS, LINKS, MANIFEST, verify


class ManualReviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
        cls.links = json.loads(LINKS.read_text(encoding="utf-8"))

    def review(self):
        return {"schema": "keum.manual-review.v1", "image_id": 1, "concept_id": 21,
                "image_size": self.manifest["records"][0]["original_size"],
                "status": "draft", "reviewer": "", "notes": "",
                "points": {"reference": [], "model": []}, "shapes": []}

    def test_historical_draft_stays_unverified(self):
        result = verify(self.review(), self.manifest, self.links)
        self.assertFalse(result["geometry_verified"])
        self.assertFalse(result["source_bytes_verified"])
        self.assertTrue(result["legacy_record"])
        self.assertIsNone(result["rmse_px"])

    def test_old_weak_approval_cannot_be_promoted(self):
        review = self.review()
        review.update(status="verified", reviewer="expert", notes="inspected")
        review["points"] = {key: [[0, 0], [10, 0], [0, 10]] for key in ("reference", "model")}
        with self.assertRaisesRegex(ValueError, "legacy v1 verified"):
            verify(review, self.manifest, self.links)

    def test_current_concepts_are_available_without_old_upper_bound(self):
        review = self.review()
        review["concept_id"] = 581
        result = verify(review, self.manifest, self.links)
        self.assertEqual(result["concept_id"], 581)
        self.assertFalse(result["geometry_verified"])

    def test_missing_concept_and_boolean_ids_rejected(self):
        for field, value in (("concept_id", 582), ("concept_id", True), ("image_id", True)):
            with self.subTest(field=field, value=value):
                review = self.review()
                review[field] = value
                with self.assertRaises(ValueError):
                    verify(review, self.manifest, self.links)

    def test_draft_bounds_dimensions_and_types(self):
        for mutate in (
            lambda r: r["points"].update(reference=[[1e6, 1e6]]),
            lambda r: r["points"].update(reference=[[True, 1]]),
            lambda r: r["points"].update(reference=[[float("nan"), 1]]),
            lambda r: r.update(image_size=[100, 100]),
            lambda r: r.update(points=[]),
        ):
            review = self.review()
            mutate(review)
            with self.assertRaises(ValueError):
                verify(review, self.manifest, self.links)


class BoundReviewTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source_bytes = b"synthetic-source-fixture-not-a-biological-observation"
        self.model_bytes = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 80"><path d="M0 0L10 0L0 10Z"/></svg>'
        (self.root / "source.bin").write_bytes(self.source_bytes)
        (self.root / "model.svg").write_bytes(self.model_bytes)
        self.source_sha = hashlib.sha256(self.source_bytes).hexdigest()
        self.model_sha = hashlib.sha256(self.model_bytes).hexdigest()
        self.manifest = {"records": [{"image_id": 205, "original_size": [100, 80], "sha256": self.source_sha}]}
        self.links = {"records": [{"concept_id": 900, "link_status": "unresolved"}]}
        self.now = datetime(2026, 12, 4, 12, tzinfo=timezone.utc)

    def review(self):
        return {
            "schema": "keum.manual-review.v2", "image_id": 205, "concept_id": 900,
            "image_size": [100, 80], "coordinate_system": "source-image-pixels",
            "status": "verified", "reviewer": "synthetic-test-reviewer",
            "reviewed_at": "2026-12-04T11:00:00Z", "notes": "Synthetic regression fixture only.",
            "source": {"path": "source.bin", "sha256": self.source_sha},
            "model": {"path": "model.svg", "sha256": self.model_sha, "kind": "svg"},
            "scope": {"kind": "region", "bounds": [0, 0, 20, 20]},
            "point_usage": "validation_only", "alignment_method": "identity in source pixels",
            "checks": {key: {"status": "passed", "notes": "Explicit synthetic test decision."} for key in CHECKS},
            "acceptance": {"rmse_px": 1, "max_error_px": 2, "basis": "Synthetic fixed regression thresholds."},
            "points": {key: [[0, 0], [10, 0], [0, 10]] for key in ("reference", "model")}
        }

    def check(self, review=None, **kwargs):
        options = {"source_root": self.root, "model_root": self.root, "now": self.now}
        options.update(kwargs)
        return verify(review or self.review(), self.manifest, self.links, **options)

    def test_bound_scoped_declaration_and_sparse_ids(self):
        result = self.check()
        self.assertTrue(result["geometry_verified"])
        self.assertTrue(result["manual_declaration_accepted"])
        self.assertTrue(result["source_bytes_verified"])
        self.assertTrue(result["model_bytes_verified"])
        self.assertEqual(result["verification_scope"]["bounds"], [0, 0, 20, 20])
        self.assertEqual(result["rmse_px"], 0)
        self.assertEqual(result["max_error_px"], 0)
        self.assertEqual(result["catalog_link_status"], "unresolved")
        self.assertFalse(result["independent_expert_review_established"])
        self.assertFalse(result["scientific_claim_verified"])

    def test_missing_original_never_becomes_verified(self):
        (self.root / "source.bin").unlink()
        with self.assertRaisesRegex(ValueError, "source artifact is missing"):
            self.check()

    def test_no_byte_roots_cannot_approve_only_a_hash(self):
        with self.assertRaisesRegex(ValueError, "source bytes are required"):
            self.check(source_root=None, model_root=None)

    def test_forged_source_binding_rejected(self):
        review = self.review()
        review["source"]["sha256"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "source binding disagrees"):
            self.check(review)

    def test_changed_source_and_model_bytes_reopen_review(self):
        for filename, match in (("source.bin", "source bytes"), ("model.svg", "model bytes")):
            with self.subTest(filename=filename):
                path = self.root / filename
                original = path.read_bytes()
                path.write_bytes(original + b"changed")
                with self.assertRaisesRegex(ValueError, match):
                    self.check()
                path.write_bytes(original)

    def test_candidates_and_model_json_artifacts_supported(self):
        for kind in ("candidates_json", "model_json"):
            with self.subTest(kind=kind):
                review = self.review()
                model = self.root / "model.json"
                data = ({"schema": "keum.reconstruction.v1", "sha256": self.source_sha,
                         "original_size": [100, 80], "image_id": 1,
                         "geometry": {"lines": [{"xyxy": [0, 0, 10, 10]}], "circles": [], "polygons": []}}
                        if kind == "candidates_json" else
                        {"schema": "keum.graph.v1", "metadata": {"entity_id": 900},
                         "nodes": [{"id": "n1", "position": [0, 0, 0]}], "edges": []})
                model.write_text(json.dumps(data), encoding="utf-8")
                review["model"] = {"path": model.name, "sha256": hashlib.sha256(model.read_bytes()).hexdigest(), "kind": kind}
                self.assertTrue(self.check(review)["model_bytes_verified"])

    def test_candidate_metadata_cannot_claim_another_source(self):
        for kind in ("candidates_json", "model_json"):
            review = self.review()
            model = self.root / "candidates.json"
            model.write_text(json.dumps({"schema": "keum.reconstruction.v1", "sha256": "0" * 64, "original_size": [100, 80]}))
            review["model"] = {"path": model.name, "sha256": hashlib.sha256(model.read_bytes()).hexdigest(), "kind": kind}
            with self.subTest(kind=kind), self.assertRaisesRegex(ValueError, "different source"):
                self.check(review)

    def test_wrong_model_representation_or_concept_rejected(self):
        for content, kind, message in ((b"not an SVG", "svg", "readable SVG"),
                                       (b"{}", "model_json", "nonempty object"),
                                       (b'{"hello":"world"}', "model_json", "unsupported geometry schema"),
                                       (b'<svg xmlns="http://www.w3.org/2000/svg"/>', "svg", "no graphics"),
                                       (b'{"schema":"keum.graph.v1","metadata":{"entity_id":900},"nodes":[],"edges":[]}', "model_json", "nonempty node"),
                                       (b'{"schema":"keum.graph.v1","metadata":{"entity_id":901}}', "model_json", "another concept")):
            review = self.review()
            model = self.root / "other.model"
            model.write_bytes(content)
            review["model"] = {"path": model.name, "sha256": hashlib.sha256(content).hexdigest(), "kind": kind}
            with self.subTest(kind=kind, message=message), self.assertRaisesRegex(ValueError, message):
                self.check(review)

    def test_missing_or_unrecognized_model_rejected(self):
        for mutate in (lambda r: r.pop("model"), lambda r: r["model"].update(kind="unknown")):
            review = self.review()
            mutate(review)
            with self.assertRaises(ValueError):
                self.check(review)

    def test_outlier_exceeding_limit_is_not_verified(self):
        review = self.review()
        review["points"]["model"][2] = [0, 15]
        with self.assertRaisesRegex(ValueError, "exceeds declared acceptance"):
            self.check(review)

    def test_all_review_checks_and_explanations_required(self):
        for key in CHECKS:
            with self.subTest(key=key):
                review = self.review()
                review["checks"][key]["notes"] = " "
                with self.assertRaisesRegex(ValueError, "review check"):
                    self.check(review)
        review = self.review()
        review["checks"].pop("topology")
        with self.assertRaisesRegex(ValueError, "all scoped review checks"):
            self.check(review)

    def test_no_labels_is_explicit_scoped_decision(self):
        review = self.review()
        review["checks"]["text_labels"] = {"status": "not_applicable", "notes": "The reviewed region has no labels."}
        self.assertTrue(self.check(review)["manual_declaration_accepted"])
        review["checks"]["topology"]["status"] = "not_applicable"
        with self.assertRaisesRegex(ValueError, "topology"):
            self.check(review)

    def test_invalid_missing_or_future_timestamps_rejected(self):
        for timestamp in (None, "2026-12-04T11:00:00", "2026-12-04T13:00:00Z", "not-a-date"):
            review = self.review()
            review["reviewed_at"] = timestamp
            with self.subTest(timestamp=timestamp), self.assertRaisesRegex(ValueError, "reviewed_at"):
                self.check(review)

    def test_three_distinct_validation_points_required(self):
        for points, use in (([[1, 1]] * 3, "validation_only"), ([[0, 0], [10, 0], [0, 10]], "alignment_fitting")):
            review = self.review()
            review["points"] = {key: copy.deepcopy(points) for key in ("reference", "model")}
            review["point_usage"] = use
            with self.assertRaises(ValueError):
                self.check(review)

    def test_scope_and_coordinate_frame_required(self):
        for mutate in (
            lambda r: r.pop("scope"),
            lambda r: r.update(coordinate_system="model-pixels"),
            lambda r: r["scope"].update(bounds=[0, 0, 5, 5]),
            lambda r: r["scope"].update(kind="full_image"),
        ):
            review = self.review()
            mutate(review)
            with self.assertRaises(ValueError):
                self.check(review)

    def test_limits_are_finite_and_have_a_basis(self):
        for value in (True, -1, float("nan"), float("inf")):
            review = self.review()
            review["acceptance"]["rmse_px"] = value
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "finite nonnegative"):
                self.check(review)
        review = self.review()
        review["acceptance"]["basis"] = ""
        with self.assertRaises(ValueError):
            self.check(review)

    def test_duplicate_manifest_ids_rejected(self):
        self.manifest["records"].append(copy.deepcopy(self.manifest["records"][0]))
        with self.assertRaisesRegex(ValueError, "duplicate image ID"):
            self.check()

    def test_artifacts_cannot_escape_roots(self):
        review = self.review()
        review["model"]["path"] = "../model.svg"
        with self.assertRaisesRegex(ValueError, "inside its data root"):
            self.check(review)


if __name__ == "__main__":
    unittest.main()
