"""Publication transport must preserve original evidence and fail before publish."""
import json
from pathlib import Path
import tempfile
import unittest

from . import large_evidence as parts


class LargeEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.source = self.root / "original.json.gz"
        self.raw = bytes(range(251)) * 13 + b"final independent evidence"
        self.source.write_bytes(self.raw)
        self.manifest = self.root / "parts/manifest.json"
        parts.split_file(self.source, self.manifest, 300)

    def test_lossless_restore_and_idempotent_existing_file(self):
        destination = self.root / "restored.json.gz"
        result = parts.verify_parts(self.manifest, destination)
        self.assertTrue(result["verified"])
        self.assertEqual(destination.read_bytes(), self.raw)
        self.assertEqual(self.source.read_bytes(), self.raw)
        parts.verify_parts(self.manifest, destination)
        self.assertEqual(list(self.root.glob(".keum-evidence-*")), [])

    def test_corrupted_part_never_creates_destination(self):
        manifest = json.loads(self.manifest.read_text())
        target = self.manifest.parent / manifest["parts"][1]["path"]
        target.write_bytes(target.read_bytes()[:-1] + b"x")
        destination = self.root / "must-not-exist.gz"
        with self.assertRaisesRegex(ValueError, "Part hash"):
            parts.verify_parts(self.manifest, destination)
        self.assertFalse(destination.exists())
        self.assertEqual(list(self.root.glob(".keum-evidence-*")), [])

    def test_differing_existing_file_is_preserved(self):
        destination = self.root / "existing.gz"
        destination.write_bytes(b"do not replace")
        with self.assertRaisesRegex(ValueError, "Existing destination differs"):
            parts.verify_parts(self.manifest, destination)
        self.assertEqual(destination.read_bytes(), b"do not replace")

    def test_reordered_or_traversing_part_is_rejected(self):
        original = self.manifest.read_bytes()
        for name in ("../outside", "..\\outside", "/absolute", "C:outside", "original.json.gz.part002"):
            value = json.loads(original)
            value["parts"][0]["path"] = name
            self.manifest.write_text(json.dumps(value))
            with self.assertRaises(ValueError):
                parts.verify_parts(self.manifest)

    def test_symlink_input_or_destination_is_rejected(self):
        destination = self.root / "link.gz"
        destination.symlink_to(self.source)
        with self.assertRaisesRegex(ValueError, "symlink"):
            parts.verify_parts(self.manifest, destination)
        with self.assertRaisesRegex(ValueError, "symlink"):
            parts.split_file(destination, self.root / "unsafe/manifest.json")
        self.assertEqual(self.source.read_bytes(), self.raw)

    def test_duplicate_keys_and_invalid_bound_are_rejected(self):
        self.manifest.write_text('{"schema":"first","schema":"second"}')
        with self.assertRaisesRegex(ValueError, "Duplicate JSON"):
            parts.verify_parts(self.manifest)
        for bound in (True, 0, 8_388_609):
            with self.assertRaises(ValueError):
                parts.split_file(self.source, self.root / "invalid/manifest.json", bound)


if __name__ == "__main__":
    unittest.main()
