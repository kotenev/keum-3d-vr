"""Read-only full-field evidence replay, including forged rehashed summaries."""
from copy import deepcopy
from pathlib import Path
import unittest
from unittest.mock import patch

from . import atmosphere_v22_observations as pilot
from . import verify_atmosphere_v22_observations as audit

BUNDLE = Path(__file__).resolve().parents[1]/'data/atmosphere_v22_2026-12-09/observations'


class SavedEvidenceTests(unittest.TestCase):
    def test_saved_twenty_fields_reproduce_without_solver_network_or_metadata_writes(self):
        def identical_only(path, value):
            raw = value if isinstance(value, bytes) else pilot._encoded(value)
            self.assertEqual(Path(path).read_bytes(), raw)
            return {'bytes': len(raw), 'sha256': pilot._sha(raw)}
        with patch.object(pilot, '_write', side_effect=identical_only), \
             patch.object(pilot, 'urlopen', side_effect=AssertionError('no network')), \
             patch('labs.concave.advanced.coupled.run_experiment', side_effect=AssertionError('no solver')):
            report = audit.verify(BUNDLE)
        self.assertEqual(report['verified_midpoint_results'], 4)
        self.assertEqual(report['verified_additional_time_node_results'], 16)
        self.assertEqual(report['verified_time_averages'], 4)
        self.assertEqual(report['new_model_solves'], 0)
        self.assertEqual(report['network_requests'], 0)
        self.assertTrue(report['physical_fields_and_statistics_recomputed'])
        self.assertFalse(report['observational_validation'])

    def test_rehashed_forged_average_is_not_accepted(self):
        original = pilot.read_json
        def read(path):
            value = original(path)
            if Path(path) == BUNDLE/'time-average/summary.json':
                value = deepcopy(value)
                value['cases'][0]['time_average']['mean'] += 10
                value.pop('summary_sha256')
                pilot._with_hash(value, 'summary_sha256')
            return value
        with patch.object(pilot, 'read_json', side_effect=read):
            with self.assertRaisesRegex(ValueError, 'time averages do not close'):
                audit.verify(BUNDLE)

    def test_incomplete_package_is_not_filled_by_verification(self):
        import tempfile
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            with self.assertRaisesRegex(ValueError, 'complete existing evidence package'):
                audit.verify(folder)
            self.assertEqual(list(folder.iterdir()), [])


if __name__ == '__main__':
    unittest.main()
