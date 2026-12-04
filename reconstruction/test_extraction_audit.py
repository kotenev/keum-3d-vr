"""Geometry caps and OCR candidates, using only synthetic temporary images."""
import hashlib
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

import cv2
import numpy as np

try:
    from .pipeline import detect, geometry_caps, run
    from .ocr_candidates import extract_ocr, parse_tsv
except ImportError:
    from pipeline import detect, geometry_caps, run
    from ocr_candidates import extract_ocr, parse_tsv


class ExtractionAuditTests(unittest.TestCase):
    def test_exact_cap_counts_keep_existing_order_and_never_approve(self):
        image = np.zeros((300, 300, 3), np.uint8)
        lines = np.array([[[0, 0, 30, 0]], [[0, 0, 20, 0]], [[0, 0, 10, 0]]], dtype=np.int32)
        circles = np.array([[[50, 50, 20], [90, 90, 30], [120, 120, 40]]], dtype=np.float32)
        polygons = [np.array([[[0, 0]], [[side, 0]], [[side, side]], [[0, side]]], dtype=np.int32)
                    for side in (20, 30, 40)]
        audit = {}
        with patch.object(cv2, 'HoughLinesP', return_value=lines), patch.object(cv2, 'HoughCircles', return_value=circles), patch.object(cv2, 'findContours', return_value=(polygons, None)):
            geometry, _ = detect(image, 2, 0, 1, audit=audit)
        self.assertEqual(geometry['lines'][0]['xyxy'], [0, 0, 30, 0])
        self.assertEqual(geometry['polygons'][0]['area_px2'], 1600)
        for key, counts in {'lines': (3, 2, 1), 'circles': (3, 0, 3), 'polygons': (3, 1, 2)}.items():
            self.assertEqual(tuple(audit['primitives'][key][field] for field in ('before', 'emitted', 'dropped')), counts)
            self.assertTrue(audit['primitives'][key]['limit_hit'])
            self.assertTrue(all(row['status'] == 'candidate' for row in geometry[key]))
        with patch.object(cv2, 'HoughLinesP', return_value=lines), patch.object(cv2, 'HoughCircles', return_value=None), patch.object(cv2, 'findContours', return_value=([], None)):
            audit = {}
            detect(image, 3, 50, 60, audit=audit)
        self.assertTrue(audit['primitives']['lines']['cap_reached'])
        self.assertFalse(audit['primitives']['lines']['limit_hit'])
        for bad in (-1, True, 1.5):
            with self.assertRaises(ValueError):
                geometry_caps(bad, 50, 60)

    def test_root_audit_binds_real_outputs_without_changing_default_manifest_contract(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sources = root / 'sources'
            sources.mkdir()
            image = np.zeros((300, 300, 3), np.uint8)
            cv2.line(image, (10, 20), (260, 20), (255, 255, 255), 3)
            cv2.imwrite(str(sources / '1.png'), image)
            output = root / 'output'
            manifest = run(sources, output, max_side=300)
            self.assertEqual(set(manifest), {'schema', 'count', 'verified_count', 'records', 'limitations'})
            self.assertEqual(manifest['verified_count'], 0)
            self.assertIn('no OCR', manifest['limitations'])
            audit = json.loads((output / 'extraction-audit.json').read_text())
            self.assertEqual(audit['configuration']['limits'], {'lines': 140, 'circles': 50, 'polygons': 60})
            self.assertEqual(audit['manifest_sha256'], hashlib.sha256((output / 'manifest.json').read_bytes()).hexdigest())
            image_audit = output / audit['records'][0]['path']
            self.assertEqual(audit['records'][0]['sha256'], hashlib.sha256(image_audit.read_bytes()).hexdigest())
            row = json.loads(image_audit.read_text())
            self.assertEqual(row['ocr']['status'], 'not_requested')
            for name, digest in row['artifacts'].items():
                self.assertEqual(digest, hashlib.sha256((image_audit.parent / name).read_bytes()).hexdigest())
            self.assertEqual(row['detector']['primitives']['lines']['emitted'], manifest['records'][0]['counts']['lines'])
            self.assertEqual(audit['status'], 'completed')
            with self.assertRaisesRegex(ValueError, 'unavailable'):
                run(sources, output, max_side=300, ocr={'executable': 'definitely-not-installed-tesseract'})
            failed = json.loads((output / 'extraction-audit.json').read_text())
            self.assertEqual(failed['status'], 'failed')
            self.assertFalse(failed['current_manifest_created'])
            self.assertEqual(failed['processed_count'], 0)
            self.assertEqual(json.loads(image_audit.read_text())['ocr']['status'], 'failed')


class OcrCandidateTests(unittest.TestCase):
    HEADER = b'level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n'

    def test_tsv_exact_word_boxes_preserve_unscored_words_and_nonapproval(self):
        raw = self.HEADER + b'1\t1\t0\t0\t0\t0\t0\t0\t100\t80\t-1\t\n5\t1\t1\t1\t1\t1\t5\t6\t20\t10\t-1\tTest\n'
        parsed = parse_tsv(raw, [100, 80])
        self.assertEqual(parsed['structural_rows'], 1)
        self.assertEqual(parsed['words'][0]['bbox_xywh'], [5, 6, 20, 10])
        self.assertEqual(parsed['words'][0]['confidence'], -1)
        self.assertFalse(parsed['words'][0]['transcription_verified'])
        self.assertEqual(parsed['words'][0]['tsv_line'], 3)
        word = b'5\t1\t1\t1\t1\t1\t5\t6\t20\t10\t96\tTest\n'
        for bad in (word + word, word.replace(b'\t96\t', b'\tnan\t'),
                    word.replace(b'\t20\t', b'\t200\t'), word.replace(b'\tTest', b'\textra\tTest')):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                parse_tsv(self.HEADER + bad, [100, 80])

    @unittest.skipUnless(shutil.which('tesseract'), 'optional Tesseract executable unavailable')
    def test_actual_tesseract_bytes_replay_remain_candidates(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            image = np.full((150, 500, 3), 255, np.uint8)
            cv2.putText(image, 'KEUM TEST 123', (20, 90), cv2.FONT_HERSHEY_SIMPLEX, 1.8, (0, 0, 0), 3)
            source = root / 'synthetic.png'
            cv2.imwrite(str(source), image)
            expected = hashlib.sha256(source.read_bytes()).hexdigest()
            record = extract_ocr(source, expected_sha256=expected, image_size=[500, 150], output_dir=root / 'ocr', psm=6)
            raw = (root / 'ocr' / 'ocr.tsv').read_bytes()
            self.assertEqual(record['words'], parse_tsv(raw, [500, 150])['words'])
            self.assertGreater(len(record['words']), 0)
            self.assertEqual(record['tsv_sha256'], hashlib.sha256(raw).hexdigest())
            self.assertEqual(record['source_sha256'], expected)
            self.assertTrue(record['engine']['version'].startswith('tesseract '))
            self.assertFalse(record['transcription_verified'])
            self.assertFalse(record['scientific_claim_verified'])
            self.assertFalse(record['manual_review'])
            with self.assertRaisesRegex(ValueError, 'source bytes changed'):
                extract_ocr(source, expected_sha256='0' * 64, image_size=[500, 150], output_dir=root / 'bad')
            for options in ({'language': 'eng; touch unsafe'}, {'psm': 2}, {'timeout': 0}, {'executable': 'definitely-not-installed-tesseract'}):
                with self.subTest(options=options), self.assertRaises(ValueError):
                    extract_ocr(source, expected_sha256=expected, image_size=[500, 150], output_dir=root / 'bad', **options)
            self.assertFalse((root / 'bad').exists())


if __name__ == '__main__':
    unittest.main()
