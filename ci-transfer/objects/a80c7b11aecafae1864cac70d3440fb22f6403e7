"""Portable parity verification must preserve metadata and provenance boundaries."""
from contextlib import ExitStack
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from . import verify_vertical_legacy_gallery as verification


def encoded(value):
    return (json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n").encode()


def specimen():
    return {"schema": "keum.atmosphere-gallery.v2", "labels": {"clear": "Clear"},
            "results": {"clear": {"runtime": {"python": "3.12", "numpy": "2.3"},
                "source_binding": {"sha256": "a"*64},
                "diagnostics": {"source_unchanged_during_run": True, "elapsed_wall_s": 1.0},
                "field": [1.0, 2.0]}},
            "validation": {"source_unchanged_during_study": True, "wall_seconds": 2.0}}


class ComparisonTests(unittest.TestCase):
    def test_only_declared_exclusions_are_ignored_and_every_path_is_listed(self):
        before = specimen()
        after = deepcopy(before)
        after["results"]["clear"]["source_binding"]["sha256"] = "b"*64
        after["results"]["clear"]["diagnostics"]["elapsed_wall_s"] = 9.0
        after["validation"]["wall_seconds"] = 8.0
        result = verification.compare_galleries(before, after)
        self.assertTrue(result["exact_scalar_values_equal"])
        self.assertEqual(set(result["excluded_paths"]), {
            "/results/clear/source_binding", "/results/clear/diagnostics/elapsed_wall_s",
            "/validation/wall_seconds"})
        changed = next(row for row in result["excluded_values"] if row["field"] == "source_binding")
        self.assertEqual(changed["original_declared_sha256"], "a"*64)
        self.assertEqual(changed["recomputed_declared_sha256"], "b"*64)

    def test_runtime_source_status_and_top_level_metadata_are_compared(self):
        before = specimen()
        mutations = [lambda value: value["results"]["clear"]["runtime"].update(numpy="changed"),
                     lambda value: value["results"]["clear"]["diagnostics"].update(source_unchanged_during_run=False),
                     lambda value: value["validation"].update(source_unchanged_during_study=False),
                     lambda value: value["labels"].update(clear="different")]
        for mutate in mutations:
            with self.subTest(mutation=mutate):
                after = deepcopy(before)
                mutate(after)
                result = verification.compare_galleries(before, after)
                self.assertFalse(result["exact_scalar_values_equal"])
                self.assertEqual(result["counts"]["differences"], 1)

    def test_missing_excluded_field_and_boolean_numeric_replacement_are_not_hidden(self):
        before = specimen()
        for mutation in ("missing_binding", "boolean_numeric"):
            with self.subTest(mutation=mutation):
                after = deepcopy(before)
                if mutation == "missing_binding":
                    del after["results"]["clear"]["source_binding"]
                else:
                    after["validation"]["source_unchanged_during_study"] = 1
                self.assertFalse(verification.compare_galleries(before, after)["exact_scalar_values_equal"])

    def test_duplicate_keys_and_nonfinite_json_are_rejected(self):
        for raw in (b'{"schema":"keum.atmosphere-gallery.v2","x":1,"x":2}',
                    b'{"schema":"keum.atmosphere-gallery.v2","x":NaN}',
                    b'{"schema":"keum.atmosphere-gallery.v2","x":1e999}'):
            with self.subTest(raw=raw), self.assertRaises(verification.VerificationError):
                verification._json(raw, "Test")


class ProvenanceAndFileTests(unittest.TestCase):
    def pin_fixture(self, stack, raw):
        blob = hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()
        stack.enter_context(patch.object(verification, "BASELINE_GALLERY_SHA256", verification.sha256(raw)))
        stack.enter_context(patch.object(verification, "BASELINE_GALLERY_BLOB", blob))

    def test_saved_baseline_is_checked_without_git_and_paths_are_independent_of_cwd(self):
        with tempfile.TemporaryDirectory() as temporary, tempfile.TemporaryDirectory() as elsewhere, ExitStack() as stack:
            root = Path(temporary)
            raw = encoded(specimen())
            (root/"baseline.json").write_bytes(raw)
            (root/"current.json").write_bytes(raw)
            stack.enter_context(patch.object(verification, "ROOT", root))
            self.pin_fixture(stack, raw)
            git = stack.enter_context(patch.object(verification, "_git", side_effect=AssertionError("No Git calls for a supplied file")))
            cwd = Path.cwd()
            try:
                os.chdir(elsewhere)
                result = verification.verify(baseline_gallery="baseline.json", gallery="current.json", output="report.json")
            finally:
                os.chdir(cwd)
            git.assert_not_called()
            self.assertTrue((root/"report.json").exists())
            self.assertEqual(result["status"], "verified")
            self.assertFalse(result["baseline_source"]["commit_object_checked"])
            self.assertTrue(result["baseline_source"]["matches_pinned_public_baseline"])

    def test_changed_saved_baseline_cannot_pass_by_claiming_the_public_ref(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary)/"baseline.json"
            path.write_bytes(encoded(specimen()))
            with self.assertRaisesRegex(verification.VerificationError, "SHA-256 does not match"):
                verification.read_baseline(baseline_gallery=path)

    def test_report_creation_is_exclusive_before_any_baseline_access(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary)/"existing.json"
            path.write_bytes(b"retained evidence")
            with patch.object(verification, "read_baseline", side_effect=AssertionError("Must fail before reading")) as baseline:
                with self.assertRaises(FileExistsError):
                    verification.verify(output=path)
                baseline.assert_not_called()
            self.assertEqual(path.read_bytes(), b"retained evidence")

    def test_missing_shallow_ref_has_explicit_offline_error_and_no_shell_or_fetch(self):
        failed = subprocess.CompletedProcess(args=[], returncode=128, stdout=b"", stderr=b"missing")
        with patch.object(subprocess, "run", return_value=failed) as command:
            with self.assertRaisesRegex(verification.VerificationError, "shallow or partial clone"):
                verification.read_baseline(baseline_ref="--untrusted-ref")
        command.assert_called_once()
        args, keywords = command.call_args
        self.assertIn("--end-of-options", args[0])
        self.assertEqual(args[0][-1], "--untrusted-ref^{commit}")
        self.assertNotIn("fetch", args[0])
        self.assertFalse(keywords.get("shell", False))
        self.assertEqual(keywords["env"]["GIT_NO_LAZY_FETCH"], "1")


if __name__ == "__main__":
    unittest.main()
