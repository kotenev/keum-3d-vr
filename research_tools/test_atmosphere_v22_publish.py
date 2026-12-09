"""Publication resume must retain frozen task identity and execution settings."""
from copy import deepcopy
import gzip
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from labs.concave.advanced import components, coupled, viewer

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


class AssemblyRepairTests(unittest.TestCase):
    def test_standalone_uses_the_order_read_back_from_the_serialized_gallery(self):
        # A controlled packet isolates the serialization defect. Use the real
        # renderer/template; physical artifact validation is covered separately.
        packet = {'z-last': {'z': 1, 'a': 2},
                  'results': {'clear': {'source_binding': {'sha256': 'a'*64}}},
                  'a-first': 3}
        with patch.object(viewer, 'validate_gallery', side_effect=lambda value: value):
            old_html, _ = viewer.render_viewer(packet)
            gallery_bytes, corrected, _ = publication.publication_bytes(packet)
            expected, _ = viewer.render_viewer(json.loads(gallery_bytes))
        self.assertNotEqual(old_html, expected, 'Fixture must reproduce the original ordering failure')
        self.assertEqual(corrected, expected)
        self.assertEqual(json.loads(gallery_bytes), packet)

    def _copy_evidence(self, root):
        directory = root/'evidence'
        directory.mkdir()
        for name in ('plan.json', 'summary.json'):
            shutil.copyfile(BUNDLE/name, directory/name)
        for name in ('records', 'results'):
            shutil.copytree(BUNDLE/name, directory/name)
        (root/'demos').mkdir()
        (root/'mkdocs/labs').mkdir(parents=True)
        (root/'demos/atmosphere-gallery.json').write_bytes(b'old generated gallery\n')
        (root/'mkdocs/labs/atmosphere.html').write_bytes(b'old generated standalone\n')
        return directory

    @staticmethod
    def _snapshot(directory):
        return {p.relative_to(directory).as_posix(): publication.digest(p.read_bytes())
                for p in directory.rglob('*') if p.is_file()}

    @staticmethod
    def _fake_renderer(packet):
        return b'HTML:' + json.dumps(packet, ensure_ascii=False, separators=(',', ':')).encode(), {}

    def test_reassembly_reuses_all_checkpoints_and_preserves_original_summary_bytes(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            directory = self._copy_evidence(root)
            plan = json.loads((directory/'plan.json').read_bytes())
            before = self._snapshot(directory)
            report_path = directory/'assembly-repair.json'
            guards = [patch.object(publication, 'worker', side_effect=AssertionError('worker must not run')),
                      patch.object(publication, 'run_experiment', side_effect=AssertionError('publication solver must not run')),
                      patch.object(coupled, 'run_experiment', side_effect=AssertionError('coupled solver must not run')),
                      patch.object(components, 'run_components', side_effect=AssertionError('components must not run')),
                      patch.object(publication, 'ProcessPoolExecutor', side_effect=AssertionError('executor must not be created'))]
            from contextlib import ExitStack
            with ExitStack() as stack:
                calls = [stack.enter_context(guard) for guard in guards]
                stack.enter_context(patch.object(publication, 'ROOT', root))
                stack.enter_context(patch.object(publication, 'source_binding', return_value=plan['source_binding']))
                stack.enter_context(patch.object(publication, 'render_viewer', side_effect=self._fake_renderer))
                report = publication.run(directory, 2, True, assembly_report=report_path)
                for call in calls:
                    call.assert_not_called()
            after = self._snapshot(directory)
            self.assertEqual({name: after[name] for name in before}, before)
            self.assertEqual(set(after)-set(before), {'assembly-repair.json'})
            self.assertEqual(report['numerical_calculations_executed'], 0)
            self.assertEqual(report['completed_tasks'], len(plan['tasks']))
            original = json.loads((directory/'summary.json').read_bytes())
            self.assertEqual(report['original_publication']['summary_sha256'], before['summary.json'])
            self.assertEqual(report['original_publication']['standalone_sha256'], original['standalone_sha256'])
            actual_gallery = (root/'demos/atmosphere-gallery.json').read_bytes()
            expected, _ = self._fake_renderer(json.loads(actual_gallery))
            self.assertEqual((root/'mkdocs/labs/atmosphere.html').read_bytes(), expected)
            self.assertEqual(report['gallery_sha256'], publication.digest(actual_gallery))
            self.assertEqual(json.loads(report_path.read_bytes()), report)

    def test_missing_checkpoint_cannot_trigger_a_solve_in_assembly_only_mode(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            directory = self._copy_evidence(root)
            plan = json.loads((directory/'plan.json').read_bytes())
            name = next(iter(plan['tasks']))
            (directory/'records'/f'{name}.json').unlink()
            (directory/'results'/f'{name}.json.gz').unlink()
            before = self._snapshot(directory)
            with patch.object(publication, 'source_binding', return_value=plan['source_binding']), \
                 patch.object(publication, 'ProcessPoolExecutor', side_effect=AssertionError('executor must not be created')) as executor:
                with self.assertRaisesRegex(ValueError, 'Assembly-only repair cannot calculate missing tasks'):
                    publication.run(directory, 2, True, assembly_report=directory/'repair.json')
                executor.assert_not_called()
            self.assertEqual(self._snapshot(directory), before)

    def test_alternate_report_must_not_overwrite_the_historical_summary(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            summary = directory/'summary.json'
            summary.write_bytes(b'unchanged historical bytes')
            with self.assertRaisesRegex(ValueError, 'must not replace'):
                publication.run(directory, 2, True, assembly_report=summary)
            self.assertEqual(summary.read_bytes(), b'unchanged historical bytes')


if __name__ == '__main__':
    unittest.main()
