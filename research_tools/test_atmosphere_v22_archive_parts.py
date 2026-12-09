"""Integrity boundaries for repository transport of unchanged evidence bytes."""
import json
from pathlib import Path
import tempfile
import unittest

from research_tools.atmosphere_v22_archive_parts import split_archive, verify_parts


class ArchivePartsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.source = self.root / 'original.zip'
        self.raw = bytes(range(251)) * 13 + b'final-byte-sequence'
        self.source.write_bytes(self.raw)
        self.manifest = self.root / 'parts' / 'manifest.json'
        split_archive(self.source, self.manifest, 300)

    def test_exact_reconstruction_and_identical_existing_output(self):
        target = self.root / 'reconstructed.zip'
        result = verify_parts(self.manifest, target)
        self.assertTrue(result['verified'])
        self.assertEqual(target.read_bytes(), self.raw)
        verify_parts(self.manifest, target)

    def test_corrupt_part_rejected_before_destination_is_created(self):
        meta = json.loads(self.manifest.read_text())
        part = self.manifest.parent / meta['parts'][2]['path']
        part.write_bytes(part.read_bytes()[:-1] + b'x')
        target = self.root / 'reconstructed.zip'
        with self.assertRaisesRegex(ValueError, 'part hash or size mismatch'):
            verify_parts(self.manifest, target)
        self.assertFalse(target.exists())

    def test_reordered_parts_rejected_by_whole_archive_hash(self):
        meta = json.loads(self.manifest.read_text())
        meta['parts'][0], meta['parts'][1] = meta['parts'][1], meta['parts'][0]
        self.manifest.write_text(json.dumps(meta))
        with self.assertRaisesRegex(ValueError, 'Reconstructed archive hash'):
            verify_parts(self.manifest)

    def test_refuses_to_replace_different_existing_evidence(self):
        target = self.root / 'reconstructed.zip'
        target.write_bytes(b'preserved original evidence')
        with self.assertRaisesRegex(ValueError, 'Existing output differs'):
            verify_parts(self.manifest, target)
        self.assertEqual(target.read_bytes(), b'preserved original evidence')


if __name__ == '__main__':
    unittest.main()
