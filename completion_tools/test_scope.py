"""Adversarial checks for current/historical source separation and gate integrity."""
import copy
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest import mock

from completion_tools import snapshots, scope, workflows


class PinnedTreeTests(unittest.TestCase):
    def test_both_inventories_reproduce_independently_pinned_git_trees(self):
        for source, pinned in snapshots.PINNED.items():
            with self.subTest(source=source):
                inventory = snapshots.inventory(source)
                self.assertEqual(snapshots.tree_hash(inventory["files"]), pinned["tree"])
                changed = copy.deepcopy(inventory["files"])
                changed[0]["blob"] = "0" * 40
                self.assertNotEqual(snapshots.tree_hash(changed), pinned["tree"])

    def test_empty_tree_matches_git_known_object(self):
        self.assertEqual(snapshots.tree_hash([]), "4b825dc642cb6eb9a060e54bf8d69288fbee4904")

    def test_traversal_aliases_duplicates_and_symlinks_are_rejected(self):
        for name in ("../outside", "/absolute", "a/../outside", "a//b", "a\\b", ".git/config"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                snapshots.safe_name(name)
        row = {"path": "a", "mode": "100644", "blob": "a" * 40}
        with self.assertRaisesRegex(ValueError, "duplicate"):
            snapshots.tree_hash([row, row])
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "real").write_text("real")
            (root / "link").symlink_to(root / "real")
            with self.assertRaisesRegex(ValueError, "symlink"):
                snapshots.safe_file(root, "link")

    def test_reconstruction_uses_independent_inodes(self):
        # A tiny explicitly synthetic tree tests copy isolation, not a published checkpoint.
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            raw = b"original bytes\n"
            (root / "fixture.py").write_bytes(raw)
            row = {"path": "fixture.py", "mode": "100644", "blob": snapshots.git_hash("blob", raw),
                   "sha256": snapshots.sha256(raw), "size": len(raw), "retained": False}
            with mock.patch.object(snapshots, "inventory", return_value={"files": [row]}):
                with snapshots.reconstruct("main", root) as (reconstructed, _):
                    (reconstructed / "fixture.py").write_bytes(b"changed by a historical test")
            self.assertEqual((root / "fixture.py").read_bytes(), raw)

    def test_edited_retained_bytes_cannot_be_relabelled(self):
        raw = b"source"
        row = {"path": "source.py", "blob": snapshots.git_hash("blob", raw),
               "sha256": snapshots.sha256(raw), "size": len(raw), "retained": True}
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = root / snapshots.PACKAGE / "snapshots/main/files/source.py"
            path.parent.mkdir(parents=True)
            path.write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "bytes changed"):
                snapshots.original_bytes("main", row, root)


class ComposedByteScopeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temporary.cleanup)
        cls.root = Path(cls.temporary.name)
        names = set(scope.source_files()) | {scope.SELECTOR_MANIFEST.as_posix()}
        for path in (scope.ROOT / snapshots.PACKAGE / "snapshots").rglob("*"):
            if path.is_file():
                names.add(path.relative_to(scope.ROOT).as_posix())
        for name in names:
            target = cls.root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(scope.ROOT / name, target)
        # These tests target byte-scope enforcement; full historical data is
        # verified by the separate real snapshot execution, without synthetic claims.
        cls.inputs = mock.patch.object(scope, "original_input_files", return_value={})
        cls.inputs.start()
        cls.addClassCleanup(cls.inputs.stop)
        scope.freeze(cls.root)

    def mutate(self, name, transform, message, rebind=False):
        path = self.root / name
        old = path.read_bytes() if path.exists() else None
        frozen_path = self.root / scope.EXTENSION
        frozen_bytes = frozen_path.read_bytes()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(transform(old or b""))
            if rebind:
                frozen = json.loads(frozen_bytes)
                frozen["files_sha256"] = scope.source_files(self.root)
                frozen["source_digest_sha256"] = scope.digest(frozen["files_sha256"])
                frozen_path.write_text(json.dumps(frozen))
            with self.assertRaisesRegex(ValueError, message):
                scope.verify_byte_scope(self.root)
        finally:
            if old is None:
                path.unlink()
            else:
                path.write_bytes(old)
            frozen_path.write_bytes(frozen_bytes)

    def test_current_scope_is_distinct_from_both_historical_implementations(self):
        manifest, actual = scope.verify_byte_scope(self.root)
        self.assertIn("completion_tools/scope.py", manifest["new_source_files"])
        self.assertIn("research_tools/atmosphere_time_height.py", manifest["files_sha256"])
        self.assertFalse(manifest["independent_human_validation"])
        self.assertFalse(manifest["new_model_inference"])
        self.assertNotEqual(scope.digest(actual), scope.selector_manifest(self.root)["implementation_digest_sha256"])

    def test_selector_cannot_be_changed_even_with_rebound_current_manifest(self):
        self.mutate("concept_engine/selection_policy.py", lambda b: b + b"\n# changed\n",
                    "published implementation", rebind=True)

    def test_main_bibliography_and_atmosphere_sources_remain_protected(self):
        for name in ("bibliography_tools/ci_extension.py", "research_tools/atmosphere_time_height.py",
                     scope.MAIN_FIXTURE):
            with self.subTest(name=name):
                self.mutate(name, lambda b: b + b"\n# changed\n", "published implementation", rebind=True)

    def test_quality_threshold_cannot_be_weakened_with_rebound_manifest(self):
        self.mutate(".github/workflows/knowledge-integration.yml",
                    lambda b: b.replace(b"--min-exact-match 0.50", b"--min-exact-match 0.00"),
                    "workflow exceeds", rebind=True)

    def test_failures_cannot_be_ignored_with_rebound_manifest(self):
        self.mutate(".github/workflows/selector-v11.yml",
                    lambda b: b.replace(b"      - name: Replay all 216 retained v10",
                        b"      - continue-on-error: true\n        name: Replay all 216 retained v10"),
                    "workflow exceeds", rebind=True)

    def test_strict_source_check_cannot_be_removed(self):
        self.mutate(".github/workflows/bibliography-remediation.yml",
                    lambda b: b.replace(b"--online --fail-on-error", b"--online"), "workflow exceeds", rebind=True)

    def test_snapshot_verification_cannot_be_replaced_by_a_successful_echo(self):
        self.mutate(".github/workflows/rag-regression.yml",
                    lambda b: b.replace(b"python -m completion_tools.scope verify", b"echo verified"),
                    "workflow exceeds", rebind=True)

    def test_new_unbound_source_and_workflow_are_rejected(self):
        for name in ("completion_tools/unbound.py", ".github/workflows/unbound.yml"):
            with self.subTest(name=name):
                self.mutate(name, lambda _: b"unbound = True\n", "inventory or bytes changed")

    def test_published_checkpoint_bytes_cannot_be_refrozen(self):
        self.mutate(scope.SELECTOR_MANIFEST.as_posix(), lambda b: b + b"\n", "checkpoint changed")

    def test_a_published_inventory_cannot_be_rebound(self):
        self.mutate(snapshots.inventory_path("main").as_posix(), lambda b: b + b"\n", "inventory bytes changed")

    def test_independent_human_review_cannot_be_claimed_by_a_source_freeze(self):
        self.mutate(scope.EXTENSION.as_posix(),
                    lambda b: json.dumps({**json.loads(b), "independent_human_validation": True}).encode(),
                    "must not assert")


if __name__ == "__main__":
    unittest.main()
