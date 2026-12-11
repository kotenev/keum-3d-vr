"""Integrity checks for the sealed experiment, not evidence of LLM quality."""
import copy
import json
from pathlib import Path
import tempfile
import unittest

from scripts import selector_independent_challenge as challenge


class ChallengeIntegrityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.suite, cls.seal = challenge.load_sealed(challenge.DEFAULT_DIR/'challenge-sealed.json', challenge.DEFAULT_DIR/'seal.json')

    def test_exact_case_and_pair_identity_is_retained(self):
        self.assertEqual(len(self.suite['cases']), 64)
        self.assertEqual(len({case['pair_id'] for case in self.suite['cases']}), 32)
        self.assertFalse(self.suite['scope']['new_model_inference'])
        self.assertFalse(self.suite['authorship']['independent_human_validation'])

    def test_labels_and_rationale_never_reach_policy(self):
        context = challenge.case_context(self.suite['cases'][0])
        self.assertEqual(set(context), {'query', 'results'})
        self.assertNotIn('expected_ids', json.dumps(context))
        self.assertNotIn('rationale', json.dumps(context))

    def test_duplicate_case_and_record_ids_are_rejected(self):
        for mutate in ('case', 'record'):
            suite = copy.deepcopy(self.suite)
            if mutate == 'case':
                suite['cases'][1]['id'] = suite['cases'][0]['id']
            else:
                suite['cases'][0]['records'][1]['id'] = suite['cases'][0]['records'][0]['id']
            with self.assertRaises(ValueError):
                challenge.validate_suite(suite)

    def test_incomplete_pairs_and_unknown_raw_ids_are_rejected(self):
        suite = copy.deepcopy(self.suite)
        suite['cases'].pop()
        with self.assertRaises(ValueError):
            challenge.validate_suite(suite)
        suite = copy.deepcopy(self.suite)
        suite['cases'][0]['raw_selected_ids'] = ['not:visible']
        with self.assertRaises(ValueError):
            challenge.validate_suite(suite)

    def test_changed_challenge_bytes_are_not_accepted(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'changed.json'
            path.write_text(json.dumps(self.suite)+' ', encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'digest'):
                challenge.load_sealed(path, challenge.DEFAULT_DIR/'seal.json')

    def test_retained_results_cannot_be_overwritten(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'report.json'
            challenge.save_new(path, {'original_failure': True})
            with self.assertRaises(FileExistsError):
                challenge.save_new(path, {'original_failure': False})
            self.assertTrue(challenge.read(path)['original_failure'])

    def test_initial_failures_remain_negative(self):
        baseline = challenge.read(challenge.DEFAULT_DIR/'baseline-evaluation.json')
        self.assertEqual(baseline['summary']['candidate_exact'], 51)
        self.assertFalse(baseline['summary']['contract_acceptance'])
        self.assertEqual(len(baseline['summary']['failed_cases']), 13)
        self.assertFalse(baseline['scope']['independent_unseen_llm_holdout_completed'])

    def test_failed_first_development_attempt_is_retained(self):
        result = challenge.read(challenge.DEFAULT_DIR/'development-retest-attempt-1.json')
        self.assertEqual(result['summary']['candidate_exact'], 63)
        self.assertFalse(result['summary']['contract_acceptance'])
        path = challenge.DEFAULT_DIR/'development-attempt-1/selector_literal_fields.py'
        self.assertEqual(challenge.sha256(path), result['implementation']['research_tools/selector_literal_fields.py'])


if __name__ == '__main__':
    unittest.main()
