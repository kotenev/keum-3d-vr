"""Focused offline rejection tests for the unchanged, pinned transport logic."""
import base64
from contextlib import contextmanager, redirect_stdout
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch


SPEC = importlib.util.spec_from_file_location("byte_assembler", Path(__file__).with_name("assemble.py"))
ASSEMBLER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ASSEMBLER)


def command(root, *arguments, data=None):
    return subprocess.check_output(["git", "-C", str(root), *arguments], input=data,
                                   stderr=subprocess.DEVNULL).decode().strip()


class ExactTransportTests(unittest.TestCase):
    def setUp(self):
        scratch = Path(__file__).resolve().parents[1] / "build/transfer-validation"
        scratch.mkdir(parents=True, exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(prefix="focused-", dir=scratch)
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        command(self.root, "init", "--quiet")
        empty_tree = command(self.root, "mktree", data=b"")
        base_raw = (f"tree {empty_tree}\nauthor Test <test@example.invalid> 1 +0000\n"
                    "committer Test <test@example.invalid> 1 +0000\n\nBase\n").encode()
        self.base = command(self.root, "hash-object", "-t", "commit", "-w", "--stdin", data=base_raw)
        self.small = command(self.root, "hash-object", "-w", "--stdin", data=b"small exact data\n")
        large_raw = b"multipart exact contents\x00\xff\n"
        self.large = ASSEMBLER.object_sha("blob", large_raw)
        # Build the expected tree object directly; the assembled blob does not
        # exist yet. This ensures a successful run really reconstructs it.
        tree_raw = (b"100644 large.bin\0" + bytes.fromhex(self.large)
                    + b"100644 small.txt\0" + bytes.fromhex(self.small))
        self.tree = command(self.root, "hash-object", "-t", "tree", "-w", "--stdin", data=tree_raw)
        commit_raw = (f"tree {self.tree}\nparent {self.base}\n"
                      "author Test <test@example.invalid> 2 +0000\n"
                      "committer Test <test@example.invalid> 2 +0000\n\nExact final\n").encode()
        self.final = ASSEMBLER.object_sha("commit", commit_raw)
        parts = []
        for index, raw in enumerate((large_raw[:10], large_raw[10:]), 1):
            path = f"ci-transfer/parts/{self.large}.part-{index:02}"
            target = self.root / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(raw)
            parts.append({"path": path, "bytes": len(raw),
                          "sha256": hashlib.sha256(raw).hexdigest(),
                          "git_blob_sha": ASSEMBLER.object_sha("blob", raw)})
        self.manifest = {
            "schema": "keum.exact-git-object-transport.v1", "base_commit": self.base,
            "base_tree": empty_tree, "destination_branch": ASSEMBLER.DESTINATION_BRANCH,
            "multipart_blobs": [{"original_path": "large.bin", "bytes": len(large_raw),
                                 "sha256": hashlib.sha256(large_raw).hexdigest(),
                                 "git_blob_sha": self.large, "parts": parts}],
            "commits": [{"commit_sha": self.final, "tree_sha": self.tree,
                         "raw_commit_base64": base64.b64encode(commit_raw).decode(),
                         "entries": [{"path": path, "sha": sha, "mode": "100644", "type": "blob"}
                                     for path, sha in (("large.bin", self.large), ("small.txt", self.small))]}]}
        self.save_manifest()

    def save_manifest(self):
        (self.root / "ci-transfer/manifest.json").write_text(json.dumps(self.manifest))

    @contextmanager
    def guarded(self, *, branch=None):
        previous = Path.cwd()
        original_git = ASSEMBLER.git

        def guarded_git(*arguments, **kwargs):
            self.assertNotIn(arguments[0], ("push", "fetch", "ls-remote", "update-ref"))
            return original_git(*arguments, **kwargs)

        with patch.object(ASSEMBLER, "BASE_COMMIT", self.base), \
             patch.object(ASSEMBLER, "EXPECTED_COMMITS", (self.final,)), \
             patch.object(ASSEMBLER, "git", side_effect=guarded_git), \
             patch.object(ASSEMBLER, "remote_head", side_effect=AssertionError("Remote contact forbidden")) as remote, \
             patch.dict(os.environ, {"GITHUB_REPOSITORY": ASSEMBLER.REPOSITORY,
                                     "GITHUB_REF": branch or ASSEMBLER.TRANSPORT_REF}), \
             redirect_stdout(io.StringIO()):
            os.chdir(self.root)
            try:
                yield
            finally:
                os.chdir(previous)
                remote.assert_not_called()
                self.assertEqual(command(self.root, "for-each-ref", "--format=%(refname)"), "")

    def test_exact_restore_has_no_initial_large_blob_and_never_touches_remote_or_refs(self):
        with self.assertRaises(subprocess.CalledProcessError):
            command(self.root, "cat-file", "-e", self.large)
        with self.guarded():
            ASSEMBLER.main(["--verify-only"])
        self.assertEqual(command(self.root, "rev-parse", self.final + "^{tree}"), self.tree)
        receipt = json.loads((self.root / "build/github-byte-transfer/receipt.json").read_text())
        self.assertEqual(receipt["status"], "verified_only")
        self.assertFalse(receipt["publication_attempted"])
        self.assertEqual(receipt["verified_publication_blob_count"], 2)

    def test_changed_part_is_rejected_before_publication(self):
        target = self.root / self.manifest["multipart_blobs"][0]["parts"][0]["path"]
        target.write_bytes(b"!" + target.read_bytes()[1:])
        with self.guarded(), self.assertRaisesRegex(ValueError, "Part changed"):
            ASSEMBLER.main(["--verify-only"])

    def test_missing_part_is_rejected_before_publication(self):
        (self.root / self.manifest["multipart_blobs"][0]["parts"][0]["path"]).unlink()
        with self.guarded(), self.assertRaises(FileNotFoundError):
            ASSEMBLER.main(["--verify-only"])

    def test_wrong_transport_branch_is_rejected_before_remote_access(self):
        with self.guarded(branch="refs/heads/main"), self.assertRaisesRegex(ValueError, "Wrong transport branch"):
            ASSEMBLER.main([])

    def test_wrong_publication_branch_is_rejected_before_remote_access(self):
        self.manifest["destination_branch"] = "main"
        self.save_manifest()
        with self.guarded(), self.assertRaisesRegex(ValueError, "Wrong publication branch"):
            ASSEMBLER.main([])

    def test_changed_commit_metadata_is_rejected_even_with_the_same_tree(self):
        row = self.manifest["commits"][0]
        raw = base64.b64decode(row["raw_commit_base64"])
        row["raw_commit_base64"] = base64.b64encode(raw.replace(b"Exact final", b"Changed message")).decode()
        self.save_manifest()
        with self.guarded(), self.assertRaisesRegex(ValueError, "Exact original commit identity"):
            ASSEMBLER.main(["--verify-only"])

    def test_changed_entry_mode_cannot_restore_the_expected_tree(self):
        self.manifest["commits"][0]["entries"][0]["mode"] = "100755"
        self.save_manifest()
        with self.guarded(), self.assertRaisesRegex(ValueError, "Publication tree differs"):
            ASSEMBLER.main(["--verify-only"])

    def test_missing_small_publication_blob_is_rejected(self):
        (self.root / ".git/objects" / self.small[:2] / self.small[2:]).unlink()
        with self.guarded(), self.assertRaises(subprocess.CalledProcessError):
            ASSEMBLER.main(["--verify-only"])

    def local_remote(self):
        remote = self.root / "local-bare-remote"
        remote.mkdir()
        command(remote, "init", "--bare", "--quiet")
        # A URL alone needs no fetch refspec or local remote-tracking refs.
        command(self.root, "config", "remote.origin.url", str(remote))
        self.assertEqual(command(self.root, "remote", "get-url", "origin"), str(remote))
        return remote

    @contextmanager
    def local_publication(self):
        """Allow only the exact create-only command and a local bare origin."""
        previous = Path.cwd()
        original_git = ASSEMBLER.git
        calls = []
        ref = "refs/heads/" + ASSEMBLER.DESTINATION_BRANCH
        expected = ("push", "--porcelain", "--force-with-lease=" + ref + ":",
                    "origin", self.final + ":" + ref)

        def guarded_git(*arguments, **kwargs):
            if arguments[0] == "push":
                self.assertEqual(arguments, expected)
                calls.append(arguments)
            self.assertNotIn(arguments[0], ("fetch", "update-ref"))
            return original_git(*arguments, **kwargs)

        with patch.object(ASSEMBLER, "BASE_COMMIT", self.base), \
             patch.object(ASSEMBLER, "EXPECTED_COMMITS", (self.final,)), \
             patch.object(ASSEMBLER, "git", side_effect=guarded_git), \
             patch.dict(os.environ, {"GITHUB_REPOSITORY": ASSEMBLER.REPOSITORY,
                                     "GITHUB_REF": ASSEMBLER.TRANSPORT_REF}), \
             redirect_stdout(io.StringIO()):
            origin = Path(command(self.root, "remote", "get-url", "origin"))
            self.assertTrue(origin.resolve().is_relative_to(self.root))
            self.assertTrue(origin.is_dir())
            os.chdir(self.root)
            try:
                yield calls
            finally:
                os.chdir(previous)
                self.assertEqual(command(self.root, "for-each-ref", "--format=%(refname)"), "")

    def test_create_only_lease_creates_the_absent_branch_on_a_local_bare_remote(self):
        remote = self.local_remote()
        with self.local_publication() as calls:
            ASSEMBLER.main([])
        ref = "refs/heads/" + ASSEMBLER.DESTINATION_BRANCH
        self.assertEqual(len(calls), 1)
        self.assertEqual(command(remote, "for-each-ref", "--format=%(refname) %(objectname)"),
                         ref + " " + self.final)
        receipt = json.loads((self.root / "build/github-byte-transfer/receipt.json").read_text())
        self.assertEqual(receipt["status"], "verified_and_published")
        self.assertEqual(receipt["remote_head_sha"], self.final)

    def test_create_only_lease_rejects_a_racing_ancestor_without_changing_it(self):
        remote = self.local_remote()
        for kind, sha in (("commit", self.base), ("tree", self.manifest["base_tree"])):
            raw = subprocess.check_output(["git", "-C", str(self.root), "cat-file", kind, sha])
            self.assertEqual(command(remote, "hash-object", "-t", kind, "-w", "--stdin", data=raw), sha)
        ref = "refs/heads/" + ASSEMBLER.DESTINATION_BRANCH
        original_remote_head = ASSEMBLER.remote_head

        def race_after_absence_check(queried):
            actual = original_remote_head(queried)
            self.assertIsNone(actual)
            command(remote, "update-ref", ref, self.base)
            return actual

        with self.local_publication() as calls, \
             patch.object(ASSEMBLER, "remote_head", side_effect=race_after_absence_check), \
             self.assertRaises(subprocess.CalledProcessError):
            ASSEMBLER.main([])
        self.assertEqual(len(calls), 1)
        self.assertEqual(command(remote, "for-each-ref", "--format=%(refname) %(objectname)"),
                         ref + " " + self.base)

    def test_already_exact_remote_head_is_a_no_op(self):
        remote = self.local_remote()
        with self.local_publication():
            ASSEMBLER.main([])
        with self.local_publication() as calls:
            ASSEMBLER.main([])
        self.assertEqual(calls, [])
        self.assertEqual(command(remote, "rev-parse", "refs/heads/" + ASSEMBLER.DESTINATION_BRANCH), self.final)
        receipt = json.loads((self.root / "build/github-byte-transfer/receipt.json").read_text())
        self.assertTrue(receipt["already_published"])
        self.assertFalse(receipt["publication_attempted"])


if __name__ == "__main__":
    unittest.main()
