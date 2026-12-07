"""First-run evidence guards; synthetic fixtures contain no held-out questions."""
import copy
import json
from pathlib import Path
import shutil
import stat
import subprocess
import tempfile
import unittest
from unittest import mock
import warnings
import zipfile

from validation import frozen_rag_archive as evidence


def encoded(value):
    return (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode()


class StructuredEvidenceTests(unittest.TestCase):
    def test_duplicate_and_nonfinite_structured_numbers_are_rejected(self):
        for text in ('{"a":1,"a":2}', '{"x":NaN}', '{"x":Infinity}', '{"x":-Infinity}',
                     '{"x":[{"nested":1e9999}]}'):
            with self.subTest(text=text), self.assertRaises(ValueError):
                evidence.strict_json(text)
        self.assertEqual(evidence.strict_json('{"text":"NaN is raw quoted text","value":0.25}')['value'], 0.25)

    def test_safe_paths_reject_absolute_parent_and_noncanonical_names(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for name in ('../escape', '/absolute', 'folder/../file', 'folder/./file', 'folder\\file'):
                with self.subTest(name=name), self.assertRaises(ValueError):
                    evidence.canonical_path(root, name)

    def test_archive_rejects_duplicate_unsafe_and_nonfinite_members(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'fixture.zip'
            for kind in ('duplicate', 'symlink', 'traversal', 'noncanonical', 'nonfinite', 'too_many'):
                with self.subTest(kind=kind):
                    with warnings.catch_warnings(), zipfile.ZipFile(path, 'w') as archive:
                        warnings.simplefilter('ignore', UserWarning)
                        name = '../escape' if kind == 'traversal' else 'folder/./item' if kind == 'noncanonical' else 'item.json'
                        item = zipfile.ZipInfo(name)
                        if kind == 'symlink':
                            item.create_system = 3
                            item.external_attr = (stat.S_IFLNK | 0o777) << 16
                        archive.writestr(item, '{"x":1e9999}' if kind == 'nonfinite' else '{}')
                        if kind == 'duplicate':
                            archive.writestr(name, '{}')
                        if kind == 'too_many':
                            for index in range(100):
                                archive.writestr(str(index) + '.txt', '')
                    with self.assertRaises(ValueError):
                        evidence.bounded_archive(path)


class ProvenanceTests(unittest.TestCase):
    def setUp(self):
        self.anchor = {'id': 42, 'size_bytes': 123, 'sha256': 'a' * 64,
                       'workflow_conclusion': 'failure', 'job_conclusion': 'failure'}
        self.patch = mock.patch.object(evidence, 'ARTIFACT_ANCHOR', self.anchor)
        self.patch.start()
        self.addCleanup(self.patch.stop)
        self.run = {'id': evidence.FIRST_RUN_ID, 'head_sha': evidence.SUITE_COMMIT,
                    'path': evidence.WORKFLOW, 'run_attempt': 1, 'run_number': 1, 'event': 'pull_request',
                    'repository': {'full_name': 'kotenev/keum-3d-vr'}, 'status': 'completed', 'conclusion': 'failure'}
        self.artifact = {'id': 42, 'size_in_bytes': 123, 'digest': 'sha256:' + 'a' * 64,
                         'name': 'new-isolated-author-rag-evaluation',
                         'workflow_run': {'id': evidence.FIRST_RUN_ID, 'head_sha': evidence.SUITE_COMMIT}}
        self.jobs = [{'run_id': evidence.FIRST_RUN_ID, 'name': 'frozen-evaluation',
                      'status': 'completed', 'conclusion': 'failure'}]

    def test_first_failure_is_valid_provenance(self):
        result = evidence.source_provenance(self.run, self.artifact, self.jobs)
        self.assertEqual(result['workflow_conclusion'], 'failure')

    def test_later_attempt_or_different_commit_cannot_replace_first_run(self):
        for key, value in (('run_attempt', 2), ('run_number', 2), ('head_sha', 'b' * 40),
                           ('id', evidence.FIRST_RUN_ID + 1), ('status', 'in_progress')):
            with self.subTest(key=key):
                changed = dict(self.run, **{key: value})
                with self.assertRaises(ValueError):
                    evidence.source_provenance(changed, self.artifact, self.jobs)

    def test_artifact_digest_and_workflow_identity_are_pinned(self):
        changed = copy.deepcopy(self.artifact)
        changed['digest'] = 'sha256:' + 'b' * 64
        with self.assertRaisesRegex(ValueError, 'artifact identity'):
            evidence.source_provenance(self.run, changed, self.jobs)
        changed = copy.deepcopy(self.artifact)
        changed['workflow_run']['id'] += 1
        with self.assertRaisesRegex(ValueError, 'another run'):
            evidence.source_provenance(self.run, changed, self.jobs)

    def test_successful_workflow_cannot_contain_failed_sole_job(self):
        self.run['conclusion'] = 'success'
        with self.assertRaisesRegex(ValueError, 'contradicts its sole job'):
            evidence.source_provenance(self.run, self.artifact, self.jobs)

    def test_observed_failure_cannot_be_relabelled_as_cancelled(self):
        self.run['conclusion'] = self.jobs[0]['conclusion'] = 'cancelled'
        with self.assertRaisesRegex(ValueError, 'conclusion changed'):
            evidence.source_provenance(self.run, self.artifact, self.jobs)


class FirstOutcomeTests(unittest.TestCase):
    def failed_case(self):
        return ({'report': {'gates_passed': False, 'case_count': 60, 'gate_failures': ['quality below threshold']},
                 'summary': {'status': 'failed', 'exit_code': 1}},
                {'recorded_response_replay': {'gates_passed': False, 'raw_exact_count': 40}},
                {'workflow_conclusion': 'failure'})

    def test_verified_failure_remains_explicit_failure(self):
        inspected, replay, provenance = self.failed_case()
        result = evidence.original_outcome(inspected, replay, provenance)
        self.assertEqual(result['original_gate_status'], 'failed')
        self.assertEqual(result['original_workflow_conclusion'], 'failure')
        self.assertFalse(result['later_exposed_reruns_replace_first_result'])
        self.assertFalse(result['independent_human_validation'])

    def test_failed_or_absent_report_cannot_support_successful_workflow(self):
        inspected, replay, provenance = self.failed_case()
        provenance['workflow_conclusion'] = 'success'
        with self.assertRaisesRegex(ValueError, 'Successful workflow'):
            evidence.original_outcome(inspected, replay, provenance)
        inspected.update(report=None, summary=None)
        replay['recorded_response_replay'] = None
        with self.assertRaisesRegex(ValueError, 'Successful workflow'):
            evidence.original_outcome(inspected, replay, provenance)

    def test_infrastructure_failure_does_not_invent_quality_evaluation(self):
        result = evidence.original_outcome({'report': None, 'summary': None},
                                          {'recorded_response_replay': None}, {'workflow_conclusion': 'timed_out'})
        self.assertEqual(result['original_gate_status'], 'not_evaluated')
        self.assertIsNone(result['original_case_count'])

    def test_replay_disagreement_blocks_integrity_success(self):
        inspected, replay, provenance = self.failed_case()
        replay['recorded_response_replay']['gates_passed'] = True
        with self.assertRaisesRegex(ValueError, 'differs from exact baseline replay'):
            evidence.original_outcome(inspected, replay, provenance)


class BindingTests(unittest.TestCase):
    def suite_without_actual_questions(self):
        # A synthetic byte-binding fixture only; not a valid evaluation dataset.
        files = {name: encoded({'fixture': name}) for name in evidence.SUITE_FILES}
        protocol = {'schema': 'keum.frozen-rag-protocol.v1', 'baseline_commit': evidence.BASELINE_COMMIT,
                    'case_count': 60, 'independent_human_validation': False, 'harness_sha256': 'a' * 64,
                    'author_packet_sha256': evidence.sha(files['author-catalog.json'])}
        files['protocol.json'] = encoded(protocol)
        seal = {'schema': 'keum.frozen-rag-seal.v1', 'evaluation_started': False,
                'implementer_had_seen_cases_at_seal': False, 'independent_human_validation': False,
                'files_sha256': {name: evidence.sha(data) for name, data in files.items() if name != 'seal.json'},
                'harness_sha256': 'a' * 64}
        files['seal.json'] = encoded(seal)
        return {evidence.SUITE + '/' + name: data for name, data in files.items()}

    def test_sealed_input_byte_change_is_rejected(self):
        files = self.suite_without_actual_questions()
        self.assertIsNone(evidence.inspect_files(files)['report'])
        files[evidence.SUITE + '/benchmark.json'] += b' '
        with self.assertRaisesRegex(ValueError, 'sealed suite bytes changed'):
            evidence.inspect_files(files)

    def test_snapshot_hash_failure_prevents_baseline_execution(self):
        with tempfile.TemporaryDirectory() as temporary:
            package = Path(temporary)
            (package/'source.json').write_bytes(b'changed')
            manifest = {'schema': 'keum.frozen-rag-first-run-archive.v1',
                        'baseline_commit': evidence.BASELINE_COMMIT, 'suite_publication_commit': evidence.SUITE_COMMIT,
                        'files_sha256': {'source.json': evidence.sha(b'original')}}
            (package/'manifest.json').write_bytes(encoded(manifest))
            with mock.patch.object(evidence, 'audit_contents') as audit, self.assertRaisesRegex(ValueError, 'snapshot file changed'):
                evidence.verify(package, package/'baseline')
            audit.assert_not_called()

    def test_wrong_baseline_commit_stops_before_execution(self):
        with mock.patch.object(evidence.subprocess, 'check_output', return_value='b'*40), \
             mock.patch.object(evidence.subprocess, 'run') as execute, \
             self.assertRaisesRegex(ValueError, 'immutable checkout'):
            evidence.replay_baseline(Path.cwd(), {}, {})
        execute.assert_not_called()

    def test_fresh_git_snapshot_excludes_root_and_ignored_import_shadows(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source, snapshot = root/'source', root/'snapshot'
            source.mkdir()
            subprocess.run(['git', 'init', '-q', str(source)], check=True)
            (source/'committed.py').write_text('VALUE = 1\n', encoding='utf-8')
            (source/'.gitignore').write_text('ignored.py\n', encoding='utf-8')
            subprocess.run(['git', 'add', '.'], cwd=source, check=True)
            subprocess.run(['git', '-c', 'user.name=Evidence fixture', '-c', 'user.email=fixture@example.invalid',
                            '-c', 'core.hooksPath=/dev/null', 'commit', '-qm', 'Synthetic source fixture'], cwd=source, check=True)
            commit = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=source, text=True).strip()
            (source/'statistics.py').write_text('raise RuntimeError("untracked import shadow")\n', encoding='utf-8')
            (source/'ignored.py').write_text('raise RuntimeError("ignored import shadow")\n', encoding='utf-8')
            with mock.patch.object(evidence, 'BASELINE_COMMIT', commit):
                evidence.snapshot_baseline(source, snapshot)
            self.assertEqual((snapshot/'committed.py').read_text(encoding='utf-8'), 'VALUE = 1\n')
            self.assertFalse((snapshot/'statistics.py').exists())
            self.assertFalse((snapshot/'ignored.py').exists())
            self.assertTrue((source/'statistics.py').exists())


class CompletedFirstArtifactTests(unittest.TestCase):
    def test_exact_completed_first_artifact_preserves_quality_failure(self):
        package = evidence.DEFAULT_PACKAGE
        archive = package/'artifact.zip'
        self.assertEqual(evidence.sha(archive.read_bytes()), evidence.ARTIFACT_ANCHOR['sha256'])
        inspected = evidence.inspect_files(evidence.bounded_archive(archive))
        self.assertEqual(inspected['summary']['status'], 'failed')
        self.assertFalse(inspected['report']['gates_passed'])
        self.assertEqual(inspected['report']['case_count'], 60)
        self.assertEqual(len(inspected['report']['gate_failures']), 2)

    def test_modified_readable_report_is_rejected_before_baseline_execution(self):
        with tempfile.TemporaryDirectory() as temporary:
            package = Path(temporary)/'snapshot'
            shutil.copytree(evidence.DEFAULT_PACKAGE, package)
            report = evidence.read(package/'summary.json')
            report['status'] = 'passed'
            (package/'summary.json').write_bytes(encoded(report))
            with mock.patch.object(evidence, 'replay_baseline') as replay, \
                 self.assertRaisesRegex(ValueError, 'Retained inference report differs'):
                evidence.audit_contents(package, Path(temporary)/'baseline')
            replay.assert_not_called()


if __name__ == '__main__':
    unittest.main()
