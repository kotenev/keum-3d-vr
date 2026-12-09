"""Publication resume must retain frozen task identity and execution settings."""
from copy import deepcopy
import gzip
import json
from pathlib import Path
import unittest

from . import atmosphere_v22_publish as publication


BUNDLE = Path(__file__).resolve().parents[1]/'data/atmosphere_v22_2026-12-09/publication'


class CheckpointTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plan = json.loads((BUNDLE/'plan.json').read_bytes())
        cls.saved = {
            name: (json.loads((BUNDLE/'records'/f'{name}.json').read_bytes()),
                   (BUNDLE/'results'/f'{name}.json.gz').read_bytes())
            for name in ('components', 'refinement-baseline')
        }

    def check(self, name, record, compressed):
        return publication.validate_checkpoint(name, self.plan['tasks'][name], record,
                                               compressed, self.plan)

    def test_real_experiment_and_components_resume_with_exact_registered_tasks(self):
        for name, (record, compressed) in self.saved.items():
            with self.subTest(task=name):
                result = self.check(name, record, compressed)
                self.assertEqual(result, json.loads(gzip.decompress(compressed)))
        self.assertEqual(self.check('components', *self.saved['components'])
                         ['monte_carlo']['summary']['n_packets'], 20000)

    def test_other_task_plan_or_wrong_recorded_byte_count_is_rejected(self):
        name = 'refinement-baseline'
        record, compressed = self.saved[name]
        changes = [('task', 'refinement-time_step_half'), ('plan_sha256', '0'*64),
                   ('result_bytes', record['result_bytes']+1), ('result_bytes', True)]
        for key, value in changes:
            with self.subTest(field=key, value=value):
                forged = {**record, key: value}
                with self.assertRaisesRegex(ValueError, 'Checkpoint .* changed'):
                    self.check(name, forged, compressed)

    def test_both_compressed_and_uncompressed_digest_are_required(self):
        name = 'refinement-baseline'
        record, compressed = self.saved[name]
        with self.assertRaisesRegex(ValueError, 'compressed bytes changed'):
            self.check(name, record, compressed+b'tampered')
        with self.assertRaisesRegex(ValueError, 'result bytes changed'):
            self.check(name, {**record, 'result_sha256': '0'*64}, compressed)

    def test_rehashed_component_with_wrong_packet_count_or_missing_source_status_is_rejected(self):
        record, compressed = self.saved['components']
        original = json.loads(gzip.decompress(compressed))
        for change in ('packet_count', 'source_status'):
            with self.subTest(change=change):
                forged = deepcopy(original)
                if change == 'packet_count':
                    forged['monte_carlo']['summary']['n_packets'] = 2000
                else:
                    forged.pop('source_unchanged_during_run')
                # Both variants are valid legacy components; the frozen new
                # publication task must additionally bind these run settings.
                publication.artifacts.validate_components(forged,
                    expected_binding=self.plan['source_binding'])
                raw = publication.encoded(forged)
                payload = gzip.compress(raw, mtime=0)
                receipt = {**record, 'result_bytes': len(raw),
                           'result_sha256': publication.digest(raw),
                           'compressed_sha256': publication.digest(payload)}
                with self.assertRaisesRegex(ValueError, 'frozen packet count/source status'):
                    self.check('components', receipt, payload)


if __name__ == '__main__':
    unittest.main()
