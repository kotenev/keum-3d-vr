import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from evaluate_selection import digest, registry_text
from knowledge_service import blinded_suite as intake
from knowledge_service.evaluation_acceptance import FIXTURE_GATES
from knowledge_service.test_runtime_state import graph


class BlindedIntakeTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root, self.g = Path(temporary.name), graph("Alpha")
        (self.root / "data").mkdir()
        (self.root / "data/catalog.json").write_text("[]")
        (self.root / "data/references.json").write_text("{}")
        self.paths = dict(benchmark="suite.json", declaration="declaration.json", policy="policy.json", model_metadata="model.json")
        (self.root / "concept_engine").mkdir()
        for name in intake.REQUIRED_IMPLEMENTATION_FILES:
            (self.root / name).write_text("# synthetic frozen implementation: " + name + "\n")
        files = {name: intake.bound(self.root, name)["sha256"] for name in intake.REQUIRED_IMPLEMENTATION_FILES}
        self.policy = {"schema": "keum.rag_implementation_freeze.v1", "frozen_at": "2026-01-01T00:00:00Z",
                       "implementation_files_sha256": files, "implementation_digest_sha256": digest(files)}
        self.declaration = {"schema": "keum.blinded-suite-declaration.v1", "suite_author": "Separate suite author",
                            "implementation_author": "Implementation author", "evaluation_operator": "Operator",
                            "suite_authored_at": "2026-01-02T00:00:00Z", "suite_sealed_at": "2026-01-03T00:00:00Z",
                            "implementer_had_seen_cases": False, "evaluation_started": False,
                            "labels_review_status": "Synthetic test data; no human validation claim"}
        self.benchmark = {"schema": "keum.rag_selection_benchmark.v1", "registry_policy": "require_exact_snapshot",
                          "registry_text_sha256_at_authoring": digest(registry_text(self.g)),
                          "pre_registration": {"retrieval": "lexical", "k": 8,
                                               "thresholds": {**FIXTURE_GATES, "min_end_to_end_exact_match": 0.8}},
                          "cases": [{"id": "synthetic", "query": "Read Alpha from this registry",
                                     "relevant_ids": ["concept:1"], "candidate_ids": ["concept:1"]}]}
        for key, value in (("policy", self.policy), ("declaration", self.declaration), ("benchmark", self.benchmark),
                           ("model_metadata", {"models": [{"name": "test-model", "digest": "a" * 64}]})):
            self.write(key, value)

    def write(self, key, value):
        (self.root / self.paths[key]).write_text(json.dumps(value))

    def prepare(self):
        return intake.prepare(self.root, self.paths, self.g, "2026-01-04T00:00:00Z")

    def test_exact_intake_is_reproducible_without_certifying_blinding(self):
        report = self.prepare()
        path = self.root / "frozen.json"
        path.write_text(json.dumps(report))
        self.assertEqual(intake.verify(self.root, path, self.g), report)
        self.assertFalse(report["blinding_independently_verified"])
        self.assertFalse(report["independent_human_validation"])
        (self.root / "concept_engine/selection_policy.py").write_text("# changed after authoring\n")
        with self.assertRaisesRegex(ValueError, "Implementation differs"):
            intake.verify(self.root, path, self.g)

    def test_seen_started_same_actor_and_wrong_chronology_are_rejected(self):
        for changed in ({"implementer_had_seen_cases": True}, {"evaluation_started": True},
                        {"suite_author": self.declaration["implementation_author"]},
                        {"suite_authored_at": "2025-12-01T00:00:00Z"},
                        {"suite_authored_at": "2026-01-02"}):
            self.write("declaration", {**self.declaration, **changed})
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                self.prepare()

    def test_known_exposed_questions_are_not_relabelled_as_independent(self):
        path = self.root / intake.EXPOSED[0]
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps({"cases": self.benchmark["cases"]}))
        with self.assertRaisesRegex(ValueError, "exposed question"):
            self.prepare()

    def test_model_manifest_thresholds_and_input_paths_fail_closed(self):
        report = self.prepare()
        path = self.root / "frozen.json"
        path.write_text(json.dumps(report))
        self.write("model_metadata", {"models": [{"name": "test-model", "digest": "b" * 64}]})
        with self.assertRaisesRegex(ValueError, "no longer matches"):
            intake.verify(self.root, path, self.g)
        with self.assertRaises(ValueError):
            intake.bound(self.root, "../escape.json")
        self.write("benchmark", {**self.benchmark, "pre_registration": {"thresholds": {}}})
        with self.assertRaisesRegex(ValueError, "Every gate"):
            self.prepare()

    def test_cli_freeze_never_overwrites_a_prior_manifest(self):
        output = self.root / "frozen.json"
        args = ["freeze", "--benchmark", self.paths["benchmark"], "--declaration", self.paths["declaration"],
                "--model-metadata", self.paths["model_metadata"], "--policy", self.paths["policy"], "--out", str(output)]
        with patch.object(intake, "ROOT", self.root), patch.object(intake, "build", return_value=self.g):
            self.assertEqual(intake.main(args), 0)
            initial = output.read_bytes()
            with self.assertRaises(FileExistsError):
                intake.main(args)
            self.assertEqual(output.read_bytes(), initial)

    def test_empty_or_partial_implementation_freeze_cannot_certify_intake(self):
        original = self.policy["implementation_files_sha256"]
        for files in ({}, {key: value for key, value in original.items() if not key.endswith("selection_policy.py")},
                      {**original, "concept_engine/selection_policy.py": ""}):
            self.write("policy", {**self.policy, "implementation_files_sha256": files, "implementation_digest_sha256": digest(files)})
            with self.subTest(files=list(files)), self.assertRaisesRegex(ValueError, "every required selector"):
                self.prepare()


if __name__ == "__main__":
    unittest.main()
