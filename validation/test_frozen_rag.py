"""Reject reuse, substitutions and partial suites before a frozen model call."""
import copy
import json
from pathlib import Path
import tempfile
import unittest

from validation import frozen_rag as module


class FrozenSuiteTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root, self.package = Path(temporary.name), Path("data/synthetic-suite")
        self.path = self.root / self.package
        self.path.mkdir(parents=True)
        (self.root / "validation").mkdir()
        for name in ("frozen_rag.py", "rag_regression.py"):
            (self.root / "validation" / name).write_text("synthetic frozen harness")
        self.records = [{"id": cid, "label": cid, "description": "Synthetic original text"} for cid in ("a", "b", "c")]
        self.write("author-catalog.json", {"registry_text_sha256": "snapshot", "eligible_concepts": self.records})
        self.protocol = {"schema": "keum.frozen-rag-protocol.v1", "harness_sha256": module.sha(self.root / module.HARNESS),
                         "harness_dependencies_sha256": {"validation/rag_regression.py": module.sha(self.root / "validation/rag_regression.py")},
                         "author_packet_sha256": module.sha(self.path / "author-catalog.json"),
                         "thresholds": {"min_exact_match": 0.75}, "retrieval": "lexical", "k": 8,
                         "baseline_commit": "a" * 40, "case_count": 3, "language_counts": {"ru": 2, "en": 1},
                         "kind_counts": {"single": 1, "multi": 1, "abstain": 1}, "minimum_distinct_positive_targets": 2}
        self.write("protocol.json", self.protocol)
        self.benchmark = {"schema": "keum.rag_selection_benchmark.v1", "registry_text_sha256_at_authoring": "snapshot",
                          "registry_policy": "require_exact_snapshot", "independent_human_validation": False,
                          "pre_registration": {key: self.protocol[key] for key in ("thresholds", "retrieval", "k", "baseline_commit")},
                          "cases": [{"id": str(index), "query": f"Synthetic query {index}", "language": language,
                                     "kind": kind, "candidate_ids": ["a", "b", "c"], "relevant_ids": targets,
                                     "annotation_source_sha256": {row["id"]: module.digest(row) for row in self.records}}
                                    for index, (language, kind, targets) in enumerate((("ru", "single", ["a"]),
                                                                                  ("en", "multi", ["a", "b"]),
                                                                                  ("ru", "abstain", [])))]}
        self.benchmark["pre_registration"]["protocol_sha256"] = module.sha(self.path / "protocol.json")
        self.write("benchmark.json", self.benchmark)

    def write(self, name, value):
        (self.path / name).write_text(json.dumps(value), encoding="utf-8")

    def test_complete_source_bound_fixture_is_accepted_without_inference(self):
        self.assertEqual(module.check_package(self.package, self.root), self.protocol)

    def test_reuse_changed_hashes_labels_thresholds_and_subsets_fail(self):
        for mutate in (
            lambda b: b["cases"].pop(),
            lambda b: b["cases"][0].update(candidate_ids=["previously-exposed"]),
            lambda b: b["cases"][0].update(annotation_source_sha256={}),
            lambda b: b["cases"][1].update(relevant_ids=["a"]),
            lambda b: b["cases"][1].update(id="0"),
            lambda b: b["cases"][1].update(query="Synthetic query 0"),
            lambda b: b["pre_registration"].update(k=9),
            lambda b: b["pre_registration"].update(thresholds={"min_exact_match": 0.1}),
            lambda b: b.update(independent_human_validation=True),
        ):
            altered = copy.deepcopy(self.benchmark)
            mutate(altered)
            self.write("benchmark.json", altered)
            with self.subTest(mutation=mutate), self.assertRaises(ValueError):
                module.check_package(self.package, self.root)

    def test_changed_harness_dependency_is_rejected(self):
        (self.root / "validation/rag_regression.py").write_text("changed after authoring")
        with self.assertRaisesRegex(ValueError, "dependency changed"):
            module.check_package(self.package, self.root)

    def test_seal_and_existing_baseline_files_cannot_be_overwritten(self):
        self.write("seal.json", {"original": True})
        with self.assertRaisesRegex(ValueError, "cannot be replaced"):
            module.seal(self.package, self.root, self.root)
        left, right = self.root / "left", self.root / "right"
        left.write_text("new"); right.write_text("old")
        with self.assertRaisesRegex(ValueError, "differs"):
            module._copy_bound(left, right)
        self.assertEqual(right.read_text(), "old")

    def test_package_cannot_escape_repository_data(self):
        for path in ("../escape", "/tmp/suite", "data/../escape", "validation/suite"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                module.package_path(self.root, path)


if __name__ == "__main__":
    unittest.main()
