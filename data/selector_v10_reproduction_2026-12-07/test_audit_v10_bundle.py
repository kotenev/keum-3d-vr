"""Focused integrity checks for the capacity-only v10 replay adapter."""
from __future__ import annotations

import hashlib
import importlib.util
from pathlib import Path
import tempfile
import unittest


HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("audit_v10_bundle", HERE / "audit_v10_bundle.py")
adapter = importlib.util.module_from_spec(spec)
spec.loader.exec_module(adapter)


class CapacityAdapterTests(unittest.TestCase):
    def prepared(self, mib=384):
        return adapter.prepare_original_auditor(adapter.ROOT, mib)[0]

    def test_exact_pinned_source_and_original_verifier_are_used(self):
        original, provenance = adapter.prepare_original_auditor(adapter.ROOT, 384)
        raw = (adapter.ROOT / "evidence_tools/bundle.py").read_bytes()
        self.assertEqual(adapter.sha256(raw), adapter.ORIGINAL_MODULE_SHA256)
        self.assertEqual(provenance["original_snapshot_function_sha256"],
                         adapter.ORIGINAL_FUNCTION_SHA256)
        self.assertEqual(original.snapshot_commit.__globals__["SNAPSHOT_MAX_BYTES"],
                         384 * adapter.MIB)
        self.assertEqual(original.MAX_ARCHIVE_BYTES, 128 * adapter.MIB)
        self.assertEqual(original.MAX_MEMBER_BYTES, 32 * adapter.MIB)
        self.assertIs(original.verify.__globals__, original.__dict__)
        self.assertEqual(original.verify.__code__.co_filename,
                         str(adapter.ROOT / "evidence_tools/bundle.py"))

    def test_capacity_is_explicit_and_bounded(self):
        for value in (255, 513, True, 384.0, "384", -1):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "256 through 512"):
                adapter.prepare_original_auditor(adapter.ROOT, value)

    def test_modified_source_rejected_before_execution(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = root / "evidence_tools/bundle.py"
            path.parent.mkdir()
            path.write_bytes((adapter.ROOT / "evidence_tools/bundle.py").read_bytes() +
                             b"\nraise AssertionError('must never execute')\n")
            with self.assertRaisesRegex(ValueError, "source changed"):
                adapter.prepare_original_auditor(root, 384)

    def mocked_snapshot(self, original, *, name="retained.txt", mode="100644",
                        declared_size=None, raw=b"unchanged bytes\n", stream_raw=None):
        digest = hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()
        size = len(raw) if declared_size is None else declared_size
        header = f"{digest} blob {size}\n".encode()
        calls = []

        def fake_git(repository, *args, input_data=None):
            calls.append(args)
            if args[0] == "ls-tree":
                return f"{mode} blob {digest}\t{name}\0".encode()
            if args == ("cat-file", "--batch-check"):
                return header
            if args == ("cat-file", "--batch"):
                return header + (raw if stream_raw is None else stream_raw) + b"\n"
            raise AssertionError(args)

        original.snapshot_commit.__globals__["git_bytes"] = fake_git
        return calls

    def test_original_capacity_still_rejects_the_observed_tree_size(self):
        original = self.prepared(256)
        calls = self.mocked_snapshot(original, declared_size=adapter.EXPECTED_SNAPSHOT_BYTES)
        with tempfile.TemporaryDirectory() as temporary:
            with self.assertRaisesRegex(ValueError, "Excessive committed snapshot bytes"):
                original.snapshot_commit(adapter.ROOT, adapter.EXPECTED_HEAD,
                                         Path(temporary) / "snapshot")
        self.assertNotIn(("cat-file", "--batch"), calls)

    def test_expanded_capacity_still_rejects_excessive_tree(self):
        original = self.prepared()
        calls = self.mocked_snapshot(original, declared_size=384 * adapter.MIB + 1)
        with tempfile.TemporaryDirectory() as temporary:
            with self.assertRaisesRegex(ValueError, "Excessive committed snapshot bytes"):
                original.snapshot_commit(adapter.ROOT, adapter.EXPECTED_HEAD,
                                         Path(temporary) / "snapshot")
        self.assertNotIn(("cat-file", "--batch"), calls)

    def test_verified_blob_bytes_are_materialized(self):
        original = self.prepared()
        self.mocked_snapshot(original)
        with tempfile.TemporaryDirectory() as temporary:
            destination = Path(temporary) / "snapshot"
            self.assertEqual(original.snapshot_commit(adapter.ROOT, adapter.EXPECTED_HEAD,
                                                       destination), destination)
            self.assertEqual((destination / "retained.txt").read_bytes(), b"unchanged bytes\n")

    def test_tampered_blob_bytes_remain_rejected(self):
        original = self.prepared()
        self.mocked_snapshot(original, stream_raw=b"different bytes\n")
        with tempfile.TemporaryDirectory() as temporary:
            with self.assertRaisesRegex(ValueError, "Git blob bytes differ"):
                original.snapshot_commit(adapter.ROOT, adapter.EXPECTED_HEAD,
                                         Path(temporary) / "snapshot")

    def test_unsafe_path_and_symlink_mode_remain_rejected(self):
        for options, message in (({"name": "../escape"}, "Unsafe evidence path"),
                                 ({"mode": "120000"}, "nonregular committed snapshot")):
            with self.subTest(options=options), tempfile.TemporaryDirectory() as temporary:
                original = self.prepared()
                self.mocked_snapshot(original, **options)
                with self.assertRaisesRegex(ValueError, message):
                    original.snapshot_commit(adapter.ROOT, adapter.EXPECTED_HEAD,
                                             Path(temporary) / "snapshot")


if __name__ == "__main__":
    unittest.main(verbosity=2)
