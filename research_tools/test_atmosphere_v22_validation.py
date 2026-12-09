import unittest
import tempfile
from pathlib import Path
from research_tools.atmosphere_v22_validation import (
    convergence, metrics, clear_candidate, verify_sha256, energy_residual)

class ValidationTests(unittest.TestCase):
    def test_second_order(self):
        r=convergence([4,2,1],[116,104,101])
        self.assertAlmostEqual(r["order"],2)
        self.assertAlmostEqual(r["extrapolated"],100)
        self.assertTrue(r["accepted"] is False) # 1.25/101 > 1%
    def test_fine(self):
        self.assertTrue(convergence([4,2,1],[100.16,100.04,100.01])["accepted"])
    def test_oscillation(self):
        self.assertFalse(convergence([4,2,1],[3,1,2])["accepted"])
    def test_constant(self):
        self.assertFalse(convergence([4,2,1],[1,1,1])["accepted"])
    def test_bad_grid(self):
        with self.assertRaises(ValueError): convergence([5,2,1],[3,2,1])
    def test_metrics(self):
        m=metrics([(1,2),(3,2)])
        self.assertEqual((m["bias"],m["mae"],m["rmse"]),(0,1,1))
        self.assertFalse(m["observational_validation"])
    def test_empty(self):
        with self.assertRaises(ValueError): metrics([])
    def test_nan(self):
        with self.assertRaises(ValueError): metrics([(1,float("nan"))])
    def test_screen(self):
        kw=dict(min_ghi=100,max_diffuse=.2,max_closure=.05)
        self.assertTrue(clear_candidate(800,100,900,0,True,**kw))
        self.assertFalse(clear_candidate(26,463.7,486.6,21.4,True,**kw))
        self.assertFalse(clear_candidate(800,100,900,0,False,**kw))
        self.assertFalse(clear_candidate(800,100,500,0,True,**kw))
    def test_energy(self):
        self.assertAlmostEqual(energy_residual(100,20,30,50),0)
        self.assertAlmostEqual(energy_residual(100,20,30,40),.1)
    def test_hash(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"x"; p.write_bytes(b"abc")
            self.assertTrue(verify_sha256(p,"ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"))
            self.assertFalse(verify_sha256(p,"0"*64))


class StrictValidationTests(unittest.TestCase):
    def test_non_numeric_boolean_and_shape_are_rejected(self):
        for pairs in (None, [1], [(1,)], [(1, 2, 3)], [(True, 1)], [(1, '2')], [(1, 10**400)]):
            with self.subTest(pairs=pairs), self.assertRaises(ValueError):
                metrics(pairs)
        for bad in (True, '1', float('inf'), float('nan'), 10**400):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                convergence([4, 2, 1], [3, 2, bad])

    def test_close_grids_roundoff_and_overflow_do_not_pass(self):
        self.assertFalse(convergence([1.01**2, 1.01, 1], [1.04, 1.02, 1.01])["accepted"])
        self.assertFalse(convergence([4, 2, 1], [1+2e-15, 1+1e-15, 1])["accepted"])
        self.assertFalse(convergence([4, 2, 1], [1e308, -1e308, -1.1e308])["accepted"])
        r = convergence([8, 4, 2, 1], [164, 116, 104, 101])
        self.assertEqual(len(r['orders']), 2)
        self.assertTrue(r['order_consistency_checked'])
        self.assertFalse(r['asymptotic_convergence_established'])
        self.assertFalse(convergence([8, 4, 2, 1], [116, 104, 101, 100.9])["accepted"])

    def test_large_finite_metric_does_not_square_into_infinity(self):
        self.assertAlmostEqual(metrics([(0, 1e200), (0, -1e200)])['rmse']/1e200, 1)
        self.assertEqual(metrics([(0, 1e308)]*2)['bias'], 1e308)

    def test_qc_requires_explicit_boolean_and_invalid_thresholds_fail(self):
        kw = dict(min_ghi=100, max_diffuse=.2, max_closure=.05)
        with self.assertRaises(ValueError):
            clear_candidate(800, 100, 900, 0, 'yes', **kw)
        self.assertFalse(clear_candidate(True, 100, 900, 0, True, **kw))
        with self.assertRaises(ValueError):
            clear_candidate(800, 100, 900, 0, True, min_ghi=True, max_diffuse=.2, max_closure=.05)
        with self.assertRaises(ValueError):
            verify_sha256('not-needed', 'bad-hash')
        with self.assertRaises(ValueError):
            energy_residual(True, 0, 0, 0)
        self.assertEqual(energy_residual(1e308, 5e307, 2.5e307, 2.5e307), 0)


class BootstrapTests(unittest.TestCase):
    def test_fixed_blocks_are_reproducible_without_false_precision(self):
        from .atmosphere_v22_validation import block_bootstrap
        pairs = [(0, -2)]*30+[(0, 2)]*30
        blocks = ['day1']*30+['day2']*30
        a = block_bootstrap(pairs, blocks, resamples=500, seed=7)
        self.assertEqual(a, block_bootstrap(pairs, blocks, resamples=500, seed=7))
        self.assertEqual(a['block_count'], 2)
        self.assertEqual(a['intervals']['bias'], [-2, 2])
        self.assertFalse(a['includes_measurement_calibration_uncertainty'])
        self.assertFalse(a['block_independence_verified'])
        self.assertFalse(a['observational_validation'])

    def test_one_day_does_not_count_minutes_as_independent(self):
        from .atmosphere_v22_validation import block_bootstrap
        r = block_bootstrap([(1, 2)]*100, ['same-day']*100)
        self.assertEqual(r['status'], 'insufficient_independent_blocks')
        self.assertIsNone(r['intervals'])

    def test_unequal_block_sizes_and_invalid_arguments(self):
        from .atmosphere_v22_validation import block_bootstrap
        report = block_bootstrap([(0, 0), (0, 0), (0, 9)], ['a', 'a', 'b'], resamples=100)
        self.assertEqual(report['estimate']['bias'], 3)
        for blocks in (['a'], ['a', 'b', True]):
            with self.assertRaises(ValueError):
                block_bootstrap([(0, 0)]*3, blocks)
        for options in ({'resamples': True}, {'confidence': 1}, {'seed': True}):
            with self.assertRaises(ValueError):
                block_bootstrap([(0, 1), (0, 2)], ['a', 'b'], **options)


class MatchedIntervalTests(unittest.TestCase):
    @staticmethod
    def fixture():
        return {'observed': {'value': 100, 'station': 'S', 'quantity': 'PPFD',
                'units': 'umol m-2 s-1', 'start_utc': '2020-06-23T12:00:00Z',
                'end_utc': '2020-06-23T12:01:00Z', 'sampling': 'interval_average',
                'band_nm': [400, 700], 'response_id': 'ideal-photon-box', 'source_sha256': 'a'*64},
                'model': {'value': 110, 'station': 'S', 'quantity': 'PPFD',
                'units': 'umol m-2 s-1', 'start_utc': '2020-06-23T12:00:00Z',
                'end_utc': '2020-06-23T12:01:00Z', 'sampling': 'interval_average',
                'band_nm': [400, 700], 'response_id': 'ideal-photon-box', 'source_sha256': 'b'*64}}

    def test_exact_matching_never_declares_model_valid(self):
        from .atmosphere_v22_validation import matched_metrics
        r = matched_metrics([self.fixture()])
        self.assertEqual(r['estimate']['bias'], 10)
        self.assertTrue(r['declarations_matched'])
        self.assertFalse(r['observational_validation'])
        self.assertIsNone(r['scientific_gate_passed'])

    def test_snapshot_band_time_response_station_and_source_mismatch_fail(self):
        from .atmosphere_v22_validation import matched_metrics
        for key, value in (('sampling', 'snapshot'), ('band_nm', [280, 3000]),
                           ('start_utc', '2020-06-23T12:00:30Z'), ('response_id', 'different'),
                           ('station', 'other'), ('source_sha256', 'not-hash')):
            record = self.fixture()
            record['model'][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                matched_metrics([record])
        with self.assertRaises(ValueError):
            matched_metrics([self.fixture(), self.fixture()])

    def test_overlapping_intervals_are_rejected(self):
        from .atmosphere_v22_validation import matched_metrics
        overlapping = self.fixture()
        for side in overlapping.values():
            side.update(start_utc='2020-06-23T12:00:30Z', end_utc='2020-06-23T12:01:30Z')
        with self.assertRaises(ValueError):
            matched_metrics([self.fixture(), overlapping])

    def test_cannot_pool_different_quantities(self):
        from .atmosphere_v22_validation import matched_metrics
        record = self.fixture()
        for side in record.values():
            side.update(station='S2', quantity='energy')
        with self.assertRaises(ValueError):
            matched_metrics([self.fixture(), record])


if __name__ == "__main__":
    unittest.main()
