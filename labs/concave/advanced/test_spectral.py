"""Independent exact-source, error-budget and opt-in compatibility checks."""
import json
from pathlib import Path
import unittest
import zipfile

import numpy as np

from . import photodata
from .settings import Experiment
from .spectral import adaptive_nodes, protected_solar_grid


class AdaptiveNodesTests(unittest.TestCase):
    def test_linear_source_needs_no_extra_nodes(self):
        x = np.linspace(1., 5., 41)
        nodes, report = adaptive_nodes(x, 2*x+3, [1., 5.], relative_tolerance=.001,
                                      band_edges=[1., 5.])
        np.testing.assert_array_equal(nodes, [1., 5.])
        self.assertAlmostEqual(report['bands'][0]['reference_energy_W_m2'], 36.)
        self.assertEqual(report['bands'][0]['error_upper_bound_W_m2'], 0.)
        self.assertFalse(report['atmospheric_convergence_established'])

    def test_narrow_line_is_recovered_without_fitted_integral(self):
        x = np.array([1., 1.49, 1.5, 1.51, 2.])
        y = np.array([0., 0., 100., 0., 0.])
        nodes, report = adaptive_nodes(x, y, [1., 2.], relative_tolerance=.01,
                                      band_edges=[1., 2.])
        self.assertIn(1.5, nodes)
        self.assertAlmostEqual(np.trapezoid(np.interp(nodes, x, y), nodes), 1.)
        self.assertLessEqual(report['bands'][0]['relative_error_upper_bound'], .01)

    def test_each_band_has_own_budget_and_seeds_are_never_removed(self):
        x = np.linspace(1, 5, 101)
        y = (2+np.sin(18*x)) * np.where(x < 3, 1.e-6, 1.)
        seeds = np.array([1., 1.123, 2.8, 3., 4.77, 5.])
        nodes, report = adaptive_nodes(x, y, seeds, relative_tolerance=.02,
                                      band_edges=[1., 3., 5.])
        self.assertTrue(set(seeds).issubset(nodes))
        for band in report['bands']:
            lo, hi = band['interval_nm']
            dense = np.linspace(lo, hi, 20001)
            true = np.interp(dense, x, y)
            approximate = np.interp(dense, nodes, np.interp(nodes, x, y))
            l1 = np.trapezoid(abs(approximate-true), dense)
            self.assertLessEqual(l1, band['error_upper_bound_W_m2']*(1+1e-5)+1e-14)
            self.assertLessEqual(band['relative_error_upper_bound'], .02)

    def test_zero_spectrum_is_exact_and_resource_exhaustion_fails(self):
        nodes, report = adaptive_nodes([1, 2, 3], [0, 0, 0], [1, 3],
                                      relative_tolerance=.01, band_edges=[1, 3])
        self.assertEqual(report['bands'][0]['relative_error_upper_bound'], 0)
        with self.assertRaisesRegex(ValueError, 'resource bound'):
            adaptive_nodes([1, 2, 3], [0, 1, 0], [1, 3], relative_tolerance=.01,
                           band_edges=[1, 3], max_points=2)

    def test_malformed_numeric_domains_are_rejected(self):
        cases = [([1, 1, 3], [0, 1, 0], [1, 3]),
                 ([1, 2, 3], [0, float('nan'), 0], [1, 3]),
                 ([1, 2, 3], [0, True, 0], [1, 3]),
                 ([1, 2, 3], [0, -1, 0], [1, 3]),
                 ([2, 3, 4], [0, 1, 0], [1, 3])]
        for args in cases:
            with self.subTest(args=args), self.assertRaises(ValueError):
                adaptive_nodes(*args, relative_tolerance=.01, band_edges=[1, 3])
        for tolerance in (True, 0, 1, float('inf'), '0.1'):
            with self.subTest(tolerance=tolerance), self.assertRaises(ValueError):
                adaptive_nodes([1, 2, 3], [0, 1, 0], [1, 3],
                               relative_tolerance=tolerance, band_edges=[1, 3])


class SourceIntegrationTests(unittest.TestCase):
    def test_legacy_parameter_roundtrip_matches_original_receipt(self):
        root = Path(__file__).resolve().parents[3]
        with zipfile.ZipFile(root/'data/atmosphere_limits_2026-12-08/campaign.zip') as archive:
            raw = json.loads(archive.read('plan.json'))['tasks']['refinement-baseline']['parameters']
        self.assertEqual(Experiment.from_dict(raw).to_dict(), raw)
        self.assertNotIn('spectral_grid_policy', Experiment().to_dict())

    def test_policy_is_opt_in_bound_and_uses_actual_solar_source(self):
        seed = Experiment(uv_step_nm=20).grids()[1]
        config = Experiment(uv_step_nm=20, spectral_grid_policy='source_adaptive',
                            source_relative_tolerance=.02)
        _, waves = config.grids()
        checked, report = protected_solar_grid(seed, .02)
        np.testing.assert_array_equal(waves, checked)
        self.assertTrue(set(seed).issubset(waves))
        self.assertTrue(report['all_source_band_bounds_passed'])
        self.assertLess(len(waves), report['point_limit'])
        self.assertEqual(config.to_dict()['source_relative_tolerance'], .02)
        self.assertEqual(len(report['source_file_sha256']), 64)
        checked[0] = 0
        report['bands'].clear()
        again, fresh = protected_solar_grid(seed, .02)
        self.assertEqual(again[0], seed[0])
        self.assertTrue(fresh['bands'])

    def test_ozone_source_integral_is_measured_separately_from_coupled_accuracy(self):
        raw = photodata._read('solar_reference.json')
        native = np.asarray(raw['wavelengths_nm'])
        base = Experiment(uv_step_nm=20).grids()[1]
        nodes, _ = protected_solar_grid(base, .01)
        dense = np.unique(np.r_[native[(native >= 200)&(native <= 400)],
                                np.arange(200., 400., .025), 400.])
        kernel, _ = photodata.cross_sections(dense, [250.], species=['O3'],
            temperature_policy='raise', return_diagnostics=True)
        q, _ = photodata.quantum_yields(dense, [250.], temperature_policy='raise',
                                       return_diagnostics=True)
        source = photodata.solar_spectrum(dense)['photon_flux_m2_s_nm']
        expected = np.trapezoid(kernel['O3']*q['J_O3_O2_O1D']*source, dense)
        def estimate(grid):
            photons = photodata.solar_spectrum(grid)['photon_flux_m2_s_nm']
            return np.trapezoid(kernel['O3']*q['J_O3_O2_O1D']*np.interp(dense, grid, photons), dense)
        old, new = estimate(base), estimate(nodes)
        self.assertLess(abs(float((new/expected-1).item())), .01)
        self.assertGreater(abs(float((old/expected-1).item())), .20)

    def test_one_sided_quadrature_does_not_smear_zero_yield_above_340(self):
        w = np.array([340., np.nextafter(340., np.inf), 341.])
        flux = np.ones((1, len(w)))
        rates, diagnostic = photodata.photolysis_rates(w, [250], flux,
            temperature_policy='raise', return_diagnostics=True,
            discontinuity_policy='one_sided')
        self.assertLess(rates['J_O3_O2_O1D'][0], 1e-30)
        self.assertEqual(diagnostic['spectral_grid']['discontinuity_policy'], 'one_sided')
        with self.assertRaises(ValueError):
            photodata.photolysis_rates(w, [250], flux, discontinuity_policy='unknown')


if __name__ == '__main__':
    unittest.main()
