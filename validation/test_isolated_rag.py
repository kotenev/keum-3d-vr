"""Reject post-seal substitutions and contract changes before any inference."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from validation import isolated_rag as module


class SealedSuiteTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(); self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name); self.package = self.root / module.PACKAGE
        self.package.mkdir(parents=True)
        harness = self.root / "validation/isolated_rag.py"; harness.parent.mkdir()
        harness.write_bytes(b"synthetic pinned harness")
        self.write("author-catalog.json", {"registry_text_sha256": "snapshot",
                   "eligible_concepts": [{"id": "a"}, {"id": "b"}, {"id": "c"}]})
        self.protocol = {"schema": "keum.isolated-rag-protocol.v1",
            "harness_sha256": module.sha(harness), "author_packet_sha256": module.sha(self.package / "author-catalog.json"),
            "thresholds": {"min_exact_match": .75}, "retrieval": "lexical", "k": 8,
            "baseline_commit": "f" * 40, "case_count": 3,
            "language_counts": {"ru": 2, "en": 1}, "kind_counts": {"single": 1, "multi": 1, "abstain": 1}}
        self.write("protocol.json", self.protocol)
        self.benchmark = {"registry_text_sha256_at_authoring": "snapshot", "independent_human_validation": False,
            "pre_registration": {key: self.protocol[key] for key in ("thresholds", "retrieval", "k", "baseline_commit")},
            "cases": [{"query": f"Synthetic {i}", "language": language, "kind": kind,
                "candidate_ids": ["a", "b", "c"], "relevant_ids": targets,
                "annotation_source_sha256": {cid: "source" for cid in ("a", "b", "c")}}
                for i, (language, kind, targets) in enumerate((("ru", "single", ["a"]),
                    ("en", "multi", ["a", "b"]), ("ru", "abstain", [])))]}
        self.benchmark["pre_registration"]["protocol_sha256"] = module.sha(self.package / "protocol.json")
        self.write("benchmark.json", self.benchmark)

    def write(self, name, value):
        (self.package / name).write_text(json.dumps(value), encoding="utf-8")

    def test_contract_subsets_and_threshold_changes_fail_before_subprocess(self):
        self.assertEqual(module.check_package(self.root), self.protocol)
        for mutate in (
            lambda b: b["cases"].pop(),
            lambda b: b["pre_registration"].update(k=9),
            lambda b: b["pre_registration"].update(thresholds={"min_exact_match": .5}),
            lambda b: b["pre_registration"].update(retrieval="fixture"),
            lambda b: b.update(independent_human_validation=True),
            lambda b: b["cases"][0].update(candidate_ids=["previously-exposed"]),
            lambda b: b["cases"][0].update(annotation_source_sha256={}),
            lambda b: b["cases"][1].update(relevant_ids=["a"]),
        ):
            with self.subTest(mutation=mutate):
                value = copy.deepcopy(self.benchmark); mutate(value); self.write("benchmark.json", value)
                with patch.object(module.subprocess, "run", side_effect=AssertionError("No inference permitted")), self.assertRaises(ValueError):
                    module.check_package(self.root)

    def test_post_seal_case_substitution_is_rejected(self):
        for name in ("declaration.json", "model-metadata.json", "intake.json"):
            self.write(name, {})
        self.write("seal.json", {"files_sha256": {name: module.sha(self.package / name)
                   for name in module.FILES + ("intake.json",)},
                   "harness_sha256": module.sha(self.root / "validation/isolated_rag.py")})
        modified = copy.deepcopy(self.benchmark); modified["cases"][0]["query"] = "Changed after seal"
        self.write("benchmark.json", modified)
        with patch.object(module.subprocess, "run", side_effect=AssertionError("No inference permitted")), self.assertRaisesRegex(ValueError, "Sealed input changed"):
            module.verify(self.root, self.root)

    def test_existing_seal_or_result_cannot_be_overwritten(self):
        self.write("seal.json", {})
        with self.assertRaisesRegex(ValueError, "never be replaced"):
            module.seal(self.root, self.root)
        result = self.root / "original-failure.json"; result.write_text('{"status":"failed"}')
        with self.assertRaises(FileExistsError):
            module.save_new(result, {"status": "passed"})
        self.assertEqual(json.loads(result.read_text()), {"status": "failed"})

    def test_unexpected_model_is_rejected_before_output_or_inference(self):
        self.protocol.update(model="pinned-model", model_digest="a" * 64)
        self.write("protocol.json", self.protocol)
        observed = self.root / "observed.json"; observed.write_text(json.dumps({"models": [{"name": "pinned-model", "digest": "b" * 64}]}))
        with patch.object(module, "verify", return_value=(self.root, {})), \
             patch.object(module.subprocess, "run", side_effect=AssertionError("No inference permitted")), \
             self.assertRaisesRegex(ValueError, "Observed model differs"):
            module.run(self.root, self.root / "output", observed, self.root)
        self.assertFalse((self.root / "output").exists())


if __name__ == "__main__":
    unittest.main()
