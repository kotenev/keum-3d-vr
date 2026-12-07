"""Adversarial calibration/review tests; all reviews are temporary fixtures."""
import copy
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

try:
    from .alignment import fit_alignment, replay_alignment, transform_point
    from .validate_reviews import verify, CHECKS
except ImportError:
    from alignment import fit_alignment, replay_alignment, transform_point
    from validate_reviews import verify, CHECKS


class AlignmentTests(unittest.TestCase):
    MODEL = [[0, 0], [20, 0], [0, 20], [20, 20]]

    def test_known_similarity_and_affine_are_recovered(self):
        for kind, matrix in (
            ('similarity', [[0, -2, 60], [2, 0, 5], [0, 0, 1]]),
            ('affine', [[1.5, 0.2, 10], [-0.1, 0.8, 5], [0, 0, 1]]),
        ):
            with self.subTest(kind=kind):
                reference = [transform_point(matrix, point) for point in self.MODEL]
                fitted = fit_alignment(kind, reference, self.MODEL)
                for actual, expected in zip(sum(fitted['matrix'], []), sum(matrix, [])):
                    self.assertAlmostEqual(actual, expected, places=10)
                holdout = {'model': [[5, 5], [15, 5], [5, 15]]}
                holdout['reference'] = [transform_point(matrix, point) for point in holdout['model']]
                replayed = replay_alignment(fitted, holdout, image_size=[100, 100])
                self.assertLess(replayed['validation_residuals']['rmse_px'], 1e-10)
                self.assertFalse(replayed['fit_uses_validation_points'])
                self.assertFalse(replayed['independent_expert_review_established'])

    def test_degenerate_fit_and_malformed_matrices_fail_closed(self):
        for kind, reference, model in (
            ('affine', [[1, 1], [2, 2], [3, 3]], [[0, 0], [1, 1], [2, 2]]),
            ('affine', [[1, 1], [2, 2], [3, 3]], [[0, 0], [1, 0], [0, 1]]),
            ('affine', [[0, 0], [1, 0], [2, 1e-8]], [[0, 0], [1, 0], [2, 1e-8]]),
            ('similarity', [[1, 1], [1, 1]], [[0, 0], [1, 1]]),
            ('similarity', [[0, 0], [1, 1]], [[0, 0], [1e-9, 1e-9]]),
        ):
            with self.subTest(kind=kind, model=model), self.assertRaises(ValueError):
                fit_alignment(kind, reference, model)
        good = fit_alignment('similarity', self.MODEL, self.MODEL)
        for mutate in (
            lambda record: record['matrix'][0].__setitem__(2, 8),
            lambda record: record['matrix'][2].__setitem__(0, 0.1),
            lambda record: record['matrix'][0].__setitem__(0, True),
            lambda record: record['diagnostics'].update(calibration_rmse_px=99),
            lambda record: record.update(scientific_claim_verified=True),
            lambda record: record.update(direction='source_to_model'),
        ):
            altered = copy.deepcopy(good)
            mutate(altered)
            with self.assertRaises(ValueError):
                replay_alignment(altered, {'reference': [], 'model': []})

    def test_heldout_overlap_and_independent_outlier_are_detected(self):
        fitted = fit_alignment('similarity', self.MODEL, self.MODEL)
        original = copy.deepcopy(fitted)
        for duplicate in ([0, 0], [0.0000001, 0]):
            with self.assertRaisesRegex(ValueError, 'overlap'):
                replay_alignment(fitted, {'reference': [duplicate], 'model': [[5, 5]]})
        validation = {'reference': [[6, 5], [15, 5], [5, 15]], 'model': [[5, 5], [15, 5], [5, 15]]}
        report = replay_alignment(fitted, validation)
        self.assertEqual(fitted, original)
        self.assertEqual(report['validation_residuals']['max_error_px'], 1)
        self.assertEqual(report['calibration_residuals']['max_error_px'], 0)
        self.assertEqual(report['matrix'], fitted['matrix'])

    @unittest.skipUnless(shutil.which('node'), 'Node is required for cross-language calibration parity')
    def test_browser_math_replays_against_python_with_no_runtime_dependencies(self):
        module = Path(__file__).with_name('alignment.js')
        script = "const fs=require('fs');const a=require(process.argv[1]);const d=JSON.parse(fs.readFileSync(0,'utf8'));process.stdout.write(JSON.stringify(a.fit(d.kind,d.reference,d.model)));"
        for kind, matrix in (
            ('similarity', [[0.8, -0.3, 17], [0.3, 0.8, 9], [0, 0, 1]]),
            ('affine', [[1.5, 0.23, 3.2], [-0.12, 0.89, 11], [0, 0, 1]]),
        ):
            data = {'kind': kind, 'model': [[1.1, 2.2], [27.3, 2.5], [4.1, 31.7], [28.2, 32.6]]}
            data['reference'] = [transform_point(matrix, point) for point in data['model']]
            raw = subprocess.run(['node', '-e', script, str(module)], input=json.dumps(data).encode(), capture_output=True, check=True).stdout
            javascript_record = json.loads(raw)
            result = replay_alignment(javascript_record, {'reference': [], 'model': []})
            self.assertTrue(result['matrix_replayed'])


class AlignedReviewTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        source = b'synthetic temporary source; not a reviewed publication'
        model = b'<svg xmlns="http://www.w3.org/2000/svg"><line x1="0" y1="0" x2="20" y2="20"/></svg>'
        (self.root / 'source.bin').write_bytes(source)
        (self.root / 'model.svg').write_bytes(model)
        source_sha, model_sha = hashlib.sha256(source).hexdigest(), hashlib.sha256(model).hexdigest()
        self.manifest = {'records': [{'image_id': 1, 'original_size': [100, 80], 'sha256': source_sha}]}
        self.links = {'records': [{'concept_id': 1, 'link_status': 'unresolved'}]}
        self.record = {
            'schema': 'keum.manual-review.v2', 'image_id': 1, 'concept_id': 1,
            'image_size': [100, 80], 'coordinate_system': 'source-image-pixels',
            'status': 'verified', 'reviewer': 'synthetic regression fixture',
            'reviewed_at': '2026-12-04T10:00:00Z', 'notes': 'Temporary test only.',
            'source': {'path': 'source.bin', 'sha256': source_sha},
            'model': {'path': 'model.svg', 'sha256': model_sha, 'kind': 'svg'},
            'scope': {'kind': 'region', 'bounds': [10, 5, 50, 40]},
            'point_usage': 'validation_only', 'alignment_method': 'Translation from separate temporary calibration points.',
            'checks': {key: {'status': 'passed', 'notes': 'Synthetic regression decision.'} for key in CHECKS},
            'acceptance': {'rmse_px': 0.01, 'max_error_px': 0.01, 'basis': 'Fixed synthetic thresholds.'},
            'points': {'reference': [[15, 10], [30, 15], [20, 25]], 'model': [[5, 5], [20, 10], [10, 20]]},
            'alignment': fit_alignment('similarity', [[10, 5], [30, 5], [10, 25]], [[0, 0], [20, 0], [0, 20]])}

    def check(self):
        return verify(self.record, self.manifest, self.links, source_root=self.root, model_root=self.root,
                      now=datetime(2026, 12, 4, 12, tzinfo=timezone.utc))

    def test_backend_uses_transformed_validation_not_fit_error_or_raw_points(self):
        report = self.check()
        self.assertTrue(report['alignment_replay']['matrix_replayed'])
        self.assertTrue(report['manual_declaration_accepted'])
        self.assertAlmostEqual(report['rmse_px'], 0)
        self.assertFalse(report['scientific_claim_verified'])
        self.assertFalse(report['independent_expert_review_established'])
        self.record['points']['reference'][0][0] += 1
        with self.assertRaisesRegex(ValueError, 'exceeds declared acceptance'):
            self.check()

    def test_transform_cannot_bypass_scope_files_or_review_declarations(self):
        good = copy.deepcopy(self.record)
        for mutate, message in (
            (lambda r: r['points']['reference'].__setitem__(0, [10, 5]), 'overlap'),
            (lambda r: r['points']['model'].__setitem__(0, [80, 60]), 'transformed validation point outside'),
            (lambda r: r['checks']['topology'].update(status='pending'), 'review check topology'),
            (lambda r: r.update(point_usage='alignment_fitting'), 'held-out validation'),
            (lambda r: r['source'].update(sha256='0' * 64), 'source binding disagrees'),
            (lambda r: r.pop('alignment'), 'outside declared review scope'),
        ):
            self.record = copy.deepcopy(good)
            mutate(self.record)
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                self.check()

    def test_incomplete_calibration_is_saved_only_as_a_draft(self):
        self.record.pop('alignment')
        self.record.update(status='draft', scope={'kind': 'full_image'})
        self.record['alignment_draft'] = {'schema': 'keum.geometry-alignment-draft.v1',
                                          'kind': 'affine', 'coordinate_system': 'source-image-pixels',
                                          'calibration': {'reference': [[10, 5]], 'model': []}}
        result = self.check()
        self.assertTrue(result['calibration_draft_present'])
        self.assertIsNone(result['alignment_replay'])
        self.assertFalse(result['manual_declaration_accepted'])
        for status in ('reviewed', 'verified'):
            self.record['status'] = status
            with self.assertRaisesRegex(ValueError, 'unfinished calibration'):
                self.check()


if __name__ == '__main__':
    unittest.main()
