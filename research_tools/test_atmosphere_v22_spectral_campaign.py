"""Plan immutability and audit mechanics without invoking a physical solver."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from . import atmosphere_v22_spectral_campaign as campaign


class FrozenCampaignTests(unittest.TestCase):
    def test_plan_is_created_before_any_solver_and_cannot_be_overwritten(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            with patch.object(campaign.coupled, 'run_experiment', side_effect=AssertionError('Plan must not solve')):
                plan = campaign.create_plan(folder)
                self.assertEqual(len(plan['tasks']), 9)
                self.assertEqual(plan, campaign.read_plan(folder))
                with self.assertRaises(FileExistsError):
                    campaign.create_plan(folder)
                self.assertFalse((folder/'results').exists())
                self.assertFalse(plan['policy']['observational_validation'])
                self.assertFalse(plan['policy']['asymptotic_convergence_claim_permitted'])

    def test_changed_plan_source_or_runner_prevents_execution(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            plan = campaign.create_plan(folder)
            altered = deepcopy(plan)
            altered['tasks']['legacy_20']['solar_elevation_deg'] = 1
            (folder/'plan.json').write_text(json.dumps(altered))
            with self.assertRaises(ValueError):
                campaign.read_plan(folder)
            (folder/'plan.json').write_text(json.dumps(plan))
            with patch.object(campaign.coupled, 'source_binding', return_value={'sha256': 'changed'}), \
                    patch.object(campaign.coupled, 'run_experiment', side_effect=AssertionError('Must reject before solve')):
                with self.assertRaisesRegex(ValueError, 'frozen source binding'):
                    campaign.run_task(str(folder), 'legacy_20')
            altered = deepcopy(plan)
            altered['runner_sha256'] = '0'*64
            altered['plan_sha256'] = campaign.canonical({k: v for k, v in altered.items() if k != 'plan_sha256'})
            (folder/'plan.json').write_text(json.dumps(altered))
            with self.assertRaisesRegex(ValueError, 'runner changed'):
                campaign.read_plan(folder)

    def test_symmetric_metrics_do_not_infer_order_or_observational_success(self):
        receipts = {'a': {'metrics': {k: 100. for k in campaign.METRICS}},
                    'b': {'metrics': {k: 99. for k in campaign.METRICS}}}
        comparison = campaign.compare_sequence(('a', 'b'), receipts)
        self.assertEqual(comparison[0]['maximum_relative_change'], .01)
        self.assertNotIn('order', comparison[0])
        self.assertNotIn('observational_validation', comparison[0])


if __name__ == '__main__':
    unittest.main()
