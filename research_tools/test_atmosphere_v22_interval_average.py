from copy import deepcopy
from datetime import datetime, timedelta, timezone
import unittest
from .atmosphere_v22_interval_average import simpson_average, _trajectory
from .atmosphere_v22_observations import default_plan
from .atmosphere_surfrad import parse_surfrad
from .test_atmosphere_v22_observations import synthetic_raw


class TimeAverageTests(unittest.TestCase):
    @staticmethod
    def times():
        start = datetime(2020, 6, 23, 12, 0, tzinfo=timezone.utc)
        return [(start+timedelta(seconds=s)).isoformat() for s in (0, 15, 30, 45, 60)]

    def test_constant_linear_and_cubic_averages_are_exact(self):
        times = self.times()
        for values, expected in (([5]*5, 5), ([0, .25, .5, .75, 1], .5), ([0, .25**3, .5**3, .75**3, 1], .25)):
            r = simpson_average(times, values, times[0], times[-1])
            self.assertAlmostEqual(r['mean'], expected)
            self.assertAlmostEqual(r['three_node_mean'], expected)
            self.assertTrue(r['conditional_time_quadrature_check_passed'])
            self.assertFalse(r['time_trajectory_accuracy_established'])

    def test_fourth_degree_detects_time_quadrature_sensitivity(self):
        times = self.times()
        r = simpson_average(times, [x**4 for x in (0, .25, .5, .75, 1)], times[0], times[-1])
        self.assertAlmostEqual(r['mean'], .20052083333333334)
        self.assertAlmostEqual(r['three_node_mean'], .20833333333333334)
        self.assertFalse(r['conditional_time_quadrature_check_passed'])

    def test_snapshot_incomplete_nonuniform_and_nonfinite_nodes_rejected(self):
        times = self.times()
        for mutated in (times[1:], [times[0]]*5, times[::-1], [times[0], times[1], times[3], times[3], times[4]]):
            with self.assertRaises(ValueError):
                simpson_average(mutated, [1]*5, times[0], times[-1])
        for value in (True, float('nan'), float('inf'), -1, '1'):
            with self.assertRaises(ValueError):
                simpson_average(times, [1, 1, value, 1, 1], times[0], times[-1])
        with self.assertRaises(ValueError):
            simpson_average(times, [1]*5, '2020-06-23T12:00:00', times[-1])

    def test_midpoint_exactly_preserved_and_endpoints_bracketed(self):
        source = default_plan()['sources'][0]
        daily = parse_surfrad(synthetic_raw(), source_uri=source['url'])
        task = {'end_utc': '2020-06-23T15:12:00Z', 'parameters': {'solar_elevation_deg': 60., 'unchanged': 1}}
        sample, nodes, trajectory = _trajectory(daily, task)
        self.assertEqual(nodes[0]['utc'], sample['time']['start_utc'])
        self.assertEqual(nodes[-1]['utc'], sample['time']['end_utc'])
        self.assertEqual(nodes[2]['parameters'], task['parameters'])
        self.assertEqual(sum(node['reuse_midpoint'] for node in nodes), 1)
        self.assertAlmostEqual(nodes[0]['parameters']['solar_elevation_deg'], 59.995)
        self.assertAlmostEqual(nodes[-1]['parameters']['solar_elevation_deg'], 59.995)
        self.assertEqual(len(trajectory['source_line_sha256']), 3)

    def test_missing_adjacent_geometry_is_not_extrapolated(self):
        source = default_plan()['sources'][0]
        daily = parse_surfrad(synthetic_raw(), source_uri=source['url'])
        task = {'end_utc': '2020-06-23T15:00:00Z', 'parameters': {'solar_elevation_deg': 59.88}}
        with self.assertRaises(ValueError):
            _trajectory(daily, task)



class FrozenTimePlanTests(unittest.TestCase):
    def test_registered_source_and_midpoint_nodes_are_exact(self):
        from pathlib import Path
        from . import atmosphere_v22_observations as pilot
        bundle = Path(__file__).resolve().parents[1]/'data/atmosphere_v22_2026-12-09/observations'
        plan = pilot.read_json(bundle/'time-average/plan.json')
        pilot._verify(plan, 'plan_sha256')
        self.assertEqual(plan['new_model_solves_planned'], 16)
        self.assertEqual(plan['relative_time_quadrature_tolerance'], 1e-4)
        for case in plan['cases']:
            self.assertEqual(case['nodes'][0]['utc'], case['time']['start_utc'])
            self.assertEqual(case['nodes'][-1]['utc'], case['time']['end_utc'])
            self.assertEqual(case['nodes'][2]['parameters'], case['task']['parameters'])
            for node in case['nodes']:
                unchanged = {key: value for key, value in node['parameters'].items() if key != 'solar_elevation_deg'}
                expected = {key: value for key, value in case['task']['parameters'].items() if key != 'solar_elevation_deg'}
                self.assertEqual(unchanged, expected)

    def test_rehashed_time_rule_or_trajectory_is_rejected(self):
        from pathlib import Path
        from unittest.mock import patch
        from . import atmosphere_v22_observations as pilot
        from . import atmosphere_v22_interval_average as avg
        bundle = Path(__file__).resolve().parents[1]/'data/atmosphere_v22_2026-12-09/observations'
        original = pilot.read_json(bundle/'time-average/plan.json')
        for change in ({'fractions': [0, .1, .2, .3, 1]}, {'relative_time_quadrature_tolerance': .5},
                       {'rule': 'declared another rule'}, {'source_trajectory': 'unmeasured exact solar ephemeris'}):
            plan = deepcopy(original)
            plan.update(change)
            plan.pop('plan_sha256')
            pilot._with_hash(plan, 'plan_sha256')
            with patch.object(avg, '_input_cases', side_effect=AssertionError('must stop before result loading')):
                with self.assertRaises(ValueError):
                    avg._validate_plan(bundle, plan)


if __name__ == '__main__':
    unittest.main()
