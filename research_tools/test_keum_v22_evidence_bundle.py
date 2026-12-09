"""Exact-byte archive transport must preserve both part and original hashes."""
import copy
import hashlib
import io
from pathlib import Path
import tempfile
import unittest
import zipfile

from research_tools.keum_v22_evidence_bundle import checked_member, load_archive


def binding(filename, payload):
    return {"file": filename, "byte_length": len(payload), "sha256": hashlib.sha256(payload).hexdigest()}


class ArchiveStorageTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)
        self.member = b'{"unchanged": true}\n'
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("report.json", self.member)
        self.original = buffer.getvalue()
        self.artifact = binding("source.zip", self.original)
        split = len(self.original) // 2
        payloads = [self.original[:split], self.original[split:]]
        self.artifact["parts"] = [binding("source.zip.part-" + str(i), payload)
                                  for i, payload in enumerate(payloads, 1)]
        for part, payload in zip(self.artifact["parts"], payloads):
            (self.directory / part["file"]).write_bytes(payload)

    def test_exact_reassembly_and_member_validation(self):
        actual = load_archive(self.directory, self.artifact)
        self.assertEqual(actual, self.original)
        self.assertFalse((self.directory / "source.zip").exists())
        self.assertEqual(checked_member(actual, "report.json", hashlib.sha256(self.member).hexdigest()),
                         {"unchanged": True})

    def test_part_tamper_is_rejected_before_zip_read(self):
        path = self.directory / self.artifact["parts"][0]["file"]
        raw = path.read_bytes()
        path.write_bytes(bytes([raw[0] ^ 1]) + raw[1:])
        with self.assertRaisesRegex(ValueError, "archive part hash/size mismatch"):
            load_archive(self.directory, self.artifact)
        changed = copy.deepcopy(self.artifact)
        changed["parts"][0]["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
        with self.assertRaisesRegex(ValueError, "source archive hash/size mismatch"):
            load_archive(self.directory, changed)

    def test_reordered_parts_cannot_pass_original_archive_hash(self):
        changed = copy.deepcopy(self.artifact)
        changed["parts"].reverse()
        with self.assertRaisesRegex(ValueError, "source archive hash/size mismatch"):
            load_archive(self.directory, changed)

    def test_duplicate_traversal_and_missing_parts_are_rejected(self):
        changed = copy.deepcopy(self.artifact)
        changed["parts"][1] = changed["parts"][0]
        with self.assertRaisesRegex(ValueError, "invalid/duplicate"):
            load_archive(self.directory, changed)
        changed = copy.deepcopy(self.artifact)
        changed["parts"][0]["file"] = "../outside.part"
        with self.assertRaisesRegex(ValueError, "invalid/duplicate"):
            load_archive(self.directory, changed)
        (self.directory / self.artifact["parts"][0]["file"]).unlink()
        with self.assertRaises(FileNotFoundError):
            load_archive(self.directory, self.artifact)

    def test_unsplit_archives_keep_the_original_storage_contract(self):
        (self.directory / "source.zip").write_bytes(self.original)
        artifact = {k: v for k, v in self.artifact.items() if k != "parts"}
        self.assertEqual(load_archive(self.directory, artifact), self.original)
        artifact["byte_length"] += 1
        with self.assertRaisesRegex(ValueError, "source archive hash/size mismatch"):
            load_archive(self.directory, artifact)


if __name__ == "__main__":
    unittest.main()
